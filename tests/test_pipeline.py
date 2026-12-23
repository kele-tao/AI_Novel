"""The P0 generation pipeline: plan -> context -> prose -> review -> version -> bible."""
from __future__ import annotations

import pytest


@pytest.fixture()
def project(client):
    response = client.post("/api/v1/projects", json={
        "title": "钟楼七分钟", "topic": "钟楼被人拨慢七分钟", "chapters": 3,
        "target_chapters": 3, "target_words": 900})
    assert response.status_code == 201
    return response.get_json()


def _run(client, worker, task_id):
    with worker.db.session() as session:
        from app.application.task_service import TaskService
        service = TaskService(session)
        task = service.claim(worker.worker_id)
        assert task is not None and task.id == task_id
        worker._execute(session, service, task)
    return client.get(f"/api/v1/tasks/{task_id}").get_json()


def test_outline_generates_book_plan_and_foreshadow_ledger(client, worker, project):
    task_id = client.post(f"/api/v1/projects/{project['id']}/outline/generate",
                          json={"chapters": 3}).get_json()["task_id"]
    task = _run(client, worker, task_id)
    assert task["status"] == "done", task.get("error_message")

    plans = client.get(f"/api/v1/projects/{project['id']}/plans").get_json()
    assert plans["book"] is not None
    assert plans["book"]["content"]["logline"]
    assert len(plans["volumes"]) >= 1

    foreshadows = client.get(f"/api/v1/projects/{project['id']}/bible/foreshadows").get_json()
    assert foreshadows["total"] >= 8, "验收标准要求规划阶段登记不少于 8 条伏笔"

    # every pre-created chapter must be adopted by a volume (no orphans)
    chapter_tree = client.get(f"/api/v1/projects/{project['id']}/tree").get_json()
    assert not chapter_tree["orphan_chapters"], "大纲生成后章节应归属到卷"
    assert all(volume["chapters"] for volume in chapter_tree["volumes"])


def test_chapter_generation_produces_version_review_and_patch(client, worker, project):
    _run(client, worker, client.post(f"/api/v1/projects/{project['id']}/outline/generate",
                                     json={"chapters": 2}).get_json()["task_id"])
    task_id = client.post(f"/api/v1/projects/{project['id']}/write",
                          json={"count": 1}).get_json()["task_id"]
    task = _run(client, worker, task_id)
    assert task["status"] == "done", task.get("error_message")

    chapters = client.get(f"/api/v1/projects/{project['id']}/chapters").get_json()["items"]
    done = [c for c in chapters if c["status"] == "ready"]
    assert len(done) == 1
    chapter_id = done[0]["id"]

    detail = client.get(f"/api/v1/chapters/{chapter_id}").get_json()
    assert detail["word_count"] > 200
    assert "# 内容生成失败" not in detail["content_md"]

    versions = client.get(f"/api/v1/chapters/{chapter_id}/versions").get_json()["items"]
    assert len(versions) == 1 and versions[0]["source"] == "generated"

    reviews = client.get(f"/api/v1/chapters/{chapter_id}/reviews").get_json()["items"]
    assert reviews and reviews[0]["scores"]["overall"] > 0

    patches = client.get(f"/api/v1/projects/{project['id']}/bible/patches").get_json()["items"]
    assert patches, "生成后应产出圣经补丁"
    # incremental bible update: applied automatically when the merge is unambiguous
    summary = client.get(f"/api/v1/projects/{project['id']}/bible").get_json()
    assert summary["entity_total"] >= 1, "生成后故事圣经应被增量更新"
    assert summary["revision"] >= 1
    assert patches[0]["status"] in ("applied", "conflict", "pending")
    if patches[0]["status"] != "applied":
        applied = client.post(f"/api/v1/bible/patches/{patches[0]['id']}/apply")
        assert applied.status_code == 200


def test_context_assembly_has_all_sections_and_budget(client, worker, project):
    _run(client, worker, client.post(f"/api/v1/projects/{project['id']}/outline/generate",
                                     json={"chapters": 2}).get_json()["task_id"])
    _run(client, worker, client.post(f"/api/v1/projects/{project['id']}/write",
                                     json={"count": 1}).get_json()["task_id"])
    chapters = client.get(f"/api/v1/projects/{project['id']}/chapters").get_json()["items"]
    chapter_id = chapters[1]["id"]
    payload = client.get(f"/api/v1/chapters/{chapter_id}/context").get_json()
    sections = payload["stats"]["sections"]
    assert set(sections) == {"bible", "plan", "recent", "recall"}
    assert sections["recent"]["tokens"] > 0, "第二章必须携带第一章全文（而非摘要滑窗）"
    assert payload["stats"]["total_tokens"] <= payload["stats"]["budget"]


