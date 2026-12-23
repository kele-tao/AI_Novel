"""SSE bridge: every persisted task event is mirrored to live subscribers."""
from __future__ import annotations

import queue

from app.infrastructure.event_bus import hub


def _drain(q: queue.Queue) -> list[dict]:
    items = []
    while True:
        try:
            items.append(q.get_nowait())
        except queue.Empty:
            return items


def test_task_events_are_broadcast_with_flat_payload(client, worker):
    sub_id = "test-sub"
    q = hub.subscribe(sub_id)
    try:
        project = client.post("/api/v1/projects", json={
            "title": "直播测试", "topic": "测试", "chapters": 1}).get_json()
        task_id = client.post(f"/api/v1/projects/{project['id']}/outline/generate",
                              json={"chapters": 1}).get_json()["task_id"]

        queued = _drain(q)
        assert [event["type"] for event in queued] == ["task_queued"]
        assert queued[0]["project_id"] == project["id"]
        assert queued[0]["task_id"] == task_id
        # SSE 客户端直接读 event.data 顶层字段，业务 payload 必须平铺上来
        assert queued[0]["task_type"] == "outline"
        assert queued[0]["id"]

        with worker.db.session() as session:
            from app.application.task_service import TaskService
            service = TaskService(session)
            task = service.claim(worker.worker_id)
            assert task is not None
            worker._execute(session, service, task)

        types = [event["type"] for event in _drain(q)]
        assert "task_started" in types
        assert "task_done" in types
    finally:
        hub.unsubscribe(sub_id)


def test_no_subscriber_is_silent(client):
    project = client.post("/api/v1/projects", json={
        "title": "安静测试", "topic": "测试", "chapters": 1})
    assert project.status_code == 201
    assert hub.subscriber_count() == 0
