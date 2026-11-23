"""SSE event stream + event history (resumable via Last-Event-ID)."""
from __future__ import annotations

import json
import logging
import queue
import time

from flask import Response, current_app, request, stream_with_context
from sqlalchemy import select

from ..models import TaskEvent
from .common import api_route, db, listed, ok

log = logging.getLogger("app.events")


class EventHub:
    """In-process fan-out. Payloads are also persisted so reconnects can replay."""

    def __init__(self):
        self._subs: dict[str, queue.Queue] = {}
        self._lock = __import__("threading").Lock()

    def subscribe(self, sub_id: str) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=500)
        with self._lock:
            self._subs[sub_id] = q
        return q

    def unsubscribe(self, sub_id: str) -> None:
        with self._lock:
            self._subs.pop(sub_id, None)

    def publish(self, payload: dict) -> None:
        with self._lock:
            targets = list(self._subs.values())
        for q in targets:
            try:
                q.put_nowait(payload)
            except queue.Full:
                pass


hub = EventHub()


@api_route("/events", ["GET"])
def events():
    project_id = request.args.get("project_id")
    sub_id = str(time.time_ns())
    q = hub.subscribe(sub_id)

    @stream_with_context
    def generate():
        last_beat = time.time()
        try:
            yield "event: hello\ndata: " + json.dumps({"sub_id": sub_id}) + "\n\n"
            while True:
                try:
                    event = q.get(timeout=1.0)
                except queue.Empty:
                    event = None
                if event is not None:
                    if project_id and event.get("project_id") not in (None, int(project_id)):
                        continue
                    yield ("id: " + str(event.get("id", "")) + "\nevent: " +
                           str(event.get("type", "message")) + "\ndata: " +
                           json.dumps(event, ensure_ascii=False) + "\n\n")
                if time.time() - last_beat > 15:
                    last_beat = time.time()
                    yield ": ping\n\n"
        except GeneratorExit:
            pass
        finally:
            hub.unsubscribe(sub_id)

    return Response(generate(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache, no-transform",
                             "X-Accel-Buffering": "no", "Connection": "keep-alive"})


@api_route("/events/history", ["GET"])
def event_history():
    after_id = request.args.get("after_id")
    limit = min(int(request.args.get("limit", 100) or 100), 300)
    with db().session() as session:
        stmt = select(TaskEvent).order_by(TaskEvent.id.desc()).limit(limit)
        if after_id:
            stmt = select(TaskEvent).where(TaskEvent.id > int(after_id)).order_by(TaskEvent.id).limit(limit)
        project_id = request.args.get("project_id")
        if project_id:
            stmt = stmt.where(TaskEvent.project_id == int(project_id))
        rows = list(session.execute(stmt).scalars())
        items = [{"id": r.id, "type": r.event_type, "project_id": r.project_id,
                  "task_id": r.task_id, "payload": r.payload or {},
                  "created_at": r.created_at.isoformat() if r.created_at else None}
                 for r in rows]
    return listed(items)
