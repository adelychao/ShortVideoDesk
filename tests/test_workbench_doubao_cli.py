from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.workbench.providers import doubao_cli


def test_status_reports_cli_missing_without_spawning(monkeypatch):
    monkeypatch.setattr(doubao_cli, "_resolve_cli", lambda: None)
    monkeypatch.setattr(doubao_cli.subprocess, "run", lambda *_args, **_kwargs: pytest.fail("must not spawn"))

    assert doubao_cli.get_doubao_cli_status() == {
        "status": "not_installed",
        "version": None,
        "message": "未检测到豆包 CLI。请安装官方 @bytedance/doubao-cli 并重新检测。",
    }


def test_status_verifies_login_without_exposing_cli_output(monkeypatch):
    runtime = ("C:/Program Files/nodejs/node.exe", "C:/Users/test/npm/node_modules/@bytedance/doubao-cli/scripts/run.cjs")
    monkeypatch.setattr(doubao_cli, "_resolve_cli", lambda: runtime)
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        if args[-1] == "--version":
            return SimpleNamespace(returncode=0, stdout="doubao 2.38.2\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="logged in as private-account@example.com", stderr="")

    monkeypatch.setattr(doubao_cli.subprocess, "run", run)
    result = doubao_cli.get_doubao_cli_status()

    assert result == {"status": "ready", "version": "2.38.2", "message": "豆包 CLI 2.38.2 已安装并登录。"}
    assert calls[0][0] == [*runtime, "--version"]
    assert calls[1][0] == [*runtime, "auth", "status", "--verify"]
    assert all(call[1]["shell"] is False for call in calls)
    assert "private-account" not in str(result)


def test_status_distinguishes_not_logged_in(monkeypatch):
    runtime = ("node", "doubao-run.cjs")
    monkeypatch.setattr(doubao_cli, "_resolve_cli", lambda: runtime)
    monkeypatch.setattr(
        doubao_cli.subprocess,
        "run",
        lambda args, **_kwargs: SimpleNamespace(
            returncode=0 if args[-1] == "--version" else 1,
            stdout="doubao 2.38.2" if args[-1] == "--version" else "login_required: 当前未登录，请运行 doubao login 登录",
            stderr="",
        ),
    )

    result = doubao_cli.get_doubao_cli_status()

    assert result["status"] == "not_logged_in"
    assert result["version"] == "2.38.2"
    assert "doubao login" in result["message"]


def test_analyze_text_uses_isolated_directory_stdin_and_no_shell(monkeypatch):
    prompt = "返回 JSON。"
    transcript = "拍教程前明确目标。\n最后验证结果。"
    expected = '{"title":"教程要点","summary":"明确目标。","key_points":["验证结果"],"takeaway":"逐步演示。","reminder":""}'
    runtime = ("C:/Program Files/nodejs/node.exe", "C:/Users/test/npm/node_modules/@bytedance/doubao-cli/scripts/run.cjs")
    monkeypatch.setattr(doubao_cli, "_resolve_cli", lambda: runtime)
    processes = []

    class Process:
        pid = 12345

        def __init__(self, args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            self.returncode = 0
            self.stdin_payload = None
            processes.append(self)

        def communicate(self, input=None, timeout=None):
            self.stdin_payload = input
            return expected.encode("utf-8"), b""

    monkeypatch.setattr(doubao_cli.subprocess, "Popen", Process)
    monkeypatch.setattr(doubao_cli, "_kill_process_tree", lambda _process: None)

    result = doubao_cli.analyze_text(prompt, transcript, "unused-model-id", threading.Event())

    process = processes[0]
    assert result.text == expected
    assert process.stdin_payload.decode("utf-8") == f"{prompt}\n\n材料：\n{transcript}"
    assert process.args[:2] == list(runtime)
    assert process.args[2:5] == ["-C", process.kwargs["cwd"], "-p"]
    assert process.args[5:9] == ["-", "--output-format", "text", "--permission-mode"]
    assert process.args[9] == "ask_always"
    assert process.kwargs["shell"] is False
    assert process.kwargs["stdin"] == subprocess.PIPE
    assert process.kwargs["stdout"] == subprocess.PIPE
    assert process.kwargs["stderr"] == subprocess.PIPE
    assert Path(process.kwargs["cwd"]).is_absolute()
    assert not Path(process.kwargs["cwd"]).exists()


def test_analyze_text_rejects_pipe_payload_over_one_mebibyte(monkeypatch):
    runtime = ("node", "doubao-run.cjs")
    monkeypatch.setattr(doubao_cli, "_resolve_cli", lambda: runtime)
    monkeypatch.setattr(doubao_cli.subprocess, "Popen", lambda *_args, **_kwargs: pytest.fail("must not spawn"))

    with pytest.raises(doubao_cli.DoubaoCliError) as failure:
        doubao_cli.analyze_text("prompt", "x" * (1024 * 1024), "unused", threading.Event())

    assert failure.value.code == "payload_too_large"


def test_analyze_text_maps_login_required_without_returning_remote_details(monkeypatch):
    runtime = ("node", "doubao-run.cjs")
    monkeypatch.setattr(doubao_cli, "_resolve_cli", lambda: runtime)

    class Process:
        pid = 12345
        returncode = 1

        def __init__(self, *_args, **_kwargs):
            pass

        def communicate(self, input=None, timeout=None):
            return b"", "login_required: private-account@example.com expired".encode()

    monkeypatch.setattr(doubao_cli.subprocess, "Popen", Process)
    monkeypatch.setattr(doubao_cli, "_kill_process_tree", lambda _process: None)

    with pytest.raises(doubao_cli.DoubaoCliError) as failure:
        doubao_cli.analyze_text("prompt", "transcript", "unused", threading.Event())

    assert failure.value.code == "doubao_not_logged_in"
    assert "private-account" not in str(failure.value)


def test_analyze_text_maps_timeout_and_kills_only_child_tree(monkeypatch):
    runtime = ("node", "doubao-run.cjs")
    monkeypatch.setattr(doubao_cli, "_resolve_cli", lambda: runtime)
    killed = []

    class Process:
        pid = 12345
        returncode = None

        def __init__(self, *_args, **_kwargs):
            pass

        def communicate(self, input=None, timeout=None):
            raise subprocess.TimeoutExpired("doubao", timeout)

    monkeypatch.setattr(doubao_cli.subprocess, "Popen", Process)
    monkeypatch.setattr(doubao_cli, "_kill_process_tree", lambda process: killed.append(process.pid))

    with pytest.raises(doubao_cli.DoubaoCliError) as failure:
        doubao_cli.analyze_text("prompt", "transcript", "unused", threading.Event(), timeout_seconds=0)

    assert failure.value.code == "provider_timeout"
    assert killed == [12345]


def test_shutdown_cancels_and_kills_only_registered_cli_processes(monkeypatch):
    doubao_cli.reset_shutdown_state()
    process = object()
    cancel_event = threading.Event()
    killed = []
    monkeypatch.setattr(doubao_cli, "_kill_process_tree", lambda target: killed.append(target))
    doubao_cli._register_process(process, cancel_event)  # type: ignore[arg-type]

    try:
        doubao_cli.shutdown_active_processes()
    finally:
        doubao_cli._unregister_process(process)  # type: ignore[arg-type]
        doubao_cli.reset_shutdown_state()

    assert cancel_event.is_set()
    assert killed == [process]
