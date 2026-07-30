"""
Lightweight in-process pub/sub.

Used to push live events (chapter start / progress / done / failed /
log lines) from the worker thread to SSE clients on the web side.

Each subscriber gets its own queue; if a subscriber falls behind, we
drop oldest events for it (live streaming > completeness).
"""
import queue
import threading
import time
from collections import defaultdict
from typing import Any, Dict, List


class EventBus:
    """Thread-safe broadcaster. Per-subscriber bounded queue."""

    def __init__(self, max_queue: int = 1000, max_subscribers: int = 64, sub_ttl: float = 600.0):
        self._subs: Dict[str, "queue.Queue"] = {}
        self._last_used: Dict[str, float] = {}
        self._lock = threading.Lock()
        self._max = max_queue
        self._max_subscribers = max_subscribers
        self._sub_ttl = sub_ttl

    def subscribe(self, sub_id: str) -> "queue.Queue":
        q: "queue.Queue" = queue.Queue(maxsize=self._max)
        with self._lock:
            self._gc_locked()
            if len(self._subs) >= self._max_subscribers and sub_id not in self._subs:
                # Hard cap on subscribers so a malicious/buggy client can't
                # hold us open indefinitely.
                raise RuntimeError("Too many SSE subscribers")
            self._subs[sub_id] = q
            self._last_used[sub_id] = time.time()
        return q

    def unsubscribe(self, sub_id: str) -> None:
        with self._lock:
            self._subs.pop(sub_id, None)
            self._last_used.pop(sub_id, None)

    def touch(self, sub_id: str) -> None:
        with self._lock:
            if sub_id in self._subs:
                self._last_used[sub_id] = time.time()

    def _gc_locked(self) -> None:
        now = time.time()
        expired = [sid for sid, t in self._last_used.items() if now - t > self._sub_ttl]
        for sid in expired:
            self._subs.pop(sid, None)
            self._last_used.pop(sid, None)

    def publish(self, event: dict) -> None:
        """Non-blocking broadcast. Slow subscribers get oldest events dropped."""
        event.setdefault("ts", time.time())
        with self._lock:
            self._gc_locked()
            subs = list(self._subs.items())
        for sid, q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(event)
                except queue.Full:
                    pass

    def publish_global(self, kind: str, **fields) -> None:
        self.publish({"kind": kind, **fields})

    def snapshot(self) -> List[dict]:
        """Debug helper."""
        with self._lock:
            self._gc_locked()
            return [{"id": sid, "qsize": q.qsize()} for sid, q in self._subs.items()]


# Module-level singleton — set in app factory.
bus: EventBus = EventBus()
