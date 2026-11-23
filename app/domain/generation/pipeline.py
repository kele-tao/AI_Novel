"""
The single-chapter generation pipeline (REQ-ENG-02/03/04/05/06).

    resolve plan -> assemble context -> generate prose -> review ->
    commit version -> extract bible patch -> summary

Every step is checkpointed on the task step row so a restart resumes from the
first unfinished step rather than redoing work (REQ-OPS-01).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from sqlalchemy import select

from ...models import (BiblePatch, Chapter, ChapterVersion, NovelProject,
                       PlanNode, ReviewIssue, ReviewRun, StorySummary, Volume)
from ...models.base import now_utc
from ...prompts import registry
from ...utils import count_words, estimate_tokens
from ..context.assembler import ContextAssembler
from ..planning.digest import book_digest, chapter_digest, volume_digest
from ..review.consistency import ReviewEngine
from .versioning import commit_version

log = logging.getLogger(__name__)


@dataclass
class GenerationResult:
    chapter_id: int
    version_id: int
    version_no: int
    words: int
    context_stats: dict
    review_id: int | None = None
    issues: int = 0
    bible_patch_id: int | None = None
    degraded: bool = False


class GenerationPipeline:
    def __init__(self, session, gateway, *, on_event=None):
        self.session = session
        self.gateway = gateway
        self.on_event = on_event or (lambda event_type, payload: None)
        self.assembler = ContextAssembler(session)

    # --------------------------------------------------------------- plan
    def ensure_chapter_plan(self, project: NovelProject, chapter: Chapter, *,
                            task_id: int | None = None, force: bool = False) -> PlanNode:
        node = None
        if chapter.plan_node_id:
            node = self.session.execute(select(PlanNode).where(PlanNode.id == chapter.plan_node_id)).scalar_one_or_none()
        if node is not None and node.content and not force:
            return node
        volume = None
        if chapter.volume_id:
            volume = self.session.execute(select(Volume).where(Volume.id == chapter.volume_id)).scalar_one_or_none()
        book = self.session.execute(select(PlanNode).where(
            PlanNode.project_id == project.id, PlanNode.node_type == "book")).scalars().first()
        recent = self._recent_digest(project.id, chapter.seq)
        bible_slice = self.assembler._bible_slice(project.id, chapter.seq, chapter.title or "", 4000)
        prompt = registry.render(
            registry.CHAPTER_PLAN_TEMPLATE,
            seq=chapter.seq, title=project.title,
            volume_title=(volume.title if volume else "（未分卷）"),
            book_digest=self._json(book.content if book else {}),
            volume_digest=self._json({k: getattr(volume, k, "") for k in
                                      ("title", "intent", "arc", "climax")} if volume else {}),
            recent=recent,
            chapter_outline=chapter.title,
            bible_slice=self.assembler._render_bible(bible_slice) or "（圣经纪要尚未建立）",
        )
        response = self.gateway.generate(
            purpose="plan", system=registry.SYSTEM_PLANNER, prompt=prompt,
            max_tokens=2600, temperature=0.6, json_mode=True,
            project_id=project.id, task_id=task_id,
            prompt_template_id="chapter_plan", schema_version=registry.PROMPT_VERSION,
            context={"kind": "plan_chapter", "chapter_title": chapter.title,
                     "seq": chapter.seq, "word_count": chapter.target_words,
                     "characters": self._names(project.id)},
            session=self.session,
        )
        from .schemas import ChapterPlan
        plan = self._parse(response.text, ChapterPlan, "chapter_plan")
        payload = plan.model_dump()
        if node is None:
            node = PlanNode(project_id=project.id, volume_id=chapter.volume_id,
                            node_type="chapter", seq=chapter.seq, title=plan.title or chapter.title)
            self.session.add(node)
            self.session.flush()
            chapter.plan_node_id = node.id
        node.title = plan.title or node.title
        node.summary = plan.outline
        node.content = payload
        node.revision = int(node.revision or 1) + 1
        node.checksum = chapter_digest(self.session, node)
        node.updated_at = now_utc()
        if plan.title and (not chapter.title or re.fullmatch(r"第\s*\d+\s*章", chapter.title.strip())):
            chapter.title = plan.title.strip()[:200]
        self.on_event("plan_ready", {"chapter_id": chapter.id, "beats": len(plan.beats)})
        return node

    # ------------------------------------------------------------ context
    def build_context(self, project: NovelProject, chapter: Chapter, plan_node: PlanNode):
        return self.assembler.build(
            project=project, chapter=chapter,
            chapter_plan=plan_node.content if plan_node else None,
            budget_tokens=self.assembler_budget(),
            recent_count=2, retrieval_top_k=6,
        )

    @staticmethod
    def assembler_budget() -> int:
        from ...config import settings
        return settings.context_budget_tokens

    # ------------------------------------------------------------- prose
    def generate_chapter(self, project: NovelProject, chapter: Chapter, *,
                         task_id: int | None = None, step_id: int | None = None,
                         force: bool = False) -> GenerationResult:
        plan_node = self.ensure_chapter_plan(project, chapter, task_id=task_id, force=force)
        bundle = self.build_context(project, chapter, plan_node)
        rendered = bundle.render()
        self.on_event("context_ready", {"chapter_id": chapter.id, **bundle.stats()})

        book = self.session.execute(select(PlanNode).where(
            PlanNode.project_id == project.id, PlanNode.node_type == "book")).scalars().first()
        volume = None
        if chapter.volume_id:
            volume = self.session.execute(select(Volume).where(Volume.id == chapter.volume_id)).scalar_one_or_none()
        prompt = registry.render(
            registry.PROSE_TEMPLATE,
            seq=chapter.seq, title=chapter.title,
            book_digest=self._json(book.content if book else {}),
            volume_digest=self._json({k: getattr(volume, k, "") for k in
                                      ("title", "intent", "arc", "climax")} if volume else {}),
            chapter_plan=self._json(plan_node.content if plan_node else {}),
            bible_slice=rendered["bible"] or "（暂无）",
            recent_full=rendered["recent"], retrieval=rendered["recall"],
            word_count=chapter.target_words or project.target_words or 2200,
            pov=(plan_node.content or {}).get("pov", "第三人称限知"),
        )
        response = self.gateway.generate(
            purpose="write", system=registry.SYSTEM_WRITER, prompt=prompt,
            max_tokens=8000, temperature=0.78,
            project_id=project.id, task_id=task_id, step_id=step_id,
            prompt_template_id="prose", schema_version=registry.PROMPT_VERSION,
            context={"kind": "prose", "chapter_title": chapter.title, "seq": chapter.seq,
                     "word_count": chapter.target_words or 2200,
                     "characters": self._names(project.id),
                     "beats": (plan_node.content or {}).get("beats", [])},
            context_stats=bundle.stats(),
            session=self.session,
        )
        content = self._clean_prose(response.text)
        if not content.strip():
            raise ValueError("模型返回空正文，未写入版本（拒绝占位文件）")
        self.on_event("prose_ready", {"chapter_id": chapter.id, "chars": len(content)})

        version = commit_version(
            self.session, chapter=chapter, content=content, source="generated",
            generation_task_id=task_id, model_profile_id=response.profile_id,
            plan_digest=chapter_digest(self.session, plan_node),
            bible_revision=project.bible_revision,
        )
        self.on_event("version_committed", {"chapter_id": chapter.id, "version_id": version.id,
                                            "version_no": version.version_no})

        review_run = None
        issues = 0
        try:
            review_run, issues = self.review_chapter(project, chapter, version,
                                                     plan_node=plan_node, task_id=task_id)
        except Exception as exc:  # review failure must not lose the prose
            log.warning("review failed for chapter %s: %s", chapter.id, exc)

        patch_id = None
        try:
            patch_id = self.extract_bible_patch(project, chapter, version, task_id=task_id)
        except Exception as exc:
            log.warning("bible extraction failed for chapter %s: %s", chapter.id, exc)

        try:
            self.summarize_chapter(project, chapter, version)
        except Exception as exc:  # pragma: no cover
            log.warning("summary failed for chapter %s: %s", chapter.id, exc)

        return GenerationResult(
            chapter_id=chapter.id, version_id=version.id, version_no=version.version_no,
            words=version.word_count, context_stats=bundle.stats(),
            review_id=review_run.id if review_run else None, issues=issues,
            bible_patch_id=patch_id, degraded=response.degraded,
        )

    # ------------------------------------------------------------ review
    def review_chapter(self, project, chapter, version, *, plan_node=None, task_id=None):
        engine = ReviewEngine(self.session, self.gateway)
        return engine.run(project=project, chapter=chapter, version=version,
                          plan_node=plan_node, task_id=task_id, on_event=self.on_event)

    # ------------------------------------------------------------- bible
    def extract_bible_patch(self, project, chapter, version, *, task_id=None) -> int | None:
        from ..bible.schemas import BibleExtraction
        from ..bible.slice import BibleSlicer
        existing = self._existing_entities(project.id)
        bible_slice = BibleSlicer(self.session).slice(
            project.id, chapter_seq=chapter.seq, focus_text=version.content_md[:2000],
            budget_tokens=2200)
        prompt = registry.render(
            registry.BIBLE_EXTRACT_TEMPLATE,
            existing_entities=existing,
            bible_slice=BibleSlicer(self.session).render(bible_slice) or "（暂无）",
            content=version.content_md[:12000],
        )
        response = self.gateway.generate(
            purpose="bible", system=registry.SYSTEM_EXTRACTOR, prompt=prompt,
            max_tokens=2400, temperature=0.2, json_mode=True,
            project_id=project.id, task_id=task_id,
            prompt_template_id="bible_extract", schema_version=registry.PROMPT_VERSION,
            context={"kind": "bible", "seq": chapter.seq, "characters": self._names(project.id)},
            session=self.session,
        )
        extraction = self._parse(response.text, BibleExtraction, "bible_extract")
        payload = extraction.model_dump(by_alias=True)
        if not any(payload.get(key) for key in ("entities", "states", "relations", "timeline", "foreshadows")):
            return None
        patch = BiblePatch(project_id=project.id, chapter_id=chapter.id, version_id=version.id,
                           task_id=task_id, payload=payload, status="pending",
                           model_profile_id=response.profile_id)
        self.session.add(patch)
        self.session.flush()
        # Incremental update (REQ-ENG-01): apply immediately when the merge is
        # unambiguous; anything conflicting stays 'conflict' for human decision.
        try:
            from ..bible.merge import BibleMerger
            report = BibleMerger(self.session).apply(project, patch)
            self.on_event("bible_patch_applied", {"chapter_id": chapter.id, "patch_id": patch.id,
                                                  "created": report.get("created", []),
                                                  "conflicts": len(report.get("conflicts", []))})
        except Exception as exc:  # keep the patch for manual review
            log.warning("bible patch auto-apply failed for chapter %s: %s", chapter.id, exc)
            patch.status = "pending"
        self.on_event("bible_patch_ready", {"chapter_id": chapter.id, "patch_id": patch.id,
                                            "status": patch.status})
        return patch.id

    # ----------------------------------------------------------- summary
    def summarize_chapter(self, project, chapter, version) -> StorySummary:
        prompt = registry.render(registry.SUMMARY_TEMPLATE, chapter_title=chapter.title,
                                 content=version.content_md[:9000])
        response = self.gateway.generate(
            purpose="summary", system=registry.SYSTEM_WRITER, prompt=prompt,
            max_tokens=600, temperature=0.4, project_id=project.id,
            prompt_template_id="summary", context={"kind": "summary",
                                                   "chapter_title": chapter.title,
                                                   "characters": self._names(project.id)},
            session=self.session,
        )
        text_value = response.text.strip()
        existing = self.session.execute(select(StorySummary).where(
            StorySummary.chapter_id == chapter.id)).scalars().all()
        for row in existing:
            row.superseded_at = now_utc()
        summary = StorySummary(project_id=project.id, level="chapter", chapter_id=chapter.id,
                               from_seq=chapter.seq, to_seq=chapter.seq, version_id=version.id,
                               text=text_value, token_estimate=estimate_tokens(text_value),
                               model_profile_id=response.profile_id)
        self.session.add(summary)
        return summary

    # ------------------------------------------------------------ rewrite
    def rewrite(self, project, chapter, *, instruction: str, target: ChapterVersion | None = None,
                task_id: int | None = None) -> GenerationResult:
        base = target
        if base is None and chapter.current_version_id:
            base = self.session.execute(select(ChapterVersion).where(
                ChapterVersion.id == chapter.current_version_id)).scalar_one_or_none()
        if base is None:
            return self.generate_chapter(project, chapter, task_id=task_id, force=True)
        from ..bible.slice import BibleSlicer
        slicer = BibleSlicer(self.session)
        bible_slice = slicer.slice(project.id, chapter_seq=chapter.seq,
                                   focus_text=instruction + " " + base.content_md[:1500],
                                   budget_tokens=2400)
        prompt = registry.render(registry.REWRITE_TEMPLATE, instruction=instruction,
                                 bible_slice=slicer.render(bible_slice) or "（暂无）",
                                 text=base.content_md[:12000])
        response = self.gateway.generate(
            purpose="rewrite", system=registry.SYSTEM_WRITER, prompt=prompt,
            max_tokens=8000, temperature=0.7, project_id=project.id, task_id=task_id,
            prompt_template_id="rewrite",
            context={"kind": "rewrite", "instruction": instruction, "text": base.content_md[:4000]},
            session=self.session,
        )
        content = self._clean_prose(response.text)
        if not content.strip():
            raise ValueError("改写结果为空，未写入版本")
        version = commit_version(self.session, chapter=chapter, content=content,
                                 source="rewritten", generation_task_id=task_id,
                                 model_profile_id=response.profile_id,
                                 rewrite_scope={"instruction": instruction, "from_version_id": base.id})
        self.on_event("version_committed", {"chapter_id": chapter.id, "version_id": version.id,
                                            "version_no": version.version_no})
        return GenerationResult(chapter_id=chapter.id, version_id=version.id,
                                version_no=version.version_no, words=version.word_count,
                                context_stats={}, degraded=response.degraded)

    # ------------------------------------------------------------ utils
    def _recent_digest(self, project_id: int, before_seq: int) -> str:
        rows = self.session.execute(
            select(StorySummary).where(StorySummary.project_id == project_id,
                                       StorySummary.to_seq < before_seq,
                                       StorySummary.superseded_at.is_(None))
            .order_by(StorySummary.to_seq.desc()).limit(4)
        ).scalars()
        rows = list(rows)
        rows.reverse()
        return "\n".join("第" + str(r.from_seq) + "章： " + (r.text or "") for r in rows) or "（开篇）"

    def _names(self, project_id: int) -> list[str]:
        from ...models import BibleEntity
        rows = self.session.execute(
            select(BibleEntity).where(BibleEntity.project_id == project_id,
                                      BibleEntity.entity_type == "character",
                                      BibleEntity.deleted_at.is_(None))
            .order_by(BibleEntity.importance.desc()).limit(6)
        ).scalars()
        return [r.name for r in rows]

    def _existing_entities(self, project_id: int) -> str:
        from ...models import BibleEntity
        rows = self.session.execute(
            select(BibleEntity).where(BibleEntity.project_id == project_id,
                                      BibleEntity.deleted_at.is_(None)).limit(40)
        ).scalars()
        return "\n".join("- " + r.name + "（" + r.entity_type + "）：" + (r.summary or "")[:60]
                          for r in rows) or "（暂无）"

    @staticmethod
    def _json(value) -> str:
        import json
        return json.dumps(value or {}, ensure_ascii=False, indent=1)

    @staticmethod
    def _parse(raw: str, model_cls, template_id: str):
        from ...infrastructure.llm.structured import StructuredParser
        parser = StructuredParser()
        try:
            return parser.parse(raw, model_cls)
        except Exception as exc:
            log.warning("structured parse for %s failed: %s", template_id, exc)
            raise

    @staticmethod
    def _clean_prose(text: str) -> str:
        body = (text or "").strip()
        body = re.sub(r"^```(?:json|markdown)?\s*", "", body)
        body = re.sub(r"```\s*$", "", body).strip()
        body = re.sub(r"^(?:正文|以下是正文)[:：]\s*", "", body)
        # the reader renders the chapter title; drop a duplicated leading heading
        body = re.sub(r"^#{1,3}\s*[^\n]*\n+", "", body, count=1)
        return body.strip()
