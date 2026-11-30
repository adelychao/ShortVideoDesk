"""Official Doubao CLI adapter for local, text-only workbench tasks."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .base import ProviderError, TextResponse


MINIMUM_SUPPORTED_VERSION = (2, 38, 2)
MAX_INPUT_BYTES = 1024 * 1024
MAX_PROMPT_CHARACTERS = 262_144
DEFAULT_TIMEOUT_SECONDS = 300
_STATUS_TIMEOUT_SECONDS = 5
_MODEL_LIST_TIMEOUT_SECONDS = 15
_LOGOUT_TIMEOUT_SECONDS = 15
_CLI_SLOT = threading.BoundedSemaphore(1)
_LOGOUT_LOCK = threading.Lock()
_LOGOUT_IN_PROGRESS = threading.Event()
_ACTIVE_PROCESS_LOCK = threading.Lock()
_ACTIVE_PROCESSES: dict[subprocess.Popen[bytes], threading.Event] = {}
_SHUTTING_DOWN = threading.Event()
_ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_VERSION = re.compile(r"\bdoubao\s+(\d+)\.(\d+)\.(\d+)\b", re.IGNORECASE)
_MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


class DoubaoCliError(ProviderError):
    """Stable, detail-free failure from the local CLI adapter."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__()


def _resolve_cli() -> tuple[str, str] | None:
    """Resolve the official npm launcher without invoking a shell shim."""
    node = shutil.which("node")
    if not node:
        return None

    launcher = shutil.which("doubao")
    prefixes: list[Path] = []
    if launcher:
        prefixes.append(Path(launcher).parent)
    app_data = os.environ.get("APPDATA")
    if app_data:
        prefixes.append(Path(app_data) / "npm")
    for prefix in prefixes:
        entry = prefix / "node_modules" / "@bytedance" / "doubao-cli" / "scripts" / "run.cjs"
        if entry.is_file():
            return node, str(entry.resolve())
    return None


def get_doubao_cli_status() -> dict[str, str | None]:
    """Check installation, supported version and verified account login."""
    runtime = _resolve_cli()
    if runtime is None:
        return _status("not_installed", None, "未检测到豆包 CLI。请安装官方 @bytedance/doubao-cli 并重新检测。")

    deadline = time.monotonic() + _STATUS_TIMEOUT_SECONDS
    try:
        version_result = _run_info_command([*runtime, "--version"], _remaining(deadline))
    except (OSError, subprocess.TimeoutExpired):
        return _status("login_unknown", None, "豆包 CLI 检测超时或无法启动，请检查安装后重试。")
    if version_result.returncode != 0:
        return _status("not_installed", None, "豆包 CLI 运行组件不完整，请重新安装官方 @bytedance/doubao-cli。")
    match = _VERSION.search(_combined_output(version_result))
    if match is None:
        return _status("unsupported", None, "无法识别豆包 CLI 版本，请更新到受支持版本后重试。")
    version_tuple = tuple(int(part) for part in match.groups())
    version = ".".join(match.groups())
    if version_tuple < MINIMUM_SUPPORTED_VERSION:
        return _status("unsupported", version, f"豆包 CLI {version} 版本过旧，请更新后重试。")

    try:
        auth_result = _run_info_command([*runtime, "auth", "status", "--verify"], _remaining(deadline))
    except subprocess.TimeoutExpired:
        return _status("login_unknown", version, "豆包登录状态检查超时；可运行 doubao auth status --verify 后重试。")
    except OSError:
        return _status("login_unknown", version, "无法读取豆包登录状态；请运行 doubao auth status --verify 检查。")

    auth_output = _combined_output(auth_result).casefold()
    if auth_result.returncode == 0 and not _has_login_failure(auth_output):
        return _status("ready", version, f"豆包 CLI {version} 已安装并登录。")
    if _has_login_failure(auth_output):
        return _status("not_logged_in", version, "豆包 CLI 尚未登录。请在当前 Windows 用户下运行 doubao login。")
    return _status("login_unknown", version, "无法确认豆包登录状态；可运行 doubao auth status --verify 检查。")


