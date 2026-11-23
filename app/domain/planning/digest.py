"""
Plan digests + change impact analysis.

A chapter records the revisions of the book / volume / chapter plans it was
written against; when any of those revisions move, the chapter is marked
"stale" so the UI can surface "this chapter was written against an older plan".
"""
from __future__ import annotations

import json
from typing import Iterable

from sqlalchemy import select

from ...models import Chapter, PlanNode, Volume
from ...utils import sha256


def _norm(payload) -> str:
    if isinstance(payload, str):
        return payload
    return json.dumps(payload or {}, ensure_ascii=False, sort_keys=True, default=str)


def plan_digest(*parts) -> str:
    return sha256("|".join(_norm(p) for p in parts))[:32]


def book_digest(session, project_id: int) -> str:
    node = session.execute(select(PlanNode).where(
        PlanNode.project_id == project_id, PlanNode.node_type == "book",
    )).scalars().first()
    return plan_digest(node.content if node else {}, node.revision if node else 0)


def volume_digest(session, volume: Volume | None) -> str:
    if volume is None:
        return plan_digest({})
    return plan_digest({k: getattr(volume, k, "") for k in
                        ("title", "intent", "synopsis", "arc", "climax")}, volume.revision)


def chapter_digest(session, plan_node: PlanNode | None) -> str:
    if plan_node is None:
        return plan_digest({})
    return plan_digest(plan_node.content or {}, plan_node.revision)


def compute_impact(session, project_id: int) -> dict:
    """List chapters whose plan revisions no longer match the current plans."""
    chapters = list(session.execute(
        select(Chapter).where(Chapter.project_id == project_id, Chapter.deleted_at.is_(None))
        .order_by(Chapter.seq)
    ).scalars())
    book = session.execute(select(PlanNode).where(
        PlanNode.project_id == project_id, PlanNode.node_type == "book",
    )).scalars().first()
    book_rev = book.revision if book else 0
    volumes = {v.id: v for v in session.execute(
        select(Volume).where(Volume.project_id == project_id)).scalars()}
    chapter_nodes = {(n.id): n for n in session.execute(
        select(PlanNode).where(PlanNode.project_id == project_id,
                               PlanNode.node_type == "chapter")).scalars()}

    impacted = []
    for chapter in chapters:
        volume = volumes.get(chapter.volume_id) if chapter.volume_id else None
        node = chapter_nodes.get(chapter.plan_node_id) if chapter.plan_node_id else None
        reasons = []
        if chapter.plan_book_rev is not None and chapter.plan_book_rev != book_rev:
            reasons.append("book")
        if volume is not None and chapter.plan_volume_rev is not None and chapter.plan_volume_rev != volume.revision:
            reasons.append("volume")
        if node is not None and chapter.plan_chapter_rev is not None and chapter.plan_chapter_rev != node.revision:
            reasons.append("chapter")
        if reasons:
            impacted.append({
                "chapter_id": chapter.id,
                "seq": chapter.seq,
                "title": chapter.title,
                "status": chapter.status,
                "reasons": reasons,
            })
    return {"project_id": project_id, "book_revision": book_rev, "impacted": impacted,
            "total": len(impacted)}


def mark_stale(chapter: Chapter, reasons: Iterable[str]) -> None:
    chapter.stale_reason = ",".join(sorted(set(reasons)))[:16]
