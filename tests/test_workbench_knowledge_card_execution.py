from __future__ import annotations

from datetime import datetime, timezone

import pytest
from types import SimpleNamespace
import threading

from app.workbench.database import Database
from app.workbench.knowledge_card_options import get_task_options
from app.workbench.models import SourceKind, SourceRecord, StepKind, StepRecord
from app.workbench.repository import TaskRepository
from app.workbench.providers import TextResponse
from app.workbench.runner import RunnerError, TaskCancelled
from app.workbench.steps.model_call import authorized_doubao_cli_call


def _card_task(database: Database, *, execution: str, authorized: bool):
    return TaskRepository(database).create_task(
        SourceRecord(kind=SourceKind.URL, value="https://www.douyin.com/video/123", platform="douyin", source_id="123"),
        [
            StepRecord(id="download", kind=StepKind.DOWNLOAD, ordinal=0, status="queued"),
            StepRecord(id="transcribe", kind=StepKind.TRANSCRIBE, ordinal=1, status="queued", depends_on=["download"]),
            StepRecord(id="cards", kind=StepKind.KNOWLEDGE_CARDS, ordinal=2, status="queued", depends_on=["transcribe"]),
        ],
        knowledge_card_execution=execution,
        knowledge_card_cli_authorized=authorized,
    )


def test_task_creation_persists_cli_mode_and_authorization_atomically(tmp_path):
    database = Database(tmp_path / "workbench.sqlite3")
    database.migrate()

    _, task = _card_task(database, execution="doubao_cli", authorized=True)

    options = get_task_options(database, task.id)
    assert options["execution"] == "doubao_cli"
    assert options["cli_authorized_at"]
    with database.transaction() as connection:
        assert connection.execute("SELECT count(*) FROM knowledge_card_task_options WHERE task_id = ?", (task.id,)).fetchone()[0] == 1


def test_cloud_tasks_default_to_cloud_for_old_and_new_records(tmp_path):
    database = Database(tmp_path / "workbench.sqlite3")
    database.migrate()

    _, task = _card_task(database, execution="cloud_api", authorized=False)

    assert get_task_options(database, task.id) == {"execution": "cloud_api", "cli_authorized_at": None}


@pytest.mark.parametrize(
    ("execution", "authorized"),
    [("doubao_cli", False), ("cloud_api", True), ("other", False)],
)
def test_task_creation_rejects_inconsistent_cli_authorization(tmp_path, execution, authorized):
    database = Database(tmp_path / "workbench.sqlite3")
    database.migrate()

    with pytest.raises(ValueError):
        _card_task(database, execution=execution, authorized=authorized)

    with database.transaction() as connection:
        assert connection.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0


def test_get_task_options_treats_pre_migration_tasks_as_cloud(tmp_path):
    database = Database(tmp_path / "workbench.sqlite3")
    database.migrate()
    now = datetime.now(timezone.utc).isoformat()
    with database.transaction(write=True) as connection:
        connection.execute(
            "INSERT INTO assets (id, identity_key, source_kind, created_at) VALUES ('asset', 'asset', 'url', ?)",
            (now,),
        )
        connection.execute(
            "INSERT INTO tasks (id, asset_id, source_json, status, created_at, updated_at) VALUES ('legacy', 'asset', '{}', 'completed', ?, ?)",
            (now, now),
        )

    assert get_task_options(database, "legacy") == {"execution": "cloud_api", "cli_authorized_at": None}


def test_task_options_are_removed_with_the_task(tmp_path):
    database = Database(tmp_path / "workbench.sqlite3")
    database.migrate()
    _, task = _card_task(database, execution="doubao_cli", authorized=True)

    with database.transaction(write=True) as connection:
        connection.execute("DELETE FROM tasks WHERE id = ?", (task.id,))
        assert connection.execute(
            "SELECT * FROM knowledge_card_task_options WHERE task_id = ?", (task.id,)
        ).fetchone() is None


def _running_card_context(database: Database, *, authorized: bool = True):
    _, task = _card_task(database, execution="doubao_cli" if authorized else "cloud_api", authorized=authorized)
    now = datetime.now(timezone.utc).isoformat()
    with database.transaction(write=True) as connection:
        connection.execute("UPDATE tasks SET status = 'running' WHERE id = ?", (task.id,))
        connection.execute("UPDATE task_steps SET status = 'running' WHERE id = 'cards'")
        connection.execute(
            """INSERT INTO artifacts (id, task_id, step_id, kind, path, sha256, version, metadata_json, created_at)
               VALUES ('transcript', ?, 'transcribe', 'transcript', 'transcript.md', 'sha', 1, '{}', ?)""",
            (task.id, now),
        )
    return SimpleNamespace(
        task=task,
        step=SimpleNamespace(id="cards", kind=StepKind.KNOWLEDGE_CARDS, status="running"),
        repository=SimpleNamespace(database=database),
        cancel_event=threading.Event(),
        skip_event=threading.Event(),
    )


