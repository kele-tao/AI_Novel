"""Step handler protocol + registry (M6 owns dispatch only, no business logic)."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Protocol

from sqlalchemy.orm import Session

log = logging.getLogger(__name__)


@dataclass
class StepContext:
    session: Session
    task: object
    step: object
    workspace: object
    payload: dict = field(default_factory=dict)

    def emit(self, event_type: str, payload: dict | None = None) -> None:
        """Record a task event in the *same* transaction as the step.

        SQLite allows a single writer; opening a second connection here would
        deadlock against the step's own write transaction.
        """
        from ..models import TaskEvent
        if self.session is None:  # pragma: no cover - defensive
            return
        self.session.add(TaskEvent(task_id=self.task.id, project_id=self.task.project_id,
                                   event_type=event_type, payload=payload or {}))


class StepHandler(Protocol):
    step_type: str

    def run(self, ctx: StepContext) -> dict: ...


_REGISTRY: dict[str, Callable[[StepContext], dict]] = {}


def register(step_type: str):
    def decorator(func):
        _REGISTRY[step_type] = func
        return func
    return decorator


def handler_for(step_type: str):
    return _REGISTRY.get(step_type)


def known_steps() -> list[str]:
    return sorted(_REGISTRY)
