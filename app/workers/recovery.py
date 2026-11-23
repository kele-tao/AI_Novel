"""Startup recovery: re-queue tasks orphaned by the previous process."""
from __future__ import annotations

import logging

from ..application.task_service import TaskService

log = logging.getLogger("app.recovery")


def run_recovery(db) -> dict:
    with db.session() as session:
        service = TaskService(session)
        expired = service.recover_expired()
        orphans = service.recover_orphans()
    if expired or orphans:
        log.warning("recovery: expired=%d orphans=%d", expired, orphans)
    return {"expired": expired, "orphans": orphans}
