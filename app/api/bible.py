"""Story bible endpoints: entities, relations, timeline, foreshadows, patches."""
from __future__ import annotations

from sqlalchemy import select

from ..application.bible_service import BibleService
from ..domain.bible.slice import BibleSlicer
from ..domain.errors import ErrorCode, NotFoundError, ValidationError
from ..models import (BibleEntity, BibleForeshadow, BiblePatch, BibleRelation,
                      BibleTimelineEvent, NovelProject)
from .common import api_route, body, db, listed, ok


def _project(session, project_id: int) -> NovelProject:
    project = session.get(NovelProject, project_id)
    if project is None or project.deleted_at is not None:
        raise NotFoundError("作品不存在", code=ErrorCode.PROJECT_NOT_FOUND)
    return project


def _entity_view(entity: BibleEntity) -> dict:
    return {
        "id": entity.id, "project_id": entity.project_id,
        "entity_type": entity.entity_type, "name": entity.name,
        "aliases": entity.aliases or [], "summary": entity.summary,
        "attributes": entity.attributes or {}, "tags": entity.tags or [],
        "status": entity.status, "importance": entity.importance,
        "first_chapter_seq": entity.first_chapter_seq,
        "last_seen_chapter_seq": entity.last_seen_chapter_seq,
        "locked_fields": entity.locked_fields or [], "revision": entity.revision,
        "updated_at": entity.updated_at.isoformat() if entity.updated_at else None,
    }


@api_route("/projects/<int:project_id>/bible", ["GET"])
def bible_summary(project_id):
    with db().session() as session:
        project = _project(session, project_id)
        return ok(BibleService(session).summary(project))


@api_route("/projects/<int:project_id>/bible/entities", ["GET"])
def list_entities(project_id):
    with db().session() as session:
        _project(session, project_id)
        service = BibleService(session)
        rows = service.list_entities(project_id, entity_type=_arg("entity_type"),
                                     q=_arg("q"))
        return listed([_entity_view(e) for e in rows])


@api_route("/projects/<int:project_id>/bible/entities", ["POST"])
def create_entity(project_id):
    payload = body()
    with db().session() as session:
        project = _project(session, project_id)
        entity = BibleService(session).create_entity(project, payload)
        return ok(_entity_view(entity), 201)


@api_route("/bible/entities/<int:entity_id>", ["GET"])
def get_entity(entity_id):
    with db().session() as session:
        entity = session.get(BibleEntity, entity_id)
        if entity is None or entity.deleted_at is not None:
            raise NotFoundError("实体不存在", code=ErrorCode.ENTITY_NOT_FOUND)
        data = _entity_view(entity)
        states = list(session.execute(
            select(session.get(BibleEntity, entity_id)) if False else
            __import__("sqlalchemy").select(__import__("app.models", fromlist=["BibleEntityState"]).BibleEntityState)
            .where(__import__("app.models", fromlist=["BibleEntityState"]).BibleEntityState.entity_id == entity_id)
            .order_by(__import__("app.models", fromlist=["BibleEntityState"]).BibleEntityState.chapter_seq)
        ).scalars())
        data["states"] = [{"chapter_seq": s.chapter_seq, "state": s.state or {},
                           "delta": s.delta or {}, "note": s.note} for s in states]
        relations = list(session.execute(
            select(BibleRelation).where(
                (BibleRelation.from_entity_id == entity_id) |
                (BibleRelation.to_entity_id == entity_id)).limit(50)).scalars())
        data["relations"] = [{"id": r.id, "from": r.from_entity_id, "to": r.to_entity_id,
                              "type": r.relation_type, "description": r.description,
                              "status": r.status} for r in relations]
        return ok(data)


@api_route("/bible/entities/<int:entity_id>", ["PATCH"])
def update_entity(entity_id):
    payload = body()
    with db().session() as session:
        entity = session.get(BibleEntity, entity_id)
        if entity is None or entity.deleted_at is not None:
            raise NotFoundError("实体不存在", code=ErrorCode.ENTITY_NOT_FOUND)
        updated = BibleService(session).update_entity(entity, payload)
        return ok(_entity_view(updated))


@api_route("/bible/entities/<int:entity_id>", ["DELETE"])
def retire_entity(entity_id):
    with db().session() as session:
        entity = session.get(BibleEntity, entity_id)
        if entity is None:
            raise NotFoundError("实体不存在", code=ErrorCode.ENTITY_NOT_FOUND)
        BibleService(session).retire_entity(entity)
    return ok(None, 204)


@api_route("/projects/<int:project_id>/bible/relations", ["GET"])
def list_relations(project_id):
    with db().session() as session:
        _project(session, project_id)
        rows = list(session.execute(
            select(BibleRelation).where(BibleRelation.project_id == project_id)).scalars())
        return listed([{"id": r.id, "from": r.from_entity_id, "to": r.to_entity_id,
                        "type": r.relation_type, "description": r.description,
                        "status": r.status, "since_chapter_seq": r.since_chapter_seq}
                       for r in rows])


