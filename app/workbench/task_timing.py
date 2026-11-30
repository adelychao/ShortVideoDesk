"""Timing for the original workflow recorded in a task's step history."""

from dataclasses import dataclass
from datetime import datetime
from sqlite3 import Connection

from .models import StepKind, StepRecord, StepStatus, TaskRecord, TaskStatus


@dataclass(frozen=True)
class MainWorkflowTiming:
    running_since: datetime | None = None
    elapsed_seconds: int | None = None


def main_workflow_steps(connection: Connection, task: TaskRecord) -> list[StepRecord]:
    # zhw 2026-11-28 10:04:09：新任务以索引收尾，按需步骤只追加到原流程之后。
    index = next((step for step in task.steps if step.kind is StepKind.INDEX), None)
    if index is not None:
        return [step for step in task.steps if step.ordinal <= index.ordinal]

    # 旧任务可能没有索引，用按需步骤的独立输入识别追加位置。
    selections = {
        row[0] for row in connection.execute(
            "SELECT id FROM artifacts WHERE task_id = ? AND kind = 'script_input_selection'",
            (task.id,),
        )
    }
    first_followup = min((
        step.ordinal for step in task.steps
        if (step.kind in {StepKind.ANALYZE_COMMENTS, StepKind.ANALYZE_STRUCTURE} and not step.depends_on)
        or (step.kind is StepKind.GENERATE_SCRIPTS and selections.intersection(step.input_artifact_ids))
    ), default=None)
    if first_followup is None:
        return task.steps
    return [step for step in task.steps if step.ordinal < first_followup]


def main_workflow_timing(task: TaskRecord, steps: list[StepRecord]) -> MainWorkflowTiming:
    if task.main_workflow_elapsed_seconds is not None:
        return MainWorkflowTiming(elapsed_seconds=task.main_workflow_elapsed_seconds)
    started_at = min((step.started_at for step in steps if step.started_at is not None), default=None)
    if started_at is None:
        return MainWorkflowTiming()
    if task.status == TaskStatus.RUNNING.value and any(step.status == StepStatus.RUNNING.value for step in steps):
        return MainWorkflowTiming(running_since=started_at)
    finished_at = max((step.finished_at for step in steps if step.finished_at is not None), default=None)
    if finished_at is None:
        return MainWorkflowTiming()
    return MainWorkflowTiming(elapsed_seconds=max(0, int((finished_at - started_at).total_seconds())))


def freeze_main_workflow_timing(connection: Connection, task: TaskRecord, steps: list[StepRecord]) -> None:
    if task.main_workflow_elapsed_seconds is not None:
        return
    timing = main_workflow_timing(task, steps)
    if timing.elapsed_seconds is not None:
        connection.execute(
            "UPDATE tasks SET main_workflow_elapsed_seconds = ? WHERE id = ? AND main_workflow_elapsed_seconds IS NULL",
            (timing.elapsed_seconds, task.id),
        )
