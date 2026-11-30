"""Per-task text AI execution mode and local CLI authorization."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from .database import Database


CLOUD_API = "cloud_api"
DOUBAO_CLI = "doubao_cli"
EXECUTIONS = frozenset({CLOUD_API, DOUBAO_CLI})
TEXT_AI_STEPS = frozenset({"analyze_comments", "knowledge_cards", "generate_scripts"})


def validate_options(execution: str, cli_authorized: bool, has_text_ai_steps: bool) -> None:
    if execution not in EXECUTIONS:
        raise ValueError("text AI execution mode is invalid")
    if not has_text_ai_steps and (execution != CLOUD_API or cli_authorized):
        raise ValueError("text AI options require a supported task step")
    if execution == DOUBAO_CLI and not cli_authorized:
        raise ValueError("Doubao CLI task requires explicit material authorization")
    if execution == CLOUD_API and cli_authorized:
        raise ValueError("cloud API task cannot carry Doubao CLI authorization")


def insert_options(
    connection: sqlite3.Connection,
    task_id: str,
    *,
    execution: str,
    cli_authorized: bool,
    execution_scope: str = "knowledge_cards",
) -> None:
    """Insert options inside the same transaction that creates the task."""
    if execution_scope not in {"knowledge_cards", "text_ai"}:
        raise ValueError("text AI execution scope is invalid")
    authorized_at = datetime.now(timezone.utc).isoformat() if cli_authorized else None
    connection.execute(
        """INSERT INTO knowledge_card_task_options
           (task_id, execution, cli_authorized_at, execution_scope)
           VALUES (?, ?, ?, ?)""",
        (task_id, execution, authorized_at, execution_scope),
    )


def get_task_options(database: Database, task_id: str) -> dict[str, str | None]:
    with database.transaction() as connection:
        row = connection.execute(
            "SELECT execution, cli_authorized_at FROM knowledge_card_task_options WHERE task_id = ?",
            (task_id,),
        ).fetchone()
    if row is None:
        return {"execution": CLOUD_API, "cli_authorized_at": None}
    return {
        "execution": str(row["execution"]),
        "cli_authorized_at": str(row["cli_authorized_at"]) if row["cli_authorized_at"] else None,
    }


def get_step_options(
    database: Database,
    task_id: str,
    step_kind: str,
    *,
    step_id: str | None = None,
) -> dict[str, str | None]:
    """Resolve a step's mode while preserving legacy card-only authorization."""
    if step_kind == "analyze_structure":
        with database.transaction() as connection:
            query = (
                "SELECT c.provider_id, c.model_id, c.authorized_at FROM consents c "
                "JOIN task_steps s ON s.task_id = c.task_id AND s.kind = c.step_kind "
                "WHERE c.task_id = ? AND c.step_kind = ? AND c.authorized = 1 "
                "AND c.artifact_ids_json = s.input_artifact_ids_json"
            )
            params: tuple[object, ...] = (task_id, step_kind)
            if step_id is not None:
                query += " AND s.id = ?"
                params += (step_id,)
            query += " ORDER BY c.rowid DESC LIMIT 1"
            row = connection.execute(query, params).fetchone()
        if row is None:
            return {"execution": CLOUD_API, "cli_authorized_at": None, "model_id": None}
        is_local = str(row["provider_id"]) == DOUBAO_CLI
        return {
            "execution": DOUBAO_CLI if is_local else CLOUD_API,
            "cli_authorized_at": str(row["authorized_at"]) if is_local else None,
            "model_id": str(row["model_id"]),
        }
    if step_kind not in TEXT_AI_STEPS:
        return {"execution": CLOUD_API, "cli_authorized_at": None}
    with database.transaction() as connection:
        row = connection.execute(
            """SELECT execution, cli_authorized_at, execution_scope
               FROM knowledge_card_task_options WHERE task_id = ?""",
            (task_id,),
        ).fetchone()
    if row is None:
        return {"execution": CLOUD_API, "cli_authorized_at": None}
    if row["execution_scope"] != "text_ai" and step_kind != "knowledge_cards":
        return {"execution": CLOUD_API, "cli_authorized_at": None}
    return {
        "execution": str(row["execution"]),
        "cli_authorized_at": str(row["cli_authorized_at"]) if row["cli_authorized_at"] else None,
    }


def get_text_ai_execution(database: Database, task_id: str) -> str:
    """Return the unified mode; legacy card-only tasks remain cloud for other steps."""
    with database.transaction() as connection:
        row = connection.execute(
            "SELECT execution, execution_scope FROM knowledge_card_task_options WHERE task_id = ?",
            (task_id,),
        ).fetchone()
    if row is None or row["execution_scope"] != "text_ai":
        return CLOUD_API
    return str(row["execution"])


def reauthorize_cli_retry(
    database: Database,
    task_id: str,
    step_kind: str = "knowledge_cards",
    *,
    step_id: str | None = None,
) -> bool:
    """Record a fresh, explicit confirmation before a retry can resend text."""
    with database.transaction(write=True) as connection:
        if step_kind == "analyze_structure":
            if step_id is None:
                return False
            authorized_at = datetime.now(timezone.utc).isoformat()
            cursor = connection.execute(
                """UPDATE consents SET authorized_at = ? WHERE rowid = (
                       SELECT c.rowid FROM consents c
                       JOIN task_steps s ON s.task_id = c.task_id AND s.kind = c.step_kind
                       WHERE c.task_id = ? AND c.step_kind = ? AND c.provider_id = 'doubao_cli'
                         AND c.authorized = 1 AND c.artifact_ids_json = s.input_artifact_ids_json
                         AND s.id = ? ORDER BY c.rowid DESC LIMIT 1
                   )""",
                (authorized_at, task_id, step_kind, step_id),
            )
            return cursor.rowcount == 1
        if step_kind not in TEXT_AI_STEPS:
            return False
        cursor = connection.execute(
            """UPDATE knowledge_card_task_options SET cli_authorized_at = ?
               WHERE task_id = ? AND execution = 'doubao_cli'
                 AND (execution_scope = 'text_ai' OR ? = 'knowledge_cards')""",
            (datetime.now(timezone.utc).isoformat(), task_id, step_kind),
        )
        return cursor.rowcount == 1


__all__ = [
    "CLOUD_API",
    "DOUBAO_CLI",
    "EXECUTIONS",
    "TEXT_AI_STEPS",
    "get_task_options",
    "get_step_options",
    "get_text_ai_execution",
    "insert_options",
    "reauthorize_cli_retry",
    "validate_options",
]