def test_authorized_cli_call_creates_auditable_unknown_cost_run(tmp_path):
    database = Database(tmp_path / "workbench.sqlite3")
    database.migrate()
    context = _running_card_context(database)
    calls = []

    result = authorized_doubao_cli_call(
        context,
        model_id="doubao-cli-2.38.2",
        input_artifact_ids=["transcript"],
        input_detail={"source_sha256": "source-hash"},
        operation=lambda: calls.append("called") or TextResponse(text="{}"),
    )

    assert result.text == "{}"
    assert calls == ["called"]
    with database.transaction() as connection:
        run = connection.execute("SELECT * FROM model_runs WHERE task_id = ?", (context.task.id,)).fetchone()
    assert run["provider_id"] == "doubao_cli"
    assert run["model_id"] == "doubao-cli-2.38.2"
    assert run["artifact_ids_json"] == '["transcript"]'
    assert run["status"] == "completed"
    assert '"known":false' in run["cost_json"]


def test_cli_call_requires_saved_task_authorization(tmp_path):
    database = Database(tmp_path / "workbench.sqlite3")
    database.migrate()
    context = _running_card_context(database, authorized=False)

    with pytest.raises(RunnerError) as failure:
        authorized_doubao_cli_call(
            context,
            model_id="doubao-cli-2.38.2",
            input_artifact_ids=["transcript"],
            input_detail={},
            operation=lambda: pytest.fail("must not call the CLI"),
        )

    assert failure.value.code == "model_consent_required"
    with database.transaction() as connection:
        assert connection.execute("SELECT count(*) FROM model_runs").fetchone()[0] == 0


def test_cli_error_is_recorded_and_mapped_without_remote_output(tmp_path):
    from app.workbench.providers.doubao_cli import DoubaoCliError

    database = Database(tmp_path / "workbench.sqlite3")
    database.migrate()
    context = _running_card_context(database)

    with pytest.raises(RunnerError) as failure:
        authorized_doubao_cli_call(
            context,
            model_id="doubao-cli-2.38.2",
            input_artifact_ids=["transcript"],
            input_detail={},
            operation=lambda: (_ for _ in ()).throw(DoubaoCliError("doubao_not_logged_in")),
        )

    assert failure.value.code == "doubao_not_logged_in"
    assert "doubao login" in str(failure.value)
    with database.transaction() as connection:
        run = connection.execute("SELECT status, error_code FROM model_runs").fetchone()
    assert tuple(run) == ("failed", "doubao_not_logged_in")


def test_cancelled_cli_call_does_not_leave_a_running_model_record(tmp_path):
    database = Database(tmp_path / "workbench.sqlite3")
    database.migrate()
    context = _running_card_context(database)
    context.cancel_event.set()

    with pytest.raises(TaskCancelled):
        authorized_doubao_cli_call(
            context,
            model_id="doubao-cli-2.38.2",
            input_artifact_ids=["transcript"],
            input_detail={},
            operation=lambda: pytest.fail("must not call the CLI"),
        )

    with database.transaction() as connection:
        assert connection.execute("SELECT count(*) FROM model_runs").fetchone()[0] == 0


