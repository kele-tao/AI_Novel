"""Layered planning endpoints (M3)."""
from __future__ import annotations

from sqlalchemy import select

from ..application.generation_service import GenerationService
from ..application.planning_service import PlanningService
from ..domain.errors import ErrorCode, NotFoundError, ValidationError
from ..models import Chapter, NovelProject, PlanNode, Volume
from .common import api_route, body, db, gateway, idempotency_key, ok


def _project(session, project_id: int) -> NovelProject:
    project = session.get(NovelProject, project_id)
    if project is None or project.deleted_at is not None:
        raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
    return project


@api_route("/projects/<int:project_id>/plans", ["GET"])
def plan_tree(project_id):
    with db().session() as session:
        project = _project(session, project_id)
        return ok(PlanningService(session, gateway()).tree(project))


@api_route("/projects/<int:project_id>/plans/book", ["PUT"])
def edit_book_plan(project_id):
    payload = body()
    with db().session() as session:
        project = _project(session, project_id)
        service = PlanningService(session, gateway())
        node = service.edit_book(project, payload, payload.get("expected_revision"))
        return ok({"id": node.id, "revision": node.revision, "content": node.content})


@api_route("/projects/<int:project_id>/plans/generate", ["POST"])
def generate_plan(project_id):
    payload = body()
    scope = payload.get("scope") or "book"
    with db().session() as session:
        project = _project(session, project_id)
        if scope == "book":
            task_id = GenerationService(session, gateway()).start_outline(
                project, chapters=payload.get("chapters"), idempotency_key=idempotency_key())
            return ok({"task_id": task_id, "status": "queued"}, 202)
        if scope == "volume":
            volume = session.get(Volume, int(payload.get("volume_id") or 0))
            if volume is None:
                raise NotFoundError("卷不存在", code=ErrorCode.NODE_NOT_FOUND)
            from ..workers.runner import WorkerRunner
            service = PlanningService(session, gateway())
            result = service.generate_volume_plan(project, volume)
            return ok(result)
    raise ValidationError("不支持的 scope：" + str(scope))


@api_route("/projects/<int:project_id>/plans/impact", ["GET"])
def plan_impact(project_id):
    with db().session() as session:
        project = _project(session, project_id)
        return ok(PlanningService(session, gateway()).impact(project))


@api_route("/projects/<int:project_id>/plans/impact/apply", ["POST"])
def apply_impact(project_id):
    payload = body()
    action = payload.get("action") or "mark"
    with db().session() as session:
        project = _project(session, project_id)
        chapters = list(session.execute(
            select(Chapter).where(Chapter.project_id == project.id,
                                  Chapter.deleted_at.is_(None)).order_by(Chapter.seq)).scalars())
        updated = 0
        for chapter in chapters:
            if chapter.stale_reason:
                if action == "reset":
                    chapter.status = "planned"
                    chapter.stale_reason = None
                updated += 1
        return ok({"action": action, "affected": updated})


@api_route("/plan-nodes/<int:node_id>", ["GET"])
def get_plan_node(node_id):
    with db().session() as session:
        node = session.get(PlanNode, node_id)
        if node is None:
            raise NotFoundError("规划节点不存在", code=ErrorCode.NODE_NOT_FOUND)
        return ok({"id": node.id, "node_type": node.node_type, "seq": node.seq,
                   "title": node.title, "summary": node.summary,
                   "content": node.content or {}, "revision": node.revision,
                   "volume_id": node.volume_id, "status": node.status})


@api_route("/plan-nodes/<int:node_id>", ["PATCH"])
def update_plan_node(node_id):
    payload = body()
    with db().session() as session:
        node = session.get(PlanNode, node_id)
        if node is None:
            raise NotFoundError("规划节点不存在", code=ErrorCode.NODE_NOT_FOUND)
        updated = PlanningService(session, gateway()).apply_edit(
            node, payload, payload.get("expected_revision"))
        return ok({"id": updated.id, "revision": updated.revision,
                   "content": updated.content})


@api_route("/plan-nodes/<int:node_id>/beats", ["POST"])
def add_beat(node_id):
    payload = body()
    with db().session() as session:
        node = session.get(PlanNode, node_id)
        if node is None:
            raise NotFoundError("规划节点不存在", code=ErrorCode.NODE_NOT_FOUND)
        content = dict(node.content or {})
        beats = list(content.get("beats") or [])
        beats.append({"seq": len(beats) + 1, "kind": payload.get("kind") or "scene",
                      "summary": payload.get("summary") or "",
                      "goal": payload.get("goal") or "",
                      "entities": payload.get("entities") or [],
                      "must_include": payload.get("must_include") or []})
        content["beats"] = beats
        node.content = content
        node.revision = int(node.revision or 1) + 1
        return ok({"id": node.id, "revision": node.revision, "beats": beats}, 201)


@api_route("/plan-nodes/<int:node_id>/beats/reorder", ["POST"])
def reorder_beats(node_id):
    payload = body()
    order = payload.get("order") or []
    with db().session() as session:
        node = session.get(PlanNode, node_id)
        if node is None:
            raise NotFoundError("规划节点不存在", code=ErrorCode.NODE_NOT_FOUND)
        content = dict(node.content or {})
        beats = list(content.get("beats") or [])
        if not order:
            raise ValidationError("必须提供 order 数组")
        reordered = [beats[int(i)] for i in order if 0 <= int(i) < len(beats)]
        for index, beat in enumerate(reordered, start=1):
            beat["seq"] = index
        content["beats"] = reordered
        node.content = content
        node.revision = int(node.revision or 1) + 1
        return ok({"id": node.id, "revision": node.revision, "beats": reordered})


@api_route("/plan-nodes/<int:node_id>/beats/<int:beat_index>", ["DELETE"])
def delete_beat(node_id, beat_index):
    with db().session() as session:
        node = session.get(PlanNode, node_id)
        if node is None:
            raise NotFoundError("规划节点不存在", code=ErrorCode.NODE_NOT_FOUND)
        content = dict(node.content or {})
        beats = list(content.get("beats") or [])
        if not (0 <= beat_index < len(beats)):
            raise NotFoundError("节拍不存在", code=ErrorCode.NODE_NOT_FOUND)
        beats.pop(beat_index)
        for index, beat in enumerate(beats, start=1):
            beat["seq"] = index
        content["beats"] = beats
        node.content = content
        node.revision = int(node.revision or 1) + 1
        return ok({"id": node.id, "revision": node.revision, "beats": beats})