def list_models() -> list[dict[str, object]]:
    """Read the current account's public model catalog without exposing CLI output."""
    if _LOGOUT_IN_PROGRESS.is_set():
        raise DoubaoCliError("doubao_logout_in_progress")
    status = get_doubao_cli_status()
    if status.get("status") != "ready":
        status_code = str(status.get("status") or "login_unknown")
        if status_code == "not_installed":
            raise DoubaoCliError("doubao_cli_not_installed")
        if status_code == "unsupported":
            raise DoubaoCliError("doubao_cli_unsupported")
        if status_code == "not_logged_in":
            raise DoubaoCliError("doubao_not_logged_in")
        raise DoubaoCliError("doubao_login_unknown")

    runtime = _resolve_cli()
    if runtime is None:
        raise DoubaoCliError("doubao_cli_not_installed")
    deadline = time.monotonic() + _MODEL_LIST_TIMEOUT_SECONDS
    while not _SHUTTING_DOWN.is_set() and not _LOGOUT_IN_PROGRESS.is_set():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise DoubaoCliError("doubao_cli_busy")
        if _CLI_SLOT.acquire(timeout=min(0.2, remaining)):
            break
    else:
        raise DoubaoCliError("provider_unavailable")

    try:
        try:
            result = _run_info_command(
                [*runtime, "model", "list", "--json"],
                _MODEL_LIST_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired:
            raise DoubaoCliError("provider_timeout") from None
        except OSError:
            raise DoubaoCliError("provider_unavailable") from None
        if result.returncode != 0:
            raise DoubaoCliError(_classify_cli_error(_combined_output(result)))
        try:
            payload = json.loads(result.stdout or "")
        except (json.JSONDecodeError, RecursionError):
            raise DoubaoCliError("invalid_provider_response") from None
        catalog = payload.get("result") if isinstance(payload, dict) else None
        raw_models = catalog.get("models") if isinstance(catalog, dict) else None
        if not isinstance(raw_models, list):
            raise DoubaoCliError("invalid_provider_response")

        models: list[dict[str, object]] = []
        seen_ids: set[str] = set()
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            model_id = item.get("id")
            name = item.get("name")
            if (
                not isinstance(model_id, str)
                or not _MODEL_ID_PATTERN.fullmatch(model_id)
                or not isinstance(name, str)
                or not name.strip()
                or len(name) > 128
                or model_id in seen_ids
            ):
                continue
            seen_ids.add(model_id)
            efforts = item.get("efforts")
            models.append({
                "id": model_id,
                "name": name.strip(),
                "is_default": item.get("is_default") is True,
                "efforts": [value for value in efforts if isinstance(value, str) and len(value) <= 16]
                if isinstance(efforts, list) else [],
            })
        if not models:
            raise DoubaoCliError("invalid_provider_response")
        return models
    finally:
        _CLI_SLOT.release()


def resolve_model_id(configured_model_id: object, models: list[dict[str, object]]) -> str:
    """Choose the saved model or the CLI default, rejecting stale account choices."""
    available = {
        str(model["id"]): model
        for model in models
        if isinstance(model.get("id"), str)
    }
    if isinstance(configured_model_id, str) and configured_model_id:
        if configured_model_id not in available:
            raise DoubaoCliError("doubao_model_unavailable")
        return configured_model_id
    default = next((model_id for model_id, model in available.items() if model.get("is_default") is True), None)
    if default:
        return default
    if available:
        return next(iter(available))
    raise DoubaoCliError("invalid_provider_response")


def logout() -> dict[str, str | None]:
    """Log out the current CLI session only when no workbench CLI operation is active."""
    runtime = _resolve_cli()
    if runtime is None:
        raise DoubaoCliError("doubao_cli_not_installed")
    if not _LOGOUT_LOCK.acquire(blocking=False):
        raise DoubaoCliError("doubao_cli_busy")
    acquired_slot = False
    try:
        if _SHUTTING_DOWN.is_set() or not _CLI_SLOT.acquire(blocking=False):
            raise DoubaoCliError("doubao_tasks_running")
        acquired_slot = True
        _LOGOUT_IN_PROGRESS.set()
        try:
            result = _run_info_command([*runtime, "auth", "logout"], _LOGOUT_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            raise DoubaoCliError("provider_timeout") from None
        except OSError:
            raise DoubaoCliError("doubao_logout_failed") from None
        if result.returncode != 0:
            raise DoubaoCliError("doubao_logout_failed")
        status = get_doubao_cli_status()
        if status.get("status") != "not_logged_in":
            raise DoubaoCliError("doubao_logout_failed")
        return status
    finally:
        if acquired_slot:
            _LOGOUT_IN_PROGRESS.clear()
            _CLI_SLOT.release()
        _LOGOUT_LOCK.release()


def analyze_text(
    prompt: str,
    text: str,
    model_id: str,
    cancel_event: threading.Event,
    skip_event: threading.Event | None = None,
    *,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> TextResponse:
    """Call one non-interactive, tool-approval-gated CLI text task."""
    if not isinstance(prompt, str) or not isinstance(text, str) or not prompt.strip() or not text.strip():
        raise DoubaoCliError("invalid_input")
    if not isinstance(model_id, str) or not _MODEL_ID_PATTERN.fullmatch(model_id):
        raise DoubaoCliError("doubao_model_unavailable")
    full_prompt = f"{prompt}\n\n材料：\n{text}"
    if len(full_prompt) > MAX_PROMPT_CHARACTERS:
        raise DoubaoCliError("payload_too_large")
    payload = full_prompt.encode("utf-8")
    if len(payload) > MAX_INPUT_BYTES:
        raise DoubaoCliError("payload_too_large")

    runtime = _resolve_cli()
    if runtime is None:
        raise DoubaoCliError("doubao_cli_not_installed")
    _raise_if_stopped(cancel_event, skip_event)
    if not _acquire_cli_slot(cancel_event, skip_event):
        _raise_if_stopped(cancel_event, skip_event)
        raise DoubaoCliError("provider_unavailable")

    process: subprocess.Popen[bytes] | None = None
    try:
        with tempfile.TemporaryDirectory(prefix="workbench-doubao-") as workspace:
            args = [
                *runtime,
                "-C",
                workspace,
                "--model",
                model_id,
                "-p",
                "-",
                "--output-format",
                "text",
                "--permission-mode",
                "ask_always",
            ]
            try:
                process = subprocess.Popen(
                    args,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    cwd=workspace,
                    shell=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError:
                raise DoubaoCliError("doubao_cli_not_installed") from None
            _register_process(process, cancel_event)
            if _SHUTTING_DOWN.is_set():
                cancel_event.set()
                _kill_process_tree(process)
                _raise_if_stopped(cancel_event, skip_event)

            deadline = time.monotonic() + max(0.0, timeout_seconds)
            first_communicate = True
            while True:
                if _stopped(cancel_event, skip_event):
                    _kill_process_tree(process)
                    _drain_process(process)
                    _raise_if_stopped(cancel_event, skip_event)
                remaining = max(0.0, deadline - time.monotonic())
                try:
                    stdout, stderr = process.communicate(
                        input=payload if first_communicate else None,
                        timeout=min(0.25, remaining),
                    )
                    break
                except subprocess.TimeoutExpired:
                    first_communicate = False
                    if time.monotonic() >= deadline:
                        _kill_process_tree(process)
                        _drain_process(process)
                        raise DoubaoCliError("provider_timeout") from None

            _raise_if_stopped(cancel_event, skip_event)
            stdout_text = _decode(stdout)
            stderr_text = _decode(stderr)
            if process.returncode != 0:
                raise DoubaoCliError(_classify_cli_error(stderr_text + "\n" + stdout_text))
            response = _ANSI_ESCAPE.sub("", stdout_text).strip()
            if not response:
                raise DoubaoCliError("invalid_provider_response")
            return TextResponse(text=response)
    finally:
        if process is not None:
            _unregister_process(process)
        _CLI_SLOT.release()


def shutdown_active_processes() -> None:
    """Cancel and terminate only Doubao CLI processes started by this adapter."""
    _SHUTTING_DOWN.set()
    with _ACTIVE_PROCESS_LOCK:
        active = list(_ACTIVE_PROCESSES.items())
    for process, cancel_event in active:
        cancel_event.set()
        _kill_process_tree(process)


def reset_shutdown_state() -> None:
    """Allow a newly started workbench runner to launch local CLI tasks."""
    _SHUTTING_DOWN.clear()


def _register_process(process: subprocess.Popen[bytes], cancel_event: threading.Event) -> None:
    with _ACTIVE_PROCESS_LOCK:
        _ACTIVE_PROCESSES[process] = cancel_event


def _unregister_process(process: subprocess.Popen[bytes]) -> None:
    with _ACTIVE_PROCESS_LOCK:
        _ACTIVE_PROCESSES.pop(process, None)


def _run_info_command(args: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    if timeout <= 0:
        raise subprocess.TimeoutExpired(args, timeout)
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        shell=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _remaining(deadline: float) -> float:
    return max(0.0, deadline - time.monotonic())


def _combined_output(result: subprocess.CompletedProcess[str]) -> str:
    return "\n".join(part for part in (result.stdout or "", result.stderr or "") if part)


def _status(status: str, version: str | None, message: str) -> dict[str, str | None]:
    return {"status": status, "version": version, "message": message}


def _has_login_failure(value: str) -> bool:
    return any(token in value for token in ("login_required", "未登录", "登录已过期", "请重新登录"))


def _classify_cli_error(value: str) -> str:
    folded = value.casefold()
    if _has_login_failure(folded):
        return "doubao_not_logged_in"
    if any(token in folded for token in ("quota", "rate_limit", "too many requests", "额度不足", "限流", "请求过多")):
        return "rate_limited"
    if any(token in folded for token in ("permission", "approval", "审批", "等待输入", "interactive")):
        return "doubao_interaction_required"
    if any(token in folded for token in ("超时", "timeout")):
        return "provider_timeout"
    return "provider_unavailable"


def _stopped(cancel_event: threading.Event, skip_event: threading.Event | None) -> bool:
    return (
        cancel_event.is_set()
        or (skip_event is not None and skip_event.is_set())
        or _SHUTTING_DOWN.is_set()
        or _LOGOUT_IN_PROGRESS.is_set()
    )


def _raise_if_stopped(cancel_event: threading.Event, skip_event: threading.Event | None) -> None:
    if _LOGOUT_IN_PROGRESS.is_set():
        raise DoubaoCliError("doubao_logout_in_progress")
    if cancel_event.is_set() or _SHUTTING_DOWN.is_set():
        raise DoubaoCliError("cancelled")
    if skip_event is not None and skip_event.is_set():
        raise DoubaoCliError("step_skipped")


def _acquire_cli_slot(cancel_event: threading.Event, skip_event: threading.Event | None) -> bool:
    while not _stopped(cancel_event, skip_event):
        if _CLI_SLOT.acquire(timeout=0.2):
            return True
    return False


def _kill_process_tree(process: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        if taskkill.is_file():
            try:
                subprocess.run(
                    [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True,
                    timeout=10,
                    shell=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
    if process.poll() is None:
        try:
            process.kill()
        except OSError:
            pass


def _drain_process(process: subprocess.Popen[bytes]) -> None:
    try:
        process.communicate(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _decode(value: bytes | str | None) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""


__all__ = [
    "DoubaoCliError", "analyze_text", "get_doubao_cli_status", "list_models", "logout", "resolve_model_id",
    "reset_shutdown_state", "shutdown_active_processes",
]
