"""Story bible merge/slice rules and layered planning edits."""
from __future__ import annotations

import pytest


@pytest.fixture()
def project(client):
    return client.post("/api/v1/projects", json={
        "title": "圣经测试", "topic": "设定", "chapters": 4}).get_json()


def test_entity_crud_and_lock(client, project):
    created = client.post(f"/api/v1/projects/{project['id']}/bible/entities", json={
        "entity_type": "character", "name": "沈砚", "summary": "旧书店老板",
        "attributes": {"age": 37}, "importance": "major"})
    assert created.status_code == 201
    entity = created.get_json()
    assert entity["name"] == "沈砚"
    duplicate = client.post(f"/api/v1/projects/{project['id']}/bible/entities",
                            json={"entity_type": "character", "name": "沈砚"})
    assert duplicate.status_code == 409
    assert duplicate.get_json()["error"]["code"] == "BIBLE_ENTITY_CONFLICT"

    patched = client.patch(f"/api/v1/bible/entities/{entity['id']}",
                           json={"summary": "旧书店老板，三年前在场"}).get_json()
    assert "summary" in patched["locked_fields"]


def test_patch_merge_keeps_locked_fields(client, project):
    from app.application.bible_service import BibleService
    from app.models import BiblePatch, NovelProject
    from app.models.base import now_utc
    db = client.application.extensions["db"]
    with db.session() as session:
        proj = session.get(NovelProject, project["id"])
        BibleService(session).create_entity(proj, {"entity_type": "character", "name": "陆知微"})
        entity = [e for e in BibleService(session).list_entities(proj.id)
                  if e.name == "陆知微"][0]
        entity.locked_fields = ["summary"]
        entity.summary = "锁定的人设"
        chapter_id = 1
        patch = BiblePatch(project_id=proj.id, chapter_id=chapter_id, status="pending",
                           payload={"entities": [{"entity_type": "character", "name": "陆知微",
                                                  "summary": "被补丁改写的人设"}]})
        session.add(patch)
        session.flush()
        patch_id = patch.id
    response = client.post(f"/api/v1/bible/patches/{patch_id}/apply")
    assert response.status_code == 200
    entity = client.get(f"/api/v1/projects/{project['id']}/bible/entities").get_json()["items"][0]
    assert entity["summary"] == "锁定的人设", "锁定字段不得被补丁覆盖"


def test_plan_tree_edit_and_beats(client, project):
    from app.models import PlanNode
    db = client.application.extensions["db"]
    with db.session() as session:
        node = PlanNode(project_id=project["id"], node_type="chapter", seq=1,
                        title="第1章", summary="大纲", content={"outline": "旧大纲",
                                                               "beats": []})
        session.add(node)
        session.flush()
        node_id = node.id

    patched = client.patch(f"/api/v1/plan-nodes/{node_id}",
                           json={"outline": "新大纲", "expected_revision": 1})
    assert patched.status_code == 200
    assert patched.get_json()["revision"] == 2
    conflict = client.patch(f"/api/v1/plan-nodes/{node_id}",
                            json={"outline": "陈旧写入", "expected_revision": 1})
    assert conflict.status_code == 409

    added = client.post(f"/api/v1/plan-nodes/{node_id}/beats",
                        json={"summary": "雨夜对峙", "kind": "conflict"})
    assert added.status_code == 201
    assert len(added.get_json()["beats"]) == 1
    reordered = client.post(f"/api/v1/plan-nodes/{node_id}/beats/reorder", json={"order": [0]})
    assert reordered.status_code == 200


def test_bible_slice_prefers_relevant_entities(client, project):
    from app.application.bible_service import BibleService
    from app.models import NovelProject
    db = client.application.extensions["db"]
    with db.session() as session:
        proj = session.get(NovelProject, project["id"])
        service = BibleService(session)
        service.create_entity(proj, {"entity_type": "character", "name": "沈砚",
                                     "summary": "旧书店老板"})
        service.create_entity(proj, {"entity_type": "character", "name": "陆知微",
                                     "summary": "档案员"})
        for i in range(30):
            service.create_entity(proj, {"entity_type": "concept",
                                         "name": "路人" + str(i), "importance": "minor"})
    payload = client.post(f"/api/v1/projects/{project['id']}/bible/search",
                          json={"query": "沈砚在仓库等陆知微", "chapter_seq": 5,
                                "budget_tokens": 900}).get_json()
    assert "沈砚" in payload["chosen"]
    assert payload["stats"]["entities_total"] > payload["stats"]["entities_chosen"]
    assert payload["dropped"], "超出预算时必须显式记录淘汰项"
