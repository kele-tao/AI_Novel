"""In-process fan-out of task events to live SSE subscribers.

Every ``task_event`` row inserted (queue control, worker steps, pipeline
milestones) is mirrored to subscribers by ``publish_task_event``, so the SSE
stream and the persisted event history are the same source of truth.
"""
from __future__ import annotations

import queue
import threading
from datetime import datetime, timezone


class EventHub:
    """One queue per subscriber; a full queue drops rather than blocks a writer."""

    def __init__(self):
        self._subs: dict[str, queue.Queue] = {}
        self._lock = threading.Lock()

    def subscribe(self, sub_id: str) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=500)
        with self._lock:
            self._subs[sub_id] = q
        return q

    def unsubscribe(self, sub_id: str) -> None:
        with self._lock:
            self._subs.pop(sub_id, None)

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subs)

    def publish(self, payload: dict) -> None:
        with self._lock:
            targets = list(self._subs.values())
        for q in targets:
            try:
                q.put_nowait(payload)
            except queue.Full:
                pass


hub = EventHub()


def publish_task_event(event) -> None:
    """Broadcast an inserted TaskEvent row to SSE subscribers.

    The payload fields are flattened to the top level (``message``, ``chapter_id``
    ...) because that is what the browser client reads directly off ``event.data``.
    """
    if hub.subscriber_count() == 0:
        return
    data = dict(event.payload or {})
    data.update({
        "id": event.id,
        "type": event.event_type,
        "project_id": event.project_id,
        "task_id": event.task_id,
        "created_at": (event.created_at or datetime.now(timezone.utc)).isoformat(),
    })
    hub.publish(data)
