"""Durable queue: lease, pause/resume/cancel, crash recovery, restart resume."""
from __future__ import annotations


def _project(client):
    return client.post("/api/v1/projects", json={
        "title": "断点续跑", "topic": "测试", "chapters": 3, "target_chapters": 3}).get_json()


def test_task_queue_busy_guard(client):
    project = _project(client)
    first = client.post(f"/api/v1/projects/{project['id']}/write", json={"count": 1})
    assert first.status_code == 202
    second = client.post(f"/api/v1/projects/{project['id']}/write", json={"count": 1})
    assert second.status_code == 409
    assert second.get_json()["error"]["code"] == "TASK_PROJECT_BUSY"


def test_pause_resume_cancel_flow(client):
    project = _project(client)
    task_id = client.post(f"/api/v1/projects/{project['id']}/write",
                          json={"count": 2}).get_json()["task_id"]
    detail = client.get(f"/api/v1/tasks/{task_id}").get_json()
    assert detail["status"] == "queued"
    assert len(detail["steps"]) == 2

    paused = client.post(f"/api/v1/tasks/{task_id}/pause")
    assert paused.status_code == 200
    assert paused.get_json()["status"] == "paused"

    resumed = client.post(f"/api/v1/tasks/{task_id}/resume")
    assert resumed.get_json()["status"] == "queued"

    cancelled = client.post(f"/api/v1/tasks/{task_id}/cancel")
    assert cancelled.get_json()["status"] == "cancelled"


def test_retry_rejected_for_finished_task(client, worker):
    project = _project(client)
    task_id = client.post(f"/api/v1/projects/{project['id']}/outline/generate",
                          json={"chapters": 1}).get_json()["task_id"]
    with worker.db.session() as session:
        from app.application.task_service import TaskService
        service = TaskService(session)
        task = service.claim(worker.worker_id)
        worker._execute(session, service, task)
    response = client.post(f"/api/v1/tasks/{task_id}/retry")
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "TASK_NOT_RETRYABLE"


def test_restart_recovery_requeues_orphan_running_task(client, app):
    from app.application.task_service import TaskService
    from app.models import GenerationTask
    from app.models.base import now_utc
    db = app.extensions["db"]
    project = _project(client)
    with db.session() as session:
        task = GenerationTask(project_id=project["id"], task_type="write", status="running",
                              payload={}, progress={}, active_slot="project:x")
        session.add(task)
        session.flush()
        task_id = task.id
        recovered = TaskService(session).recover_orphans()
        assert recovered == 1
    with db.session() as session:
        assert session.get(GenerationTask, task_id).status == "queued"


def test_idempotency_key_reuses_task(client):
    project = _project(client)
    headers = {"Idempotency-Key": "abc-123"}
    first = client.post(f"/api/v1/projects/{project['id']}/write", json={"count": 1},
                        headers=headers).get_json()
    second = client.post(f"/api/v1/projects/{project['id']}/write", json={"count": 1},
                         headers=headers).get_json()
    assert first["task_id"] == second["task_id"]
