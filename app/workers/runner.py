"""
Worker loop (M6): lease a task, execute its pending steps in order, heartbeat,
honour pause/cancel control, and persist progress after every step.
"""
from __future__ import annotations

import logging
import socket
import threading
import time
import uuid

from ..config import settings
from ..models import GenerationTask, TaskStep
from ..models.base import now_utc
from .protocol import StepContext, handler_for

log = logging.getLogger("app.worker")


class WorkerRunner:
    def __init__(self, db, gateway, worker_id: str | None = None):
        self.db = db
        self.gateway = gateway
        self.worker_id = worker_id or (socket.gethostname() + "-" + str(uuid.uuid4())[:8])
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.last_beat = now_utc()
        self.processed = 0

    # -------------------------------------------------------------- lifecycle
    def start(self) -> None:
        from ..application.generation_service import register_handlers
        register_handlers()
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="ai-novel-worker", daemon=True)
        self._thread.start()
        log.info("worker %s started", self.worker_id)

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)
        log.info("worker stopped")

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # ------------------------------------------------------------------ loop
    def _loop(self) -> None:
        from ..application.task_service import TaskService
        while not self._stop.is_set():
            self.last_beat = now_utc()
            try:
                with self.db.session() as session:
                    service = TaskService(session)
                    recovered = service.recover_expired()
                    if recovered:
                        log.info("recovered %d expired task(s)", recovered)
                    task = service.claim(self.worker_id)
                    if task is None:
                        continue
                    self._execute(session, service, task)
            except Exception:
                log.exception("worker iteration failed")
                time.sleep(1.5)
                continue
            time.sleep(settings.worker_poll_interval)

    # --------------------------------------------------------------- execute
    def _execute(self, session, service, task: GenerationTask) -> None:
        # make the gateway reachable from step handlers
        from ..domain.errors import AppError
        from sqlalchemy import select
        steps = list(session.execute(
            select(TaskStep).where(TaskStep.task_id == task.id)
            .order_by(TaskStep.seq)).scalars())
        total = len(steps)
        done = sum(1 for s in steps if s.status == "done")
        task.progress = {"done": done, "total": total,
                         "message": "开始执行 " + task.task_type}
        self.processed += 1
        try:
            for step in steps:
                session.refresh(task)
                if task.control_state == "cancel" or task.status == "cancelled":
                    step.status = "skipped" if step.status == "pending" else step.status
                    session.commit()
                    service.release(task, status="cancelled")
                    service.emit(task, "task_cancelled", {"step": step.seq})
                    return
                if task.control_state == "pause":
                    service.release(task, status="paused")
                    service.emit(task, "task_paused", {"step": step.seq})
                    return
                if step.status == "done":
                    continue
                handler = handler_for(step.step_type)
                if handler is None:
                    raise RuntimeError("没有注册的步骤处理器：" + step.step_type)
                step.status = "running"
                step.attempt = int(step.attempt or 0) + 1
                step.started_at = now_utc()
                service.heartbeat(task)
                session.commit()
                try:
                    ctx = StepContext(session=session, task=task, step=step,
                                      workspace=self, payload=task.payload or {})
                    checkpoint = handler(ctx) or {}
                    step.checkpoint = checkpoint
                    step.status = "done"
                    step.finished_at = now_utc()
                    done += 1
                    service.set_progress(task, done, total,
                                         "已完成 " + str(done) + "/" + str(total))
                    service.emit(task, "step_done", {"step": step.seq,
                                                     "type": step.step_type,
                                                     "checkpoint": checkpoint})
                    session.commit()
                except AppError as exc:
                    session.rollback()
                    self._fail_step(session, service, task, step, exc.code.value, exc.message)
                    return
                except Exception as exc:  # unexpected
                    session.rollback()
                    log.exception("step %s failed", step.step_type)
                    self._fail_step(session, service, task, step, "INTERNAL_ERROR", str(exc))
                    return
            service.release(task, status="done")
            service.emit(task, "task_done", {"chapters": total})
            session.commit()
        except Exception as exc:  # pragma: no cover - defensive
            session.rollback()
            log.exception("task %s crashed", task.id)
            try:
                with self.db.session() as fresh:
                    fresh_task = fresh.get(GenerationTask, task.id)
                    if fresh_task:
                        fresh_task.status = "failed"
                        fresh_task.error_code = "INTERNAL_ERROR"
                        fresh_task.error_message = str(exc)
                        fresh_task.lease_owner = None
                        fresh_task.lease_until = None
                        fresh_task.finished_at = now_utc()
            except Exception:
                log.exception("failed to mark task %s as failed", task.id)

    def _fail_step(self, session, service, task, step, code: str, message: str) -> None:
        step.status = "failed"
        step.error_code = code
        step.error_message = message[:2000]
        step.finished_at = now_utc()
        task.status = "failed"
        task.error_code = code
        task.error_message = message[:2000]
        task.lease_owner = None
        task.lease_until = None
        task.finished_at = now_utc()
        task.active_slot = None
        service.emit(task, "task_failed", {"step": step.seq, "code": code,
                                           "message": message[:400]})
        session.commit()

    # ------------------------------------------------------------- helpers
    def emit(self, task, event_type: str, payload: dict, session=None) -> None:
        """Record a task event.

        Callers inside a step must pass `session=` so the event joins the step's
        transaction; a second connection would deadlock on SQLite's writer lock.
        """
        from ..models import TaskEvent
        event = TaskEvent(task_id=task.id, project_id=task.project_id,
                          event_type=event_type, payload=payload or {})
        if session is not None:
            session.add(event)
            return
        with self.db.session() as own:
            own.add(event)