@api_route("/projects/<int:project_id>/bible/timeline", ["GET"])
def list_timeline(project_id):
    with db().session() as session:
        _project(session, project_id)
        rows = list(session.execute(
            select(BibleTimelineEvent).where(BibleTimelineEvent.project_id == project_id)
            .order_by(BibleTimelineEvent.chapter_seq)).scalars())
        return listed([{"id": r.id, "chapter_seq": r.chapter_seq, "title": r.title,
                        "story_time": r.story_time, "description": r.description,
                        "participants": r.participants or [], "importance": r.importance}
                       for r in rows])


@api_route("/projects/<int:project_id>/bible/foreshadows", ["GET"])
def list_foreshadows(project_id):
    with db().session() as session:
        _project(session, project_id)
        rows = BibleService(session).list_foreshadows(project_id)
        return listed([_foreshadow_view(r) for r in rows])


@api_route("/projects/<int:project_id>/bible/foreshadows", ["POST"])
def create_foreshadow(project_id):
    payload = body()
    with db().session() as session:
        project = _project(session, project_id)
        row = BibleService(session).upsert_foreshadow(project, payload)
        return ok(_foreshadow_view(row), 201)


@api_route("/bible/foreshadows/<int:foreshadow_id>", ["PATCH"])
def update_foreshadow(foreshadow_id):
    payload = body()
    with db().session() as session:
        row = session.get(BibleForeshadow, foreshadow_id)
        if row is None:
            raise NotFoundError("伏笔不存在", code=ErrorCode.ENTITY_NOT_FOUND)
        for field in ("title", "description", "status", "planned_payoff_chapter_seq",
                      "actual_payoff_chapter_seq", "importance", "notes"):
            if payload.get(field) is not None:
                setattr(row, field, payload[field])
        if payload.get("status") == "paid_off" and not row.actual_payoff_chapter_seq:
            from ..models import Chapter
            chapters = list(session.execute(select(Chapter).where(
                Chapter.project_id == row.project_id).order_by(Chapter.seq.desc())).scalars())
            row.actual_payoff_chapter_seq = chapters[0].seq if chapters else None
        return ok(_foreshadow_view(row))


@api_route("/projects/<int:project_id>/bible/patches", ["GET"])
def list_patches(project_id):
    with db().session() as session:
        _project(session, project_id)
        rows = BibleService(session).list_patches(project_id, status=_arg("status"))
        return listed([{"id": p.id, "chapter_id": p.chapter_id, "version_id": p.version_id,
                        "status": p.status, "conflict_detail": p.conflict_detail,
                        "payload": p.payload,
                        "created_at": p.created_at.isoformat() if p.created_at else None}
                       for p in rows])


@api_route("/bible/patches/<int:patch_id>", ["GET"])
def get_patch(patch_id):
    with db().session() as session:
        patch = session.get(BiblePatch, patch_id)
        if patch is None:
            raise NotFoundError("补丁不存在", code=ErrorCode.ENTITY_NOT_FOUND)
        return ok({"id": patch.id, "chapter_id": patch.chapter_id,
                   "status": patch.status, "payload": patch.payload,
                   "conflict_detail": patch.conflict_detail,
                   "applied_at": patch.applied_at.isoformat() if patch.applied_at else None})


@api_route("/bible/patches/<int:patch_id>/apply", ["POST"])
def apply_patch(patch_id):
    with db().session() as session:
        patch = session.get(BiblePatch, patch_id)
        if patch is None:
            raise NotFoundError("补丁不存在", code=ErrorCode.ENTITY_NOT_FOUND)
        project = _project(session, patch.project_id)
        report = BibleService(session).apply_patch(patch, project)
        return ok({"patch_id": patch.id, "status": patch.status, "report": report})


@api_route("/bible/patches/<int:patch_id>/reject", ["POST"])
def reject_patch(patch_id):
    with db().session() as session:
        patch = session.get(BiblePatch, patch_id)
        if patch is None:
            raise NotFoundError("补丁不存在", code=ErrorCode.ENTITY_NOT_FOUND)
        BibleService(session).reject_patch(patch)
        return ok({"patch_id": patch.id, "status": patch.status})


@api_route("/projects/<int:project_id>/bible/search", ["POST"])
def search_bible(project_id):
    payload = body()
    with db().session() as session:
        _project(session, project_id)
        slicer = BibleSlicer(session)
        result = slicer.slice(project_id,
                              chapter_seq=int(payload.get("chapter_seq") or 9999),
                              focus_text=payload.get("query") or "",
                              budget_tokens=int(payload.get("budget_tokens") or 3000))
        return ok({"stats": result.stats, "rendered": slicer.render(result),
                   "chosen": [e.name for e in result.entities],
                   "dropped": result.dropped[:20]})


def _foreshadow_view(row: BibleForeshadow) -> dict:
    return {"id": row.id, "code": row.code, "title": row.title,
            "description": row.description, "status": row.status,
            "plant_chapter_seq": row.plant_chapter_seq,
            "planned_payoff_chapter_seq": row.planned_payoff_chapter_seq,
            "actual_payoff_chapter_seq": row.actual_payoff_chapter_seq,
            "importance": row.importance, "notes": row.notes}


def _arg(name: str, default=None):
    from flask import request
    value = request.args.get(name)
    return value if value not in (None, "") else default