def test_rewrite_creates_new_version(client, worker, project):
    _run(client, worker, client.post(f"/api/v1/projects/{project['id']}/outline/generate",
                                     json={"chapters": 2}).get_json()["task_id"])
    _run(client, worker, client.post(f"/api/v1/projects/{project['id']}/write",
                                     json={"count": 1}).get_json()["task_id"])
    chapter_id = client.get(f"/api/v1/projects/{project['id']}/chapters").get_json()["items"][0]["id"]
    task_id = client.post(f"/api/v1/chapters/{chapter_id}/rewrite",
                          json={"instruction": "更克制一些"}).get_json()["task_id"]
    assert _run(client, worker, task_id)["status"] == "done"
    versions = client.get(f"/api/v1/chapters/{chapter_id}/versions").get_json()["items"]
    assert len(versions) == 2
    assert versions[0]["source"] == "rewritten"


def test_project_status_follows_writing_progress(client, worker, project):
    """作品状态由已写章节数驱动：大纲后规划中 → 写了一部分写作中 → 全部写完已完成。"""
    _run(client, worker, client.post(f"/api/v1/projects/{project['id']}/outline/generate",
                                     json={"chapters": 2}).get_json()["task_id"])
    assert client.get(f"/api/v1/projects/{project['id']}").get_json()["status"] == "planning"

    _run(client, worker, client.post(f"/api/v1/projects/{project['id']}/write",
                                     json={"count": 1}).get_json()["task_id"])
    assert client.get(f"/api/v1/projects/{project['id']}").get_json()["status"] == "writing"

    _run(client, worker, client.post(f"/api/v1/projects/{project['id']}/write",
                                     json={"force": False}).get_json()["task_id"])
    detail = client.get(f"/api/v1/projects/{project['id']}").get_json()
    assert detail["status"] == "done"
    assert detail["written_count"] == detail["chapter_count"]

    # 新增一章后，已完成的作品应回到「写作中」；补上正文后再次回到「已完成」
    created = client.post(f"/api/v1/projects/{project['id']}/chapters", json={"title": "番外"})
    assert created.status_code == 201
    chapter_id = created.get_json()["id"]
    assert client.get(f"/api/v1/projects/{project['id']}").get_json()["status"] == "writing"
    saved = client.post(f"/api/v1/chapters/{chapter_id}/versions",
                        json={"content_md": "番外正文。\n\n这是一段补充内容。"})
    assert saved.status_code == 201
    assert client.get(f"/api/v1/projects/{project['id']}").get_json()["status"] == "done"


def test_empty_instruction_rejected(client, project):
    chapter_id = client.get(f"/api/v1/projects/{project['id']}/chapters").get_json()["items"][0]["id"]
    response = client.post(f"/api/v1/chapters/{chapter_id}/rewrite", json={"instruction": "  "})
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "VALIDATION_INVALID"


def test_failed_generation_leaves_no_placeholder(client, worker, project, monkeypatch):
    """A model failure must fail the task and never write a placeholder file/version."""
    _run(client, worker, client.post(f"/api/v1/projects/{project['id']}/outline/generate",
                                     json={"chapters": 1}).get_json()["task_id"])

    from app.infrastructure.llm.gateway import LLMGateway
    original = LLMGateway._invoke

    def boom(self, session, request):
        raise RuntimeError("upstream exploded")

    monkeypatch.setattr(LLMGateway, "_invoke", boom)
    task_id = client.post(f"/api/v1/projects/{project['id']}/write",
                          json={"count": 1}).get_json()["task_id"]
    task = _run(client, worker, task_id)
    assert task["status"] == "failed"
    assert task["error_code"]
    chapter = client.get(f"/api/v1/projects/{project['id']}/chapters").get_json()["items"][0]
    assert chapter["status"] == "planned"
    assert client.get(f"/api/v1/chapters/{chapter['id']}/versions").get_json()["total"] == 0

    monkeypatch.setattr(LLMGateway, "_invoke", original)
    retried = client.post(f"/api/v1/tasks/{task_id}/retry")
    assert retried.status_code == 200
    assert retried.get_json()["status"] == "queued"
