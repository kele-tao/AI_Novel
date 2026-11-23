"""Legacy import, export package, share links and event history."""
from __future__ import annotations

import io
import zipfile


def _write_legacy_works(root):
    novel = root / "novel" / "旧城笔记"
    novel.mkdir(parents=True)
    (novel / "第一章 雨.md").write_text("# 旧城笔记\n\n## 第一章 雨\n\n雨下了一夜。", encoding="utf-8")
    (novel / "第二章 灯.md").write_text("# 旧城笔记\n\n## 第二章 灯\n\n灯亮了一夜。", encoding="utf-8")
    worldview = novel / "_worldview"
    worldview.mkdir()
    (worldview / "worldview.md").write_text("# 世界观\n\n## 沈砚\n旧书店老板。\n\n## 钟楼\n被拨慢七分钟。",
                                            encoding="utf-8")


def _run_first_task(client, worker):
    with worker.db.session() as session:
        from app.application.task_service import TaskService
        service = TaskService(session)
        task = service.claim(worker.worker_id)
        worker._execute(session, service, task)


def test_scan_and_import_legacy_library(client, tmp_path):
    root = tmp_path / "library"
    _write_legacy_works(root)
    scan = client.post("/api/v1/imports/scan", json={"path": str(root)})
    assert scan.status_code == 200
    plan = scan.get_json()
    assert len(plan["projects"]) == 1
    assert plan["projects"][0]["chapters"] == 2
    assert plan["projects"][0]["worldview"] is True

    imported = client.post("/api/v1/imports", json={"path": str(root)})
    assert imported.status_code == 201
    report = imported.get_json()["report"]
    assert len(report["projects"]) == 1
    project_id = report["projects"][0]["id"]

    chapters = client.get(f"/api/v1/projects/{project_id}/chapters").get_json()["items"]
    assert len(chapters) == 2
    assert all(chapter["has_content"] for chapter in chapters)
    detail = client.get(f"/api/v1/chapters/{chapters[0]['id']}").get_json()
    assert "雨下了一夜" in detail["content_md"]

    bible = client.get(f"/api/v1/projects/{project_id}/bible").get_json()
    assert bible["entity_total"] >= 1, "旧版世界观应被导入为圣经条目"

    again = client.post("/api/v1/imports", json={"path": str(root)})
    assert again.status_code == 201
    assert again.get_json()["report"]["skipped"], "重复导入应跳过已导入作品"


def test_import_invalid_source(client, tmp_path):
    response = client.post("/api/v1/imports/scan", json={"path": str(tmp_path / "nope")})
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "IMPORT_SOURCE_INVALID"


def test_export_package_and_missing_task(client, worker):
    project = client.post("/api/v1/projects", json={
        "title": "导出测试", "topic": "测试", "chapters": 1}).get_json()
    chapter_id = client.get(f"/api/v1/projects/{project['id']}/chapters").get_json()["items"][0]["id"]
    client.post(f"/api/v1/chapters/{chapter_id}/versions",
                json={"content_md": "# 第一章\n\n雨下了一夜。"})
    task_id = client.post(f"/api/v1/projects/{project['id']}/exports").get_json()["task_id"]
    _run_first_task(client, worker)
    download = client.get(f"/api/v1/exports/{task_id}/download")
    assert download.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(download.data))
    names = archive.namelist()
    assert any(name.endswith(".md") for name in names)
    assert "目录.md" in names

    missing = client.get("/api/v1/exports/9999/download")
    assert missing.status_code == 404


def test_chapter_export_handles_chinese_title(client):
    """Non-ASCII filenames must be header-encoded (latin-1 header would crash)."""
    project = client.post("/api/v1/projects", json={
        "title": "中文标题测试", "topic": "测试", "chapters": 1}).get_json()
    chapter_id = client.get(f"/api/v1/projects/{project['id']}/chapters").get_json()["items"][0]["id"]
    client.patch(f"/api/v1/chapters/{chapter_id}", json={"title": "第一章 雨夜来客"})
    client.post(f"/api/v1/chapters/{chapter_id}/versions",
                json={"content_md": "# 第一章 雨夜来客\n\n雨下了一夜。"})
    for fmt in ("md", "txt", "docx"):
        response = client.get(f"/api/v1/chapters/{chapter_id}/export?format={fmt}")
        assert response.status_code == 200, fmt
        assert response.data, fmt
    md = client.get(f"/api/v1/chapters/{chapter_id}/export?format=md")
    assert "filename*=UTF-8" in md.headers["Content-Disposition"]


def test_share_link_roundtrip(client):
    project = client.post("/api/v1/projects", json={
        "title": "分享测试", "topic": "测试", "chapters": 1}).get_json()
    chapter_id = client.get(f"/api/v1/projects/{project['id']}/chapters").get_json()["items"][0]["id"]
    client.post(f"/api/v1/chapters/{chapter_id}/versions",
                json={"content_md": "# 第一章\n\n雨下了一夜。"})
    created = client.post(f"/api/v1/projects/{project['id']}/share-links", json={})
    assert created.status_code == 201
    token = created.get_json()["token"]
    public = client.get(f"/api/v1/public/share/{token}")
    assert public.status_code == 200
    payload = public.get_json()
    assert payload["project"]["title"] == "分享测试"
    assert payload["chapters"] and "雨下了一夜" in payload["chapters"][0]["content_html"]
    assert client.delete(f"/api/v1/share-links/{token}").status_code == 204
    assert client.get(f"/api/v1/public/share/{token}").status_code == 404


def test_event_history_after_task(client, worker):
    project = client.post("/api/v1/projects", json={
        "title": "事件测试", "topic": "测试", "chapters": 1}).get_json()
    client.post(f"/api/v1/projects/{project['id']}/outline/generate", json={"chapters": 1})
    _run_first_task(client, worker)
    history = client.get(f"/api/v1/events/history?project_id={project['id']}").get_json()
    assert history["total"] >= 1
    types = {event["type"] for event in history["items"]}
    assert "task_queued" in types and "task_done" in types


def test_rewrite_preview_does_not_persist(client):
    response = client.post("/api/v1/rewrite/preview", json={
        "text": "雨下了一夜。", "instruction": "更克制"})
    assert response.status_code == 200
    assert response.get_json()["text"]
    assert client.get("/api/v1/projects").get_json()["total"] == 0
