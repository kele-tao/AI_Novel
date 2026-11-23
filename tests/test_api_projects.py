"""Project, chapter, plan, version and review endpoint contracts."""
from __future__ import annotations

import pytest


def _create(client, **overrides):
    payload = {"title": "雨夜旧账", "topic": "旧友重逢", "target_chapters": 3,
               "target_words": 900, "chapters": 3}
    payload.update(overrides)
    return client.post("/api/v1/projects", json=payload)


def test_create_and_list_project(client):
    response = _create(client)
    assert response.status_code == 201
    project = response.get_json()
    assert project["id"]
    assert project["slug"]
    listing = client.get("/api/v1/projects").get_json()
    assert listing["total"] == 1
    assert listing["items"][0]["chapter_count"] == 3


def test_create_project_requires_title_or_topic(client):
    response = client.post("/api/v1/projects", json={})
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "VALIDATION_INVALID"


def test_project_patch_conflict_and_delete(client):
    project = _create(client).get_json()
    ok_response = client.patch(f"/api/v1/projects/{project['id']}",
                               json={"synopsis": "新简介", "expected_revision": project["revision"]})
    assert ok_response.status_code == 200
    conflict = client.patch(f"/api/v1/projects/{project['id']}",
                            json={"synopsis": "越权", "expected_revision": project["revision"]})
    assert conflict.status_code == 409
    assert conflict.get_json()["error"]["code"] == "VALIDATION_REVISION_CONFLICT"
    assert client.delete(f"/api/v1/projects/{project['id']}").status_code == 204
    assert client.get(f"/api/v1/projects/{project['id']}").status_code == 404


def test_missing_project_returns_404(client):
    response = client.get("/api/v1/projects/9999/tree")
    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_chapter_and_version_lifecycle(client):
    project = _create(client).get_json()
    chapters = client.get(f"/api/v1/projects/{project['id']}/chapters").get_json()["items"]
    chapter_id = chapters[0]["id"]

    saved = client.post(f"/api/v1/chapters/{chapter_id}/versions",
                        json={"content_md": "# 第一章\n\n雨下了一整夜。"})
    assert saved.status_code == 201
    first = saved.get_json()
    assert first["version_no"] == 1

    second = client.post(f"/api/v1/chapters/{chapter_id}/versions",
                         json={"content_md": "# 第一章\n\n雨下了一整夜。他没有回头。",
                               "expected_version_id": first["id"]})
    assert second.status_code == 201
    assert second.get_json()["version_no"] == 2

    stale = client.post(f"/api/v1/chapters/{chapter_id}/versions",
                        json={"content_md": "过期写入", "expected_version_id": first["id"]})
    assert stale.status_code == 409
    assert stale.get_json()["error"]["code"] == "VERSION_CONFLICT"

    versions = client.get(f"/api/v1/chapters/{chapter_id}/versions").get_json()["items"]
    assert [v["version_no"] for v in versions] == [2, 1]

    diff = client.get(f"/api/v1/chapters/{chapter_id}/versions/{second.get_json()['id']}/diff"
                      "?base_version_id=" + str(first["id"]))
    assert diff.status_code == 200
    assert diff.get_json()["stats"]["added"] >= 1

    restored = client.post(f"/api/v1/chapters/{chapter_id}/versions/{first['id']}/restore")
    assert restored.status_code == 201
    assert restored.get_json()["source"] == "restored"
    assert restored.get_json()["version_no"] == 3


def test_empty_version_rejected(client):
    project = _create(client).get_json()
    chapter_id = client.get(f"/api/v1/projects/{project['id']}/chapters").get_json()["items"][0]["id"]
    response = client.post(f"/api/v1/chapters/{chapter_id}/versions", json={"content_md": "   "})
    assert response.status_code == 400


def test_review_issue_update(client):
    project = _create(client).get_json()
    chapter_id = client.get(f"/api/v1/projects/{project['id']}/chapters").get_json()["items"][0]["id"]
    client.post(f"/api/v1/chapters/{chapter_id}/versions",
                json={"content_md": "# 第一章\n\n雨下了一整夜。"})
    from app.models import ReviewIssue, ReviewRun
    from app.models.base import now_utc
    db = client.application.extensions["db"]
    with db.session() as session:
        run = ReviewRun(chapter_id=chapter_id, kind="consistency", status="done",
                        scores={"overall": 80}, summary="ok")
        session.add(run)
        session.flush()
        issue = ReviewIssue(review_id=run.id, category="consistency", severity="major",
                            description="人设冲突", status="open")
        session.add(issue)
        session.flush()
        run_id, issue_id = run.id, issue.id
    detail = client.get(f"/api/v1/reviews/{run_id}").get_json()
    assert detail["issue_count"] == 1
    patched = client.patch(f"/api/v1/reviews/{run_id}/issues/{issue_id}",
                           json={"status": "ignored"})
    assert patched.status_code == 200
    assert patched.get_json()["status"] == "ignored"
