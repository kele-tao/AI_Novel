"""Layered planning application service (M3)."""
from __future__ import annotations

import logging

from sqlalchemy import select

from ..domain.errors import ConflictError, ErrorCode, NotFoundError
from ..domain.planning.digest import (book_digest, chapter_digest, compute_impact,
                                      volume_digest)
from ..domain.planning.schemas import BookPlan, ChapterPlan, VolumePlan
from ..models import Chapter, NovelProject, PlanChange, PlanNode, Volume
from ..models.base import now_utc
from ..prompts import registry
from ..utils import sha256

log = logging.getLogger(__name__)


class PlanningService:
    def __init__(self, session, gateway):
        self.session = session
        self.gateway = gateway

    # ------------------------------------------------------------ queries
    def book_node(self, project_id: int) -> PlanNode | None:
        return self.session.execute(select(PlanNode).where(
            PlanNode.project_id == project_id, PlanNode.node_type == "book")).scalars().first()

    def tree(self, project: NovelProject) -> dict:
        book = self.book_node(project.id)
        volumes = list(self.session.execute(
            select(Volume).where(Volume.project_id == project.id).order_by(Volume.seq)).scalars())
        chapter_nodes = list(self.session.execute(
            select(PlanNode).where(PlanNode.project_id == project.id,
                                   PlanNode.node_type == "chapter").order_by(PlanNode.seq)).scalars())
        nodes_by_volume: dict = {}
        for node in chapter_nodes:
            nodes_by_volume.setdefault(node.volume_id, []).append(node)
        return {
            "book": _node_view(book),
            "volumes": [
                {
                    "id": v.id, "seq": v.seq, "title": v.title, "intent": v.intent,
                    "arc": v.arc, "climax": v.climax, "revision": v.revision,
                    "chapters": [_node_view(n) for n in nodes_by_volume.get(v.id, [])],
                }
                for v in volumes
            ],
            "unassigned": [_node_view(n) for n in nodes_by_volume.get(None, [])],
            "impact": compute_impact(self.session, project.id),
        }

    # ------------------------------------------------------------- generate
    def generate_book_plan(self, project: NovelProject, *, outline: str = "",
                           task_id: int | None = None) -> PlanNode:
        history = self._history(project.id)
        prompt = registry.render(
            registry.BOOK_PLAN_TEMPLATE,
            title=project.title, topic=project.topic or "",
            outline=(outline or project.synopsis or project.topic or "")[:6000],
            history=history,
        )
        response = self.gateway.generate(
            purpose="plan", system=registry.SYSTEM_PLANNER, prompt=prompt,
            max_tokens=3000, temperature=0.6, json_mode=True,
            project_id=project.id, task_id=task_id,
            prompt_template_id="book_plan", schema_version=registry.PROMPT_VERSION,
            context={"kind": "plan_book", "topic": project.topic, "title": project.title,
                     "chapters": project.target_chapters, "characters": self._names(project.id)},
            session=self.session,
        )
        from ..infrastructure.llm.structured import StructuredParser
        plan = StructuredParser().parse(response.text, BookPlan)
        node = self.book_node(project.id)
        if node is None:
            node = PlanNode(project_id=project.id, node_type="book", seq=1, title=project.title)
            self.session.add(node)
            self.session.flush()
        node.title = project.title
        node.summary = plan.logline
        node.content = plan.model_dump()
        node.revision = int(node.revision or 1) + 1
        node.checksum = sha256(str(node.content))
        node.updated_at = now_utc()
        self._ensure_volumes(project, plan)
        self._assign_chapters_to_volumes(project)
        self._ensure_foreshadows(project, plan)
        project.status = "planning" if project.status == "draft" else project.status
        return node

    def generate_volume_plan(self, project: NovelProject, volume: Volume, *,
                             task_id: int | None = None) -> dict:
        book = self.book_node(project.id)
        chapters = list(self.session.execute(
            select(Chapter).where(Chapter.project_id == project.id,
                                  Chapter.volume_id == volume.id,
                                  Chapter.deleted_at.is_(None)).order_by(Chapter.seq)).scalars())
        if not chapters:
            raise ConflictError("该卷还没有章节，无法生成卷规划", code=ErrorCode.PLAN_INCOMPLETE)
        from ..domain.bible.slice import BibleSlicer
        slicer = BibleSlicer(self.session)
        bible_slice = slicer.slice(project.id, chapter_seq=chapters[0].seq,
                                   focus_text=volume.title or "", budget_tokens=2200)
        prompt = registry.render(
            registry.VOLUME_PLAN_TEMPLATE,
            volume_seq=volume.seq, title=project.title,
            book_digest=self._json(book.content if book else {}),
            volume_existing=self._json({"title": volume.title, "intent": volume.intent,
                                        "arc": volume.arc, "climax": volume.climax}),
            start_seq=chapters[0].seq, end_seq=chapters[-1].seq, chapter_count=len(chapters),
            bible_slice=slicer.render(bible_slice) or "（暂无）",
        )
        response = self.gateway.generate(
            purpose="plan", system=registry.SYSTEM_PLANNER, prompt=prompt,
            max_tokens=2600, temperature=0.6, json_mode=True,
            project_id=project.id, task_id=task_id,
            prompt_template_id="volume_plan",
            context={"kind": "plan_volume", "volume_title": volume.title,
                     "chapter_count": len(chapters), "start_seq": chapters[0].seq,
                     "characters": self._names(project.id)},
            session=self.session,
        )
        from ..infrastructure.llm.structured import StructuredParser
        plan = StructuredParser().parse(response.text, VolumePlan)
        volume.title = plan.title or volume.title
        volume.intent = plan.intent or volume.intent
        volume.arc = plan.arc or volume.arc
        volume.climax = plan.climax or volume.climax
        volume.revision = int(volume.revision or 1) + 1
        volume.updated_at = now_utc()
        for item in plan.chapters:
            chapter = next((c for c in chapters if c.seq == item.seq), None)
            if chapter is None:
                continue
            node = self._chapter_node(project.id, chapter, volume.id)
            node.title = item.title or node.title
            node.summary = item.outline
            payload = dict(node.content or {})
            payload.update({"title": item.title or chapter.title, "outline": item.outline,
                            "goal": item.goal})
            node.content = payload
            node.revision = int(node.revision or 1) + 1
            node.updated_at = now_utc()
            if item.title:
                chapter.title = item.title
        self._log_change(project, "volume", volume.id, volume.revision - 1, volume.revision,
                         {"chapters": len(plan.chapters)}, task_id)
        return {"volume_id": volume.id, "chapters": len(plan.chapters)}

    # --------------------------------------------------------------- edit
    def apply_edit(self, node: PlanNode, patch: dict, expected_revision: int | None) -> PlanNode:
        if expected_revision is not None and int(expected_revision) != int(node.revision):
            raise ConflictError("规划已被其他操作更新",
                                code=ErrorCode.VALIDATION_REVISION_CONFLICT,
                                details={"expected_revision": expected_revision,
                                         "current_revision": node.revision})
        old_rev = int(node.revision or 1)
        content = dict(node.content or {})
        for key in ("title", "outline", "pov", "goal", "conflict", "turning_point",
                    "ending_hook", "foreshadow_plant", "foreshadow_payoff", "target_words"):
            if key in patch and patch[key] is not None:
                content[key] = patch[key]
        if "beats" in patch and isinstance(patch["beats"], list):
            content["beats"] = patch["beats"]
        if isinstance(patch.get("content"), dict):
            content.update(patch["content"])
        node.content = content
        if patch.get("title"):
            node.title = patch["title"]
        if patch.get("summary") is not None:
            node.summary = patch["summary"]
        node.revision = old_rev + 1
        node.checksum = sha256(str(content))
        node.updated_at = now_utc()
        self._log_change(None, "chapter" if node.node_type == "chapter" else "book",
                         node.id, old_rev, node.revision,
                         {"fields": sorted(patch.keys())}, None, project_id=node.project_id)
        return node

    def edit_book(self, project: NovelProject, payload: dict, expected_revision: int | None) -> PlanNode:
        node = self.book_node(project.id)
        if node is None:
            node = PlanNode(project_id=project.id, node_type="book", seq=1,
                            title=project.title, content={})
            self.session.add(node)
            self.session.flush()
        content = dict(node.content or {})
        for key in ("logline", "theme", "premise", "protagonist_arc", "antagonist_arc",
                    "structure", "volumes", "foreshadows", "world_rules"):
            if key in payload:
                content[key] = payload[key]
        return self.apply_edit(node, {"content": content}, expected_revision)

    # ------------------------------------------------------------ impact
    def impact(self, project: NovelProject) -> dict:
        return compute_impact(self.session, project.id)

    def resolve_for_chapter(self, chapter: Chapter) -> dict:
        book = self.book_node(chapter.project_id)
        volume = None
        if chapter.volume_id:
            volume = self.session.execute(select(Volume).where(Volume.id == chapter.volume_id)).scalar_one_or_none()
        node = None
        if chapter.plan_node_id:
            node = self.session.execute(select(PlanNode).where(PlanNode.id == chapter.plan_node_id)).scalar_one_or_none()
        return {
            "chapter": {"id": chapter.id, "seq": chapter.seq, "title": chapter.title,
                        "status": chapter.status, "stale_reason": chapter.stale_reason},
            "book": _node_view(book),
            "volume": ({"id": volume.id, "seq": volume.seq, "title": volume.title,
                        "intent": volume.intent, "arc": volume.arc, "climax": volume.climax,
                        "revision": volume.revision} if volume else None),
            "chapter_plan": _node_view(node),
            "revisions": {"book": chapter.plan_book_rev, "volume": chapter.plan_volume_rev,
                          "chapter": chapter.plan_chapter_rev},
        }

    # ----------------------------------------------------------- helpers
    def _chapter_node(self, project_id: int, chapter: Chapter, volume_id) -> PlanNode:
        if chapter.plan_node_id:
            existing = self.session.execute(select(PlanNode).where(PlanNode.id == chapter.plan_node_id)).scalar_one_or_none()
            if existing is not None:
                return existing
        node = self.session.execute(select(PlanNode).where(
            PlanNode.project_id == project_id, PlanNode.node_type == "chapter",
            PlanNode.seq == chapter.seq)).scalars().first()
        if node is None:
            node = PlanNode(project_id=project_id, volume_id=volume_id, node_type="chapter",
                            seq=chapter.seq, title=chapter.title, content={})
            self.session.add(node)
            self.session.flush()
        chapter.plan_node_id = node.id
        return node

    def _ensure_volumes(self, project: NovelProject, plan: BookPlan) -> None:
        if not plan.volumes:
            return
        existing = {v.seq: v for v in self.session.execute(
            select(Volume).where(Volume.project_id == project.id)).scalars()}
        for spec in plan.volumes:
            volume = existing.get(spec.seq)
            if volume is None:
                volume = Volume(project_id=project.id, seq=spec.seq,
                                title=spec.title or ("第" + str(spec.seq) + "卷"))
                self.session.add(volume)
            volume.title = spec.title or volume.title
            volume.intent = spec.intent or volume.intent
            volume.arc = spec.arc or volume.arc
            volume.climax = spec.climax or volume.climax
        self.session.flush()

    def _assign_chapters_to_volumes(self, project: NovelProject) -> None:
        """Bind existing (orphan) chapters to the volumes the book plan declared.

        Chapters may already exist before the outline is generated (the creator
        pre-creates a skeleton), so the plan must adopt them rather than leaving
        them unassigned.
        """
        volumes = list(self.session.execute(
            select(Volume).where(Volume.project_id == project.id).order_by(Volume.seq)).scalars())
        if not volumes:
            return
        chapters = list(self.session.execute(
            select(Chapter).where(Chapter.project_id == project.id,
                                  Chapter.deleted_at.is_(None)).order_by(Chapter.seq)).scalars())
        if not chapters:
            return
        per_volume = max(len(chapters) // len(volumes), 1)
        for chapter in chapters:
            if chapter.volume_id:
                continue
            index = min((chapter.seq - 1) // per_volume, len(volumes) - 1)
            chapter.volume_id = volumes[index].id
            volume = volumes[index]
            node = self._chapter_node(project.id, chapter, volume.id)
            node.volume_id = volume.id
        self.session.flush()

    def _ensure_foreshadows(self, project: NovelProject, plan: BookPlan) -> None:
        from ..models import BibleForeshadow
        existing = {f.code: f for f in self.session.execute(
            select(BibleForeshadow).where(BibleForeshadow.project_id == project.id)).scalars()}
        for spec in plan.foreshadows:
            if not spec.code:
                continue
            row = existing.get(spec.code)
            if row is None:
                row = BibleForeshadow(project_id=project.id, code=spec.code,
                                      title=spec.title or spec.code)
                self.session.add(row)
            row.title = spec.title or row.title
            row.description = spec.description or row.description
            row.planned_payoff_chapter_seq = (spec.planned_payoff_chapter_seq
                                              or row.planned_payoff_chapter_seq)
            row.status = row.status or "planted"

    def _log_change(self, project, scope_type: str, scope_id: int, from_rev: int,
                    to_rev: int, changed: dict, task_id, project_id: int | None = None) -> None:
        pid = project.id if project is not None else project_id
        self.session.add(PlanChange(project_id=pid, scope_type=scope_type, scope_id=scope_id,
                                    from_revision=from_rev, to_revision=to_rev,
                                    changed_fields=changed, task_id=task_id))

    def _history(self, project_id: int) -> str:
        from ..models import StorySummary
        rows = list(self.session.execute(
            select(StorySummary).where(StorySummary.project_id == project_id,
                                       StorySummary.superseded_at.is_(None))
            .order_by(StorySummary.to_seq).limit(20)).scalars())
        return "\n".join("第" + str(r.from_seq) + "章：" + (r.text or "") for r in rows) or "（尚未生成正文）"

    def _names(self, project_id: int) -> list[str]:
        from ..models import BibleEntity
        rows = self.session.execute(select(BibleEntity).where(
            BibleEntity.project_id == project_id,
            BibleEntity.entity_type == "character")).scalars()
        return [r.name for r in rows][:6]

    @staticmethod
    def _json(value) -> str:
        import json
        return json.dumps(value or {}, ensure_ascii=False, indent=1)


def _node_view(node: PlanNode | None) -> dict | None:
    if node is None:
        return None
    return {"id": node.id, "node_type": node.node_type, "seq": node.seq,
            "title": node.title, "summary": node.summary, "content": node.content or {},
            "revision": node.revision, "status": node.status,
            "volume_id": node.volume_id,
            "updated_at": node.updated_at.isoformat() if node.updated_at else None}
