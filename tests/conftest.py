"""Pytest fixtures: isolated SQLite database + Flask test client per test."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_NOVEL_MOCK", "1")
    monkeypatch.setenv("AI_NOVEL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AI_NOVEL_WORKER", "0")
    monkeypatch.setenv("AI_NOVEL_SECRET", "test-secret")
    from app import create_app
    application = create_app(start_worker=False, db_url="sqlite:///" + str(tmp_path / "test.db"))
    application.config.update(TESTING=True)
    yield application
    db = application.extensions["db"]
    db.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def worker(app):
    """Run one task synchronously through the real worker loop."""
    from app.workers.runner import WorkerRunner
    runner = WorkerRunner(app.extensions["db"], app.extensions["gateway"],
                          worker_id="test-worker")
    from app.application.generation_service import register_handlers
    register_handlers()
    yield runner
    runner.stop(timeout=1)


def _run_task(worker, task_id: int) -> None:
    from app.application.task_service import TaskService
    with worker.db.session() as session:
        service = TaskService(session)
        task = service.claim(worker.worker_id)
        assert task is not None, "no task to claim"
        assert task.id == task_id
        worker._execute(session, service, task)