def test_create_cards_uses_doubao_cli_without_cloud_profile_or_api_key(tmp_path, monkeypatch):
    import hashlib
    import json

    from app.workbench.config import AppConfig
    from app.workbench.prompts import DEFAULT_KNOWLEDGE_CARD_PROMPT
    from app.workbench.runner import StepContext
    from app.workbench.steps import create_cards as cards_module

    database = Database(tmp_path / "workbench.sqlite3")
    database.migrate()
    archive = tmp_path / "archive"
    archive.mkdir()
    transcript_path = archive / "transcript.md"
    transcript_text = "拍教程前明确目标，每次演示一个操作，结尾用例子验证结果。"
    transcript_path.write_text(transcript_text, encoding="utf-8")
    repo = TaskRepository(database)
    _, task = repo.create_task(
        SourceRecord(kind=SourceKind.URL, value="https://www.douyin.com/video/123", platform="douyin", source_id="123"),
        [
            StepRecord(id="download", kind=StepKind.DOWNLOAD, ordinal=0, status="completed"),
            StepRecord(id="transcribe", kind=StepKind.TRANSCRIBE, ordinal=1, status="completed", depends_on=["download"]),
            StepRecord(id="cards", kind=StepKind.KNOWLEDGE_CARDS, ordinal=2, status="running", depends_on=["transcribe"]),
        ],
        knowledge_card_execution="doubao_cli",
        knowledge_card_cli_authorized=True,
    )
    with database.transaction(write=True) as connection:
        connection.execute("UPDATE tasks SET status = 'running' WHERE id = ?", (task.id,))
        connection.execute(
            """INSERT INTO artifacts (id, task_id, step_id, kind, path, sha256, version, metadata_json, created_at)
               VALUES ('transcript', ?, 'transcribe', 'transcript', ?, ?, 1, '{}', 'now')""",
            (task.id, str(transcript_path), hashlib.sha256(transcript_path.read_bytes()).hexdigest()),
        )
    current_task = repo.get_task(task.id)
    context = StepContext(
        task=current_task,
        step=next(step for step in current_task.steps if step.id == "cards"),
        repository=repo,
        archive_root=archive,
        cancel_event=threading.Event(),
        progress=lambda *_args: None,
        transient_source_url="",
        app_config=AppConfig(database),
    )
    response_text = json.dumps({
        "title": "教程制作要点",
        "summary": "明确目标并逐步演示。",
        "key_points": ["一次演示一个操作", "结尾验证结果"],
        "takeaway": "让教程可以跟着完成。",
        "reminder": "",
    }, ensure_ascii=False)
    sent = []
    monkeypatch.setattr(cards_module.doubao_cli, "get_doubao_cli_status", lambda: {
        "status": "ready", "version": "2.38.2", "message": "豆包 CLI 2.38.2 已安装并登录。",
    })
    monkeypatch.setattr(cards_module.doubao_cli, "analyze_text", lambda *args: sent.append(args) or TextResponse(response_text))
    monkeypatch.setattr(cards_module, "register_bytes", lambda *_args, **_kwargs: SimpleNamespace(id="raw-response"))
    monkeypatch.setattr(
        cards_module,
        "authorized_doubao_cli_call",
        lambda _context, **kwargs: kwargs["operation"](),
    )

    result = cards_module.create_knowledge_cards(context)

    assert result[0]["title"] == "教程制作要点"
    assert result[0]["model_id"] == "doubao-cli-2.38.2"
    assert result[0]["source_artifact_ids"] == ["transcript"]
    assert sent[0][1] == transcript_text
    assert sent[0][2] == "doubao-cli-2.38.2"
    assert DEFAULT_KNOWLEDGE_CARD_PROMPT in sent[0][0]


def test_cli_card_is_excluded_from_cloud_profile_validation():
    from types import SimpleNamespace

    from app.workbench.api import _validate_step_consents

    runner = SimpleNamespace(config=SimpleNamespace(get_settings=lambda: {}))

    assert _validate_step_consents(
        runner,
        ["knowledge_cards"],
        [],
        profile=None,
        knowledge_card_execution="doubao_cli",
    ) == []


def test_other_cloud_steps_still_require_and_keep_their_consent(monkeypatch):
    from types import SimpleNamespace

    from app.workbench import api

    monkeypatch.setattr(api, "_model_configuration_ready", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(api, "get_provider_preset", lambda _provider: SimpleNamespace(transcription_mode="supported"))
    monkeypatch.setattr(api, "lookup_model_capability", lambda *_args: (None, None, None))
    runner = SimpleNamespace(config=SimpleNamespace(get_settings=lambda: {}))
    consent = api.StepConsentRequest(
        step_kind="analyze_comments",
        provider_id="zhipu",
        model_id="glm-5.3-flash",
        artifact_ids=[],
        authorized=True,
    )

    records = api._validate_step_consents(
        runner,
        ["knowledge_cards", "analyze_comments"],
        [consent],
        profile={"provider_id": "zhipu", "model_id": "glm-5.3-flash"},
        knowledge_card_execution="doubao_cli",
    )

    assert [item.step_kind for item in records] == ["analyze_comments"]


def test_local_doubao_status_api_returns_adapter_status(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.workbench import api
    from app.workbench.config import AppConfig
    from app.workbench.runner import TaskRunner

    database = Database(tmp_path / "workbench.sqlite3")
    database.migrate()
    application = FastAPI()
    application.state.workbench_runner = TaskRunner(database, AppConfig(database))
    application.include_router(api._router)
    monkeypatch.setattr(api.doubao_cli, "get_doubao_cli_status", lambda: {
        "status": "not_logged_in", "version": "2.38.2", "message": "豆包 CLI 尚未登录。",
    })

    with TestClient(application, base_url="http://localhost") as client:
        response = client.get("/api/v1/local-doubao/status")

    assert response.status_code == 200
    assert response.json() == {
        "status": "not_logged_in", "version": "2.38.2", "message": "豆包 CLI 尚未登录。",
    }


def test_create_task_request_defaults_to_cloud_and_accepts_cli_authorization():
    from app.workbench.api import CreateTaskRequest

    legacy = CreateTaskRequest(steps=["download"])
    cli = CreateTaskRequest(
        steps=["download", "transcribe", "knowledge_cards"],
        knowledge_card_execution="doubao_cli",
        knowledge_card_cli_authorized=True,
    )

    assert legacy.knowledge_card_execution == "cloud_api"
    assert legacy.knowledge_card_cli_authorized is False
    assert cli.knowledge_card_execution == "doubao_cli"
    assert cli.knowledge_card_cli_authorized is True

