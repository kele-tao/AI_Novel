"""Task queue endpoints: list, detail, pause/resume/cancel/retry."""
from __future__ import annotations

from sqlalchemy import select

from ..application.task_service import TaskService
from ..domain.errors import ErrorCode, NotFoundError
from ..models import GenerationTask, TaskEvent, TaskStep
from .common import api_route, body, db, listed, ok, pagination


def _task_view(session, task: GenerationTask) -> dict:
    steps = list(session.execute(
        select(TaskStep).where(TaskStep.task_id == task.id).order_by(TaskStep.seq)).scalars())
    return {
        "id": task.id, "project_id": task.project_id, "task_type": task.task_type,
        "status": task.status, "priority": task.priority, "progress": task.progress or {},
        "attempt": task.attempt, "max_attempts": task.max_attempts,
        "control_state": task.control_state, "error_code": task.error_code,
        "error_message": task.error_message,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "started_at": task.started_at.isoformat() if task.started_at else None,
        "finished_at": task.finished_at.isoformat() if task.finished_at else None,
        "steps": [{"id": s.id, "seq": s.seq, "step_type": s.step_type,
                   "target_chapter_id": s.target_chapter_id, "status": s.status,
                   "error_code": s.error_code, "error_message": s.error_message,
                   "checkpoint": s.checkpoint} for s in steps],
    }


@api_route("/tasks", ["GET"])
def list_tasks():
    page, page_size = pagination()
    project_id = _arg("project_id")
    status = _arg("status")
    with db().session() as session:
        stmt = select(GenerationTask)
        if project_id:
            stmt = stmt.where(GenerationTask.project_id == int(project_id))
        if status:
            stmt = stmt.where(GenerationTask.status == status)
        rows = list(session.execute(stmt.order_by(GenerationTask.id.desc())).scalars())
        items = [_task_view(session, t) for t in rows]
    start = (page - 1) * page_size
    return listed(items[start:start + page_size], total=len(items), page=page, page_size=page_size)


@api_route("/tasks/<int:task_id>", ["GET"])
def get_task(task_id):
    with db().session() as session:
        task = session.get(GenerationTask, task_id)
        if task is None:
            raise NotFoundError("任务不存在", code=ErrorCode.TASK_NOT_FOUND)
        data = _task_view(session, task)
        events = list(session.execute(
            select(TaskEvent).where(TaskEvent.task_id == task.id)
            .order_by(TaskEvent.id.desc()).limit(40)).scalars())
        data["events"] = [{"id": e.id, "type": e.event_type, "payload": e.payload or {},
                           "created_at": e.created_at.isoformat() if e.created_at else None}
                          for e in reversed(events)]
        return ok(data)


@api_route("/tasks/<int:task_id>/<string:control>", ["POST"])
def task_control(task_id, control):
    if control not in ("pause", "resume", "cancel", "retry"):
        raise NotFoundError("未知的控制指令：" + control, code=ErrorCode.TASK_NOT_FOUND)
    with db().session() as session:
        task = session.get(GenerationTask, task_id)
        if task is None:
            raise NotFoundError("任务不存在", code=ErrorCode.TASK_NOT_FOUND)
        TaskService(session).request_control(task, control)
        return ok(_task_view(session, task))


def _arg(name: str, default=None):
    from flask import request
    value = request.args.get(name)
    return value if value not in (None, "") else default
