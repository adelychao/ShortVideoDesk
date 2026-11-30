"""Manage the official Doubao CLI QR login flow for the local workbench."""

from __future__ import annotations

import re
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from . import doubao_cli


_LOGIN_TIMEOUT_SECONDS = 300
_MAX_LOG_BYTES = 1024 * 1024
_MAX_QR_BYTES = 2 * 1024 * 1024
_MAX_QR_DIMENSION = 2048
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_QUOTED_PNG_PATH = re.compile(r"[\"']([^\"'\r\n]+?\.png)[\"']", re.IGNORECASE)
_WINDOWS_PNG_PATH = re.compile(r"([A-Z]:\\[^\r\n\"'<>]*?\.png)", re.IGNORECASE)
_ACTIVE_STATES = {"starting", "awaiting_scan"}


@dataclass
class _LoginSession:
    status: str
    version: str | None
    message: str
    process: subprocess.Popen[bytes] | None = None
    log_path: Path | None = None
    log_handle: BinaryIO | None = None
    workspace: tempfile.TemporaryDirectory[str] | None = None
    started_at: float = 0.0
    output_offset: int = 0
    output_tail: str = ""
    qr_png: bytes | None = None
    cancel_event: threading.Event | None = None
    monitor: threading.Thread | None = None


class DoubaoCliLoginController:
    """Own one temporary CLI login process and expose only safe state to the UI."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._session: _LoginSession | None = None

    def start_login(self) -> dict[str, object]:
        with self._lock:
            if self._session is not None and self._session.status in _ACTIVE_STATES:
                return self._snapshot_locked()

            cli_status = doubao_cli.get_doubao_cli_status()
            version = cli_status.get("version")
            if cli_status.get("status") == "ready":
                self._session = _LoginSession(
                    status="ready",
                    version=version,
                    message="豆包 CLI 已登录，无需重复扫码。",
                )
                return self._snapshot_locked()

            if cli_status.get("status") in {"not_installed", "unsupported"}:
                self._session = _LoginSession(
                    status="failed",
                    version=version,
                    message=str(cli_status.get("message") or "豆包 CLI 当前不可用。"),
                )
                return self._snapshot_locked()

            runtime = doubao_cli._resolve_cli()
            if runtime is None:
                self._session = _LoginSession(
                    status="failed",
                    version=version,
                    message="无法启动豆包 CLI，请检查本机安装后重试。",
                )
                return self._snapshot_locked()

            workspace: tempfile.TemporaryDirectory[str] | None = None
            log_handle: BinaryIO | None = None
            try:
                workspace = tempfile.TemporaryDirectory(prefix="workbench-doubao-login-")
                log_path = Path(workspace.name) / "login-output.log"
                log_handle = log_path.open("wb", buffering=0)
                process = subprocess.Popen(
                    [*runtime, "login", "--qr=png"],
                    stdin=subprocess.DEVNULL,
                    stdout=log_handle,
                    stderr=subprocess.STDOUT,
                    cwd=workspace.name,
                    shell=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError:
                if log_handle is not None:
                    log_handle.close()
                if workspace is not None:
                    workspace.cleanup()
                self._session = _LoginSession(
                    status="failed",
                    version=version,
                    message="无法启动豆包 CLI 登录，请检查本机安装后重试。",
                )
                return self._snapshot_locked()

            session = _LoginSession(
                status="starting",
                version=version,
                message="正在启动豆包登录…",
                process=process,
                log_path=log_path,
                log_handle=log_handle,
                workspace=workspace,
                started_at=time.monotonic(),
                cancel_event=threading.Event(),
            )
            self._session = session
            monitor = threading.Thread(
                target=self._monitor_login,
                args=(session,),
                name="doubao-cli-login",
                daemon=True,
            )
            session.monitor = monitor
            monitor.start()
            return self._snapshot_locked()

    def get_login_state(self) -> dict[str, object]:
        with self._lock:
            return self._snapshot_locked()

    def get_login_qr(self) -> bytes | None:
        with self._lock:
            if self._session is None or self._session.status != "awaiting_scan":
                return None
            return self._session.qr_png

    def cancel_login(self) -> dict[str, object]:
        with self._lock:
            session = self._session
            if session is None or session.status not in _ACTIVE_STATES:
                return self._snapshot_locked()
            if session.cancel_event is not None:
                session.cancel_event.set()
            session.status = "cancelled"
            session.message = "已取消豆包登录。"
            session.qr_png = None
            process = session.process

        if process is not None and process.poll() is None:
            doubao_cli._kill_process_tree(process)
        return self.get_login_state()

    def shutdown_login(self) -> None:
        self.cancel_login()
        with self._lock:
            monitor = self._session.monitor if self._session is not None else None
        if monitor is not None and monitor.is_alive():
            monitor.join(timeout=5)

    def _snapshot_locked(self) -> dict[str, object]:
        session = self._session
        if session is None:
            return {
                "status": "idle",
                "version": None,
                "message": "",
                "qr_available": False,
            }
        return {
            "status": session.status,
            "version": session.version,
            "message": session.message,
            "qr_available": session.qr_png is not None and session.status == "awaiting_scan",
        }

    def _monitor_login(self, session: _LoginSession) -> None:
        process = session.process
        log_path = session.log_path
        cancel_event = session.cancel_event
        if process is None or log_path is None or cancel_event is None:
            return

        try:
            deadline = session.started_at + _LOGIN_TIMEOUT_SECONDS
            while True:
                if cancel_event.is_set():
                    self._terminate_process(process)
                    break

                self._read_login_output(session)
                if process.poll() is not None:
                    self._read_login_output(session)
                    self._finish_login(session)
                    return

                if time.monotonic() >= deadline:
                    self._terminate_process(process)
                    with self._lock:
                        if session.status in _ACTIVE_STATES:
                            session.status = "timed_out"
                            session.message = "豆包扫码登录超时，请重新开始。"
                            session.qr_png = None
                    break

                time.sleep(0.25)

            with self._lock:
                if session.status in _ACTIVE_STATES:
                    session.status = "cancelled"
                    session.message = "已取消豆包登录。"
                    session.qr_png = None
        finally:
            if session.log_handle is not None:
                try:
                    session.log_handle.close()
                except OSError:
                    pass
                session.log_handle = None
            if session.workspace is not None:
                session.workspace.cleanup()
                session.workspace = None

    def _read_login_output(self, session: _LoginSession) -> None:
        log_path = session.log_path
        if log_path is None:
            return
        try:
            if log_path.stat().st_size > _MAX_LOG_BYTES:
                with self._lock:
                    session.status = "failed"
                    session.message = "豆包 CLI 登录输出异常，请稍后重试。"
                    session.qr_png = None
                if session.process is not None and session.process.poll() is None:
                    self._terminate_process(session.process)
                return
            with log_path.open("rb") as stream:
                stream.seek(session.output_offset)
                chunk = stream.read()
                session.output_offset += len(chunk)
        except OSError:
            return
        if not chunk:
            return

        new_text = _ANSI_ESCAPE.sub("", chunk.decode("utf-8", errors="replace"))
        session.output_tail = (session.output_tail + new_text)[-_MAX_LOG_BYTES:]
        for candidate in _png_paths(session.output_tail):
            image = _read_safe_qr_png(candidate, session.workspace.name if session.workspace else None)
            if image is None:
                continue
            with self._lock:
                if session.status in _ACTIVE_STATES:
                    session.qr_png = image
                    session.status = "awaiting_scan"
                    session.message = "请使用豆包 App 扫描二维码并确认登录。"
            return

    def _finish_login(self, session: _LoginSession) -> None:
        if session.cancel_event is not None and session.cancel_event.is_set():
            return
        status = doubao_cli.get_doubao_cli_status()
        with self._lock:
            if session.status not in _ACTIVE_STATES:
                return
            session.version = status.get("version")
            session.qr_png = None
            if status.get("status") == "ready":
                session.status = "ready"
                session.message = "豆包 CLI 登录成功。"
            elif status.get("status") == "not_logged_in":
                session.status = "failed"
                session.message = "豆包尚未确认登录，请重新扫码。"
            else:
                session.status = "failed"
                session.message = "豆包登录流程已结束，但无法确认登录状态；请刷新检测后重试。"

    @staticmethod
    def _terminate_process(process: subprocess.Popen[bytes]) -> None:
        if process.poll() is None:
            doubao_cli._kill_process_tree(process)
            try:
                process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass


def _png_paths(output: str) -> list[Path]:
    candidates = _QUOTED_PNG_PATH.findall(output)
    candidates.extend(_WINDOWS_PNG_PATH.findall(output))
    paths: list[Path] = []
    seen: set[str] = set()
    for value in candidates:
        try:
            path = Path(value.strip().rstrip(".,;:，。；）)]}"))
            resolved = path.resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            continue
        key = str(resolved).casefold()
        if key not in seen:
            seen.add(key)
            paths.append(resolved)
    return paths


def _read_safe_qr_png(path: Path, workspace: str | None) -> bytes | None:
    try:
        resolved = path.resolve(strict=True)
        allowed_roots = [Path(tempfile.gettempdir()).resolve()]
        if workspace:
            allowed_roots.append(Path(workspace).resolve())
        if not any(resolved.is_relative_to(root) for root in allowed_roots):
            return None
        if not resolved.is_file() or resolved.suffix.casefold() != ".png":
            return None
        size = resolved.stat().st_size
        if size < 24 or size > _MAX_QR_BYTES:
            return None
        data = resolved.read_bytes()
        if not data.startswith(_PNG_MAGIC) or len(data) < 24:
            return None
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        if not (0 < width <= _MAX_QR_DIMENSION and 0 < height <= _MAX_QR_DIMENSION):
            return None
        return data
    except (OSError, RuntimeError, ValueError):
        return None


_controller = DoubaoCliLoginController()


def start_login() -> dict[str, object]:
    return _controller.start_login()


def get_login_state() -> dict[str, object]:
    return _controller.get_login_state()


def get_login_qr() -> bytes | None:
    return _controller.get_login_qr()


def cancel_login() -> dict[str, object]:
    return _controller.cancel_login()


def shutdown_login() -> None:
    _controller.shutdown_login()


__all__ = [
    "DoubaoCliLoginController",
    "cancel_login",
    "get_login_qr",
    "get_login_state",
    "shutdown_login",
    "start_login",
]
