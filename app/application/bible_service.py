"""Story bible application service: slice / entity CRUD / patch application."""
from __future__ import annotations

import logging

from sqlalchemy import select

from ..domain.bible.merge import BibleMerger
from ..domain.bible.schemas import BibleSlice, EntityInput
from ..domain.bible.slice import BibleSlicer
from ..domain.errors import ConflictError, ErrorCode, NotFoundError
from ..models import (BibleEntity, BibleForeshadow, BiblePatch, BibleRelation,
                      BibleTimelineEvent, NovelProject)
from ..models.base import now_utc

log = logging.getLogger(__name__)


class BibleService:
    def __init__(self, session):
        self.session = session

    # ------------------------------------------------------------- summary
    def summary(self, project: NovelProject) -> dict:
        entities = list(self.session.execute(
            select(BibleEntity).where(BibleEntity.project_id == project.id,
                                      BibleEntity.deleted_at.is_(None))
        ).scalars())
        by_type: dict = {}
        for entity in entities:
            by_type[entity.entity_type] = by_type.get(entity.entity_type, 0) + 1
        foreshadows = list(self.session.execute(
            select(BibleForeshadow).where(BibleForeshadow.project_id == project.id)
        ).scalars())
        pending = self.session.execute(
            select(BiblePatch).where(BiblePatch.project_id == project.id,
                                     BiblePatch.status.in_(("pending", "conflict")))
        ).scalars().all()
        return {
            "project_id": project.id,
            "revision": project.bible_revision,
            "state": project.bible_state,
            "entity_counts": by_type,
            "entity_total": len(entities),
            "relation_total": len(self.session.execute(
                select(BibleRelation).where(BibleRelation.project_id == project.id,
                                            BibleRelation.status == "active")).scalars().all()),
            "timeline_total": len(self.session.execute(
                select(BibleTimelineEvent).where(BibleTimelineEvent.project_id == project.id)).scalars().all()),
            "foreshadow_total": len(foreshadows),
            "foreshadow_open": sum(1 for f in foreshadows if f.status in ("planted", "reinforced")),
            "foreshadow_paid": sum(1 for f in foreshadows if f.status == "paid_off"),
            "pending_patches": len(pending),
        }

    # -------------------------------------------------------------- slice
    def slice(self, project_id: int, *, chapter_seq: int, focus_text: str = "",
              budget_tokens: int = 3000) -> BibleSlice:
        return BibleSlicer(self.session).slice(project_id, chapter_seq=chapter_seq,
                                               focus_text=focus_text, budget_tokens=budget_tokens)

    # ------------------------------------------------------------ entity
    def list_entities(self, project_id: int, *, entity_type: str | None = None,
                      q: str | None = None, limit: int = 200) -> list[BibleEntity]:
        stmt = select(BibleEntity).where(BibleEntity.project_id == project_id,
                                         BibleEntity.deleted_at.is_(None))
        if entity_type:
            stmt = stmt.where(BibleEntity.entity_type == entity_type)
        if q:
            like = "%" + q + "%"
            stmt = stmt.where(BibleEntity.name.like(like))
        return list(self.session.execute(stmt.order_by(BibleEntity.id).limit(limit)).scalars())

    def create_entity(self, project: NovelProject, payload: dict) -> BibleEntity:
        data = EntityInput.model_validate(payload)
        existing = self.session.execute(
            select(BibleEntity).where(BibleEntity.project_id == project.id,
                                      BibleEntity.name == data.name,
                                      BibleEntity.deleted_at.is_(None))
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError("同名实体已存在：" + data.name,
                                code=ErrorCode.BIBLE_ENTITY_CONFLICT,
                                details={"entity_id": existing.id})
        entity = BibleEntity(project_id=project.id, entity_type=data.entity_type,
                             name=data.name, aliases=data.aliases, summary=data.summary,
                             attributes=data.attributes, tags=data.tags,
                             importance=data.importance, status="active", locked_fields=[])
        self.session.add(entity)
        self.session.flush()
        self._bump(project)
        return entity

    def update_entity(self, entity: BibleEntity, payload: dict) -> BibleEntity:
        locked = set(entity.locked_fields or [])
        for field in ("name", "entity_type"):
            if payload.get(field):
                setattr(entity, field, payload[field])
                locked.add(field)
        if "summary" in payload and payload["summary"] is not None:
            entity.summary = payload["summary"]
            locked.add("summary")
        if isinstance(payload.get("attributes"), dict):
            merged = dict(entity.attributes or {})
            merged.update(payload["attributes"])
            entity.attributes = merged
            locked.add("attributes")
        if isinstance(payload.get("aliases"), list):
            entity.aliases = payload["aliases"]
            locked.add("aliases")
        if payload.get("importance"):
            entity.importance = payload["importance"]
        entity.locked_fields = sorted(locked)
        entity.revision = int(entity.revision or 1) + 1
        entity.updated_at = now_utc()
        return entity

    def retire_entity(self, entity: BibleEntity) -> None:
        entity.deleted_at = now_utc()
        entity.status = "retired"

    # ------------------------------------------------------------ patches
    def list_patches(self, project_id: int, status: str | None = None) -> list[BiblePatch]:
        stmt = select(BiblePatch).where(BiblePatch.project_id == project_id)
        if status:
            stmt = stmt.where(BiblePatch.status == status)
        return list(self.session.execute(stmt.order_by(BiblePatch.id.desc()).limit(100)).scalars())

    def apply_patch(self, patch: BiblePatch, project: NovelProject) -> dict:
        if patch.status == "applied":
            raise ConflictError("补丁已应用", code=ErrorCode.BIBLE_PATCH_CONFLICT)
        merger = BibleMerger(self.session)
        report = merger.apply(project, patch)
        self._bump(project)
        return report

    def reject_patch(self, patch: BiblePatch) -> None:
        patch.status = "rejected"
        patch.updated_at = now_utc()

    # -------------------------------------------------------- foreshadows
    def list_foreshadows(self, project_id: int) -> list[BibleForeshadow]:
        return list(self.session.execute(
            select(BibleForeshadow).where(BibleForeshadow.project_id == project_id)
            .order_by(BibleForeshadow.id)
        ).scalars())

    def upsert_foreshadow(self, project: NovelProject, payload: dict) -> BibleForeshadow:
        code = (payload.get("code") or "").strip()
        if not code:
            total = len(self.list_foreshadows(project.id))
            code = "FS-" + str(total + 1).zfill(2)
        row = self.session.execute(select(BibleForeshadow).where(
            BibleForeshadow.project_id == project.id, BibleForeshadow.code == code
        )).scalar_one_or_none()
        if row is None:
            row = BibleForeshadow(project_id=project.id, code=code,
                                  title=payload.get("title") or code)
            self.session.add(row)
        for field in ("title", "description", "status", "plant_chapter_seq",
                      "planned_payoff_chapter_seq", "actual_payoff_chapter_seq",
                      "importance", "notes"):
            if payload.get(field) is not None:
                setattr(row, field, payload[field])
        row.updated_at = now_utc()
        self._bump(project)
        return row

    # ------------------------------------------------------------ helpers
    def _bump(self, project: NovelProject) -> None:
        project.bible_revision = int(project.bible_revision or 0) + 1
        project.bible_state = "ready"
        project.updated_at = now_utc()
