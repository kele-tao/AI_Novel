"""
Relevance-based bible slicing (REQ-ENG-03).

Instead of truncating the worldview head/tail, we score every entity by:
  * explicit mentions in the chapter plan (outline, beats, entities)
  * recency (last seen chapter)
  * importance weight
  * alias/keyword hits in retrieved recent text
Then we take the highest-scoring entries until the token budget is exhausted,
keeping a deterministic, explainable ordering (and recording what was dropped).
"""
from __future__ import annotations

import re
from dataclasses import asdict

from sqlalchemy import select

from ...models import (BibleEntity, BibleForeshadow, BibleRelation,
                       BibleTimelineEvent)
from ...utils import estimate_tokens
from .schemas import BibleSlice, EntityRef

_IMPORTANCE_WEIGHT = {"major": 3.0, "minor": 1.0}


def _tokens_of(text: str) -> set[str]:
    if not text:
        return set()
    cjk = re.findall(r"[\u4e00-\u9fff]{2,4}", text)
    latin = re.findall(r"[A-Za-z][A-Za-z0-9_]{1,}", text)
    return {w.lower() for w in cjk + latin}


class BibleSlicer:
    def __init__(self, session):
        self.session = session

    def slice(self, project_id: int, *, chapter_seq: int, focus_text: str = "",
              budget_tokens: int = 3000, max_entities: int = 24,
              include_foreshadows: bool = True) -> BibleSlice:
        entities = list(self.session.execute(
            select(BibleEntity).where(BibleEntity.project_id == project_id,
                                      BibleEntity.deleted_at.is_(None))
        ).scalars())
        if not entities:
            return BibleSlice(stats={"entities_total": 0, "budget_tokens": budget_tokens})

        focus_tokens = _tokens_of(focus_text)
        scored: list[tuple[float, BibleEntity]] = []
        for entity in entities:
            score = _IMPORTANCE_WEIGHT.get(entity.importance, 1.0)
            haystack = " ".join([entity.name, entity.summary or ""] + list(entity.aliases or []))
            hay_tokens = _tokens_of(haystack)
            if entity.name and entity.name in focus_text:
                score += 8.0
            score += 2.0 * len(focus_tokens & hay_tokens)
            if entity.last_seen_chapter_seq is not None:
                distance = max(chapter_seq - entity.last_seen_chapter_seq, 0)
                score += max(0.0, 4.0 - distance * 0.4)
            if entity.first_chapter_seq is not None and entity.first_chapter_seq >= chapter_seq - 1:
                score += 3.0  # newly introduced, must stay consistent
            scored.append((score, entity))
        scored.sort(key=lambda pair: (-pair[0], -_IMPORTANCE_WEIGHT.get(pair[1].importance, 1.0),
                                      pair[1].name))

        chosen: list[EntityRef] = []
        dropped: list[dict] = []
        used_tokens = 0
        for score, entity in scored:
            if len(chosen) >= max_entities:
                dropped.append({"name": entity.name, "reason": "max_entities", "score": round(score, 2)})
                continue
            ref = EntityRef(
                id=entity.id, name=entity.name, entity_type=entity.entity_type,
                summary=entity.summary or "", aliases=list(entity.aliases or []),
                importance=entity.importance, attributes=dict(entity.attributes or {}),
                last_seen_chapter_seq=entity.last_seen_chapter_seq,
            )
            cost = estimate_tokens(_render_entity(ref)) + 8
            if used_tokens + cost > budget_tokens:
                dropped.append({"name": entity.name, "reason": "budget", "score": round(score, 2)})
                continue
            used_tokens += cost
            chosen.append(ref)

        ids = [ref.id for ref in chosen if ref.id]
        relations = []
        if ids:
            rows = self.session.execute(
                select(BibleRelation).where(BibleRelation.project_id == project_id,
                                            BibleRelation.status == "active")
            ).scalars()
            for row in rows:
                if row.from_entity_id in ids or row.to_entity_id in ids:
                    relations.append({
                        "from": row.from_entity_id, "to": row.to_entity_id,
                        "type": row.relation_type, "description": row.description or "",
                    })
        timeline = []
        rows = self.session.execute(
            select(BibleTimelineEvent).where(BibleTimelineEvent.project_id == project_id,
                                             BibleTimelineEvent.chapter_seq <= chapter_seq)
            .order_by(BibleTimelineEvent.chapter_seq.desc()).limit(6)
        ).scalars()
        for row in rows:
            timeline.append({"chapter_seq": row.chapter_seq, "title": row.title,
                             "story_time": row.story_time or "", "description": row.description or ""})
        timeline.reverse()

        foreshadows = []
        if include_foreshadows:
            rows = self.session.execute(
                select(BibleForeshadow).where(BibleForeshadow.project_id == project_id)
                .order_by(BibleForeshadow.planned_payoff_chapter_seq.asc().nullslast())
            ).scalars()
            for row in rows:
                if row.status in ("paid_off", "abandoned"):
                    continue
                foreshadows.append({
                    "code": row.code, "title": row.title, "status": row.status,
                    "plant_chapter_seq": row.plant_chapter_seq,
                    "planned_payoff_chapter_seq": row.planned_payoff_chapter_seq,
                    "description": row.description or "",
                })

        rules = [{"name": e.name, "summary": e.summary} for e in entities if e.entity_type == "rule"]
        return BibleSlice(
            entities=chosen, relations=relations, timeline=timeline,
            foreshadows=foreshadows, world_rules=rules, dropped=dropped,
            token_estimate=used_tokens,
            stats={
                "entities_total": len(entities),
                "entities_chosen": len(chosen),
                "dropped": len(dropped),
                "budget_tokens": budget_tokens,
                "chapter_seq": chapter_seq,
            },
        )

    def render(self, bible_slice: BibleSlice) -> str:
        blocks: list[str] = []
        if bible_slice.entities:
            blocks.append("【人物与设定】")
            for ref in bible_slice.entities:
                blocks.append(_render_entity(ref))
        if bible_slice.world_rules:
            blocks.append("【世界规则】")
            for rule in bible_slice.world_rules:
                blocks.append("- " + rule["name"] + "：" + (rule.get("summary") or ""))
        if bible_slice.relations:
            blocks.append("【人物关系】")
            for rel in bible_slice.relations:
                blocks.append("- " + str(rel["from"]) + " → " + str(rel["to"]) + "（" +
                              rel["type"] + "）：" + rel.get("description", ""))
        if bible_slice.timeline:
            blocks.append("【时间线】")
            for event in bible_slice.timeline:
                blocks.append("- 第" + str(event["chapter_seq"]) + "章｜" + event["title"] +
                              ("｜" + event["story_time"] if event["story_time"] else "") +
                              ("：" + event["description"] if event["description"] else ""))
        if bible_slice.foreshadows:
            blocks.append("【伏笔账本】")
            for item in bible_slice.foreshadows:
                blocks.append("- " + item["code"] + "｜" + item["title"] + "｜状态 " + item["status"] +
                              "｜计划回收于第" + str(item.get("planned_payoff_chapter_seq") or "?") + "章" +
                              ("｜" + item["description"] if item["description"] else ""))
        return "\n".join(blocks)


def _render_entity(ref: EntityRef) -> str:
    head = "- " + ref.name
    if ref.aliases:
        head += "（" + "/".join(ref.aliases) + "）"
    head += "｜" + ref.entity_type
    if ref.summary:
        head += "：" + ref.summary
    if ref.attributes:
        attrs = "；".join(str(k) + "=" + str(v) for k, v in list(ref.attributes.items())[:6])
        head += "｜" + attrs
    return head
