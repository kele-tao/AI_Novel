"""
Durable task queue (REQ-OPS-01).

Tasks and their steps live in the database.  A worker leases a task by writing
`lease_owner` + `lease_until`; the runner heartbeats while executing, and the
recovery scan re-queues tasks whose lease expired (crash / restart).  Steps are
checkpointed, so a resumed task skips finished work — no duplicated chapters,
no placeholder files.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Iterable

from sqlalchemy import select, update

from ..config import settings
from ..domain.errors import ConflictError, ErrorCode, NotFoundError, TaskError
from ..models import GenerationTask, NovelProject, TaskEvent, TaskStep
from ..models.base import now_utc

log = logging.getLogger(__name__)

ACTIVE_STATUSES = ("queued", "running", "paused")
TERMINAL = ("done", "failed", "cancelled")


def _now() -> datetime:
    return now_utc()


class TaskService:
    def __init__(self, session):
        self.session = session

    # ------------------------------------------------------------- enqueue
    def enqueue(self, *, project: NovelProject, task_type: str, payload: dict,
                steps: Iterable[tuple[str, int | None]],
                idempotency_key: str | None = None,
                priority: int = 100) -> GenerationTask:
        if idempotency_key:
            existing = self.session.execute(
                select(GenerationTask).where(GenerationTask.idempotency_key == idempotency_key)
            ).scalar_one_or_none()
            if existing is not None:
                return existing
        if task_type != "import":
            busy = self.session.execute(
                select(GenerationTask).where(GenerationTask.project_id == project.id,
                                            GenerationTask.status.in_(ACTIVE_STATUSES))
            ).scalars().first()
            if busy is not None:
                raise ConflictError(
                    "该作品已有进行中的任务（#" + str(busy.id) + "，状态 " + busy.status +
                    "），请等待完成、暂停或取消后再提交",
                    code=ErrorCode.TASK_PROJECT_BUSY,
                    details={"task_id": busy.id, "status": busy.status})
        task = GenerationTask(
            tenant_id=project.tenant_id or 1,
            project_id=project.id,
            task_type=task_type,
            status="queued",
            priority=priority,
            payload=payload,
            progress={"done": 0, "total": 0, "message": "排队中"},
            attempt=0,
            max_attempts=3,
            idempotency_key=idempotency_key,
            active_slot="project:" + str(project.id),
        )
        self.session.add(task)
        self.session.flush()
        total = 0
        for seq, (step_type, chapter_id) in enumerate(steps, start=1):
            self.session.add(TaskStep(task_id=task.id, seq=seq, step_type=step_type,
                                      target_chapter_id=chapter_id, status="pending"))
            total += 1
        task.progress = {"done": 0, "total": total, "message": "排队中"}
        self.emit(task, "task_queued", {"task_type": task_type, "steps": total})
        log.info("task %s enqueued type=%s steps=%s", task.id, task_type, total)
        return task

    # --------------------------------------------------------------- claim
    def claim(self, worker_id: str) -> GenerationTask | None:
        now = _now()
        stmt = (
            select(GenerationTask)
            .where(GenerationTask.status == "queued")
            .order_by(GenerationTask.priority.asc(), GenerationTask.id.asc())
            .limit(1)
        )
        task = self.session.execute(stmt).scalars().first()
        if task is None:
            return None
        task.status = "running"
        task.lease_owner = worker_id
        task.lease_until = now + timedelta(seconds=settings.lease_seconds)
        task.heartbeat_at = now
        task.started_at = task.started_at or now
        task.attempt = int(task.attempt or 0) + 1
        task.control_state = None
        self.emit(task, "task_started", {"worker": worker_id})
        return task

    def heartbeat(self, task: GenerationTask) -> None:
        task.heartbeat_at = _now()
        task.lease_until = _now() + timedelta(seconds=settings.lease_seconds)

    def release(self, task: GenerationTask, *, status: str | None = None) -> None:
        if status:
            task.status = status
        task.lease_owner = None
        task.lease_until = None
        if task.status in TERMINAL:
            task.finished_at = _now()
            task.active_slot = None

    # --------------------------------------------------------- control
    def request_control(self, task: GenerationTask, control: str) -> GenerationTask:
        if control == "pause":
            if task.status not in ("queued", "running"):
                raise TaskError("任务当前状态不可暂停：" + task.status,
                                code=ErrorCode.TASK_NOT_RETRYABLE)
            task.control_state = "pause"
            if task.status == "queued":
                task.status = "paused"
            self.emit(task, "task_paused", {})
        elif control == "resume":
            if task.status == "paused":
                task.status = "queued"
            task.control_state = None
            self.emit(task, "task_resumed", {})
        elif control == "cancel":
            if task.status in ("done", "cancelled"):
                raise TaskError("任务已结束：" + task.status, code=ErrorCode.TASK_NOT_RETRYABLE)
            task.control_state = "cancel"
            if task.status in ("queued", "paused"):
                task.status = "cancelled"
                task.active_slot = None
                task.finished_at = _now()
            self.emit(task, "task_cancel_requested", {})
        elif control == "retry":
            if task.status not in ("failed", "cancelled"):
                raise TaskError("只有失败或取消的任务可重试", code=ErrorCode.TASK_NOT_RETRYABLE)
            task.status = "queued"
            task.attempt = 0
            task.error_code = None
            task.error_message = None
            task.control_state = None
            task.finished_at = None
            task.active_slot = "project:" + str(task.project_id)
            self.emit(task, "task_retried", {})
        else:
            raise TaskError("未知的控制指令：" + control)
        task.updated_at = _now()
        return task

    # ------------------------------------------------------------- events
    def emit(self, task: GenerationTask, event_type: str, payload: dict) -> TaskEvent:
        event = TaskEvent(task_id=task.id, project_id=task.project_id,
                          event_type=event_type, payload=payload or {})
        self.session.add(event)
        return event

    def set_progress(self, task: GenerationTask, done: int, total: int, message: str) -> None:
        task.progress = {"done": done, "total": total, "message": message}
        task.updated_at = _now()

    # ----------------------------------------------------------- recovery
    def recover_expired(self, limit: int = 50) -> int:
        now = _now()
        rows = self.session.execute(
            select(GenerationTask).where(GenerationTask.status == "running",
                                         GenerationTask.lease_until.is_not(None),
                                         GenerationTask.lease_until < now).limit(limit)
        ).scalars().all()
        for task in rows:
            log.warning("recovering task %s (lease expired at %s)", task.id, task.lease_until)
            task.status = "queued"
            task.lease_owner = None
            task.lease_until = None
            self.emit(task, "task_recovered", {"reason": "lease_expired"})
        return len(rows)

    def recover_orphans(self) -> int:
        """Tasks left 'running' by a previous process with no lease owner."""
        rows = self.session.execute(
            select(GenerationTask).where(GenerationTask.status == "running",
                                         GenerationTask.lease_owner.is_(None))
        ).scalars().all()
        for task in rows:
            task.status = "queued"
            self.emit(task, "task_recovered", {"reason": "orphan"})
        return len(rows)
