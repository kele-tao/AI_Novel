"""
Bible merge: apply an extracted patch to the structured store.

Rules (ai-docs 设计_故事圣经):
  * identity resolution: exact name or alias match, case/space-insensitive;
  * locked fields are never overwritten by a patch — a conflict is recorded instead;
  * every applied change bumps project.bible_revision;
  * an unfixable conflict leaves the patch in status 'conflict' for human decision.
"""
from __future__ import annotations

import logging
from difflib import SequenceMatcher

from sqlalchemy import select

from ...models import (BibleEntity, BibleEntityState, BibleForeshadow,
                       BibleRelation, BibleTimelineEvent, NovelProject)
from ...models.base import now_utc
from .schemas import BibleExtraction

log = logging.getLogger(__name__)


def normalize(name: str) -> str:
    return "".join((name or "").split()).lower()


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize(a), normalize(b)).ratio()


class BibleMerger:
    def __init__(self, session):
        self.session = session

    # ------------------------------------------------------------- lookup
    def _entities(self, project_id: int) -> list[BibleEntity]:
        stmt = select(BibleEntity).where(BibleEntity.project_id == project_id,
                                         BibleEntity.deleted_at.is_(None))
        return list(self.session.execute(stmt).scalars())

    def resolve_entity(self, entities: list[BibleEntity], name: str) -> tuple[BibleEntity | None, str]:
        target = normalize(name)
        if not target:
            return None, "empty"
        for entity in entities:
            if normalize(entity.name) == target:
                return entity, "exact"
        for entity in entities:
            if any(normalize(alias) == target for alias in (entity.aliases or [])):
                return entity, "alias"
        best, score = None, 0.0
        for entity in entities:
            candidate = max([similarity(entity.name, name)] +
                            [similarity(alias, name) for alias in (entity.aliases or [])] or [0.0])
            if candidate > score:
                best, score = entity, candidate
        if best is not None and score >= 0.86:
            return best, "fuzzy"
        return None, "none"

    # ------------------------------------------------------------- apply
    def apply(self, project: NovelProject, patch) -> dict:
        """patch: models.BiblePatch. Returns a report dict; mutates the store."""
        payload = BibleExtraction.model_validate(patch.payload or {})
        report = {"created": [], "updated": [], "locked": [], "conflicts": [],
                  "states": 0, "relations": 0, "timeline": 0, "foreshadows": 0}
        entities = self._entities(project.id)
        by_name: dict[str, BibleEntity] = {normalize(e.name): e for e in entities}

        for item in payload.entities:
            entity, how = self.resolve_entity(entities, item.name)
            if entity is None:
                entity = BibleEntity(
                    project_id=project.id,
                    entity_type=item.entity_type,
                    name=item.name,
                    aliases=item.aliases,
                    summary=item.summary,
                    attributes=dict(item.attributes),
                    tags=item.tags,
                    importance=item.importance,
                    first_chapter_seq=patch.chapter_id and None,
                    last_seen_chapter_seq=None,
                    locked_fields=[],
                )
                self.session.add(entity)
                self.session.flush()
                entities.append(entity)
                by_name[normalize(entity.name)] = entity
                report["created"].append(entity.name)
                continue

            if how == "fuzzy":
                report["conflicts"].append({
                    "type": "entity_identity",
                    "incoming": item.name,
                    "existing": entity.name,
                    "similarity": round(similarity(entity.name, item.name), 3),
                })
            locked = set(entity.locked_fields or [])
            changed = False
            if "summary" not in locked and item.summary and item.summary != entity.summary:
                entity.summary = item.summary
                changed = True
            if "attributes" not in locked:
                merged = dict(entity.attributes or {})
                incoming = {k: v for k, v in (item.attributes or {}).items() if k not in locked}
                if any(merged.get(k) != v for k, v in incoming.items()):
                    merged.update(incoming)
                    entity.attributes = merged
                    changed = True
            if "aliases" not in locked:
                merged_aliases = list(dict.fromkeys((entity.aliases or []) + list(item.aliases)))
                if merged_aliases != (entity.aliases or []):
                    entity.aliases = merged_aliases
                    changed = True
            if changed:
                entity.revision = int(entity.revision or 1) + 1
                entity.updated_at = now_utc()
                report["updated"].append(entity.name)

        for state in payload.states:
            entity, _how = self.resolve_entity(entities, state.entity_name)
            if entity is None:
                report["conflicts"].append({"type": "state_missing_entity", "incoming": state.entity_name})
                continue
            self.session.add(BibleEntityState(
                entity_id=entity.id,
                chapter_id=patch.chapter_id,
                chapter_seq=int(getattr(patch, "chapter_seq", 0) or 0),
                version_id=patch.version_id,
                state=state.state,
                delta=state.delta,
                note=state.note,
                source_patch_id=patch.id,
            ))
            report["states"] += 1

        for relation in payload.relations:
            source, _ = self.resolve_entity(entities, relation.from_entity)
            target, _ = self.resolve_entity(entities, relation.to_entity)
            if source is None or target is None:
                report["conflicts"].append({"type": "relation_missing_entity",
                                            "incoming": [relation.from_entity, relation.to_entity]})
                continue
            exists = self.session.execute(select(BibleRelation).where(
                BibleRelation.project_id == project.id,
                BibleRelation.from_entity_id == source.id,
                BibleRelation.to_entity_id == target.id,
                BibleRelation.relation_type == relation.relation_type,
            )).scalar_one_or_none()
            if exists is None:
                self.session.add(BibleRelation(
                    project_id=project.id, from_entity_id=source.id, to_entity_id=target.id,
                    relation_type=relation.relation_type, description=relation.description,
                    status=relation.status, source_patch_id=patch.id,
                ))
                report["relations"] += 1

        for event in payload.timeline:
            location, _ = self.resolve_entity(entities, event.location) if event.location else (None, "none")
            participant_ids = []
            for name in event.participants:
                found, _ = self.resolve_entity(entities, name)
                if found is not None:
                    participant_ids.append(found.id)
            self.session.add(BibleTimelineEvent(
                project_id=project.id, chapter_id=patch.chapter_id,
                chapter_seq=int(getattr(patch, "chapter_seq", 0) or 0),
                story_time=event.story_time, title=event.title, description=event.description,
                location_entity_id=location.id if location else None,
                participants=participant_ids, importance=event.importance,
                source_patch_id=patch.id,
            ))
            report["timeline"] += 1

        for item in payload.foreshadows:
            existing = self.session.execute(select(BibleForeshadow).where(
                BibleForeshadow.project_id == project.id, BibleForeshadow.code == item.code,
            )).scalar_one_or_none()
            if existing is None:
                self.session.add(BibleForeshadow(
                    project_id=project.id, code=item.code, title=item.title,
                    description=item.description, status=item.status,
                    plant_chapter_seq=item.plant_chapter_seq,
                    planned_payoff_chapter_seq=item.planned_payoff_chapter_seq,
                    importance=item.importance, source_patch_id=patch.id,
                ))
            else:
                existing.status = item.status or existing.status
                if item.planned_payoff_chapter_seq:
                    existing.planned_payoff_chapter_seq = item.planned_payoff_chapter_seq
                existing.updated_at = now_utc()
            report["foreshadows"] += 1

        if report["conflicts"]:
            patch.conflict_detail = {"conflicts": report["conflicts"][:20]}
            patch.status = "conflict"
        else:
            patch.status = "applied"
            patch.applied_at = now_utc()
        project.bible_revision = int(project.bible_revision or 0) + 1
        project.bible_state = "ready"
        project.updated_at = now_utc()
        log.info("bible patch %s applied: %s", patch.id, {k: v for k, v in report.items() if k != "conflicts"})
        return report
