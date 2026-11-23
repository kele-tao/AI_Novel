"""
Context assembly (REQ-ENG-03).

Replaces the "summary sliding window" with four deterministic sections:

    bible  : relevance-sliced structured facts (never head/tail truncated)
    plan   : book -> volume -> chapter plan chain
    recent : full text of the last N chapters (not summaries)
    recall : keyword / FTS retrieval of older segments relevant to this chapter

Each section has a token budget; when a section overflows we degrade inside the
section (drop lowest-scoring items) and record what was dropped, so the debug
endpoint can explain exactly why something is missing.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from sqlalchemy import select, text as sql_text

from ...models import Chapter, ChapterSegment, ChapterVersion, PlanNode, StorySummary, Volume
from ...utils import estimate_tokens
from ..bible.schemas import BibleSlice

log = logging.getLogger(__name__)

_STOP = set("的了是在和与就都而及或一个我们你们他们这那有".split() if False else [])
_STOP_CHARS = set("的了是在和与就都而及或这那你我他她它有")


@dataclass
class ContextSection:
    name: str
    text: str
    tokens: int
    meta: dict = field(default_factory=dict)


@dataclass
class ContextBundle:
    bible: ContextSection
    plan: ContextSection
    recent: ContextSection
    recall: ContextSection
    total_tokens: int = 0
    budget: int = 0
    dropped: list[dict] = field(default_factory=list)

    def stats(self) -> dict:
        return {
            "budget": self.budget,
            "total_tokens": self.total_tokens,
            "sections": {s.name: {"tokens": s.tokens, **s.meta}
                         for s in (self.bible, self.plan, self.recent, self.recall)},
            "dropped": self.dropped[:20],
        }

    def render(self) -> dict[str, str]:
        return {s.name: s.text for s in (self.bible, self.plan, self.recent, self.recall)}


class ContextAssembler:
    def __init__(self, session, bible_slicer=None):
        self.session = session
        self._slicer = bible_slicer

    # ---------------------------------------------------------- sections
    def build(self, *, project, chapter: Chapter, chapter_plan: dict | None = None,
              budget_tokens: int = 12000, recent_count: int = 2,
              retrieval_top_k: int = 6) -> ContextBundle:
        plan_text = self._plan_section(project, chapter)
        focus_text = " ".join([
            str((chapter_plan or {}).get("title", "")),
            str((chapter_plan or {}).get("outline", "")),
            " ".join(str(b.get("summary", "")) for b in (chapter_plan or {}).get("beats", []) or []),
            chapter.title or "",
        ])
        bible_slice = self._bible_slice(project.id, chapter.seq, focus_text, budget_tokens)
        bible_text = self._render_bible(bible_slice)
        recent_text, recent_meta = self._recent_section(chapter, recent_count)
        recall_text, recall_meta = self._recall_section(chapter, focus_text, retrieval_top_k)

        sections = [
            ContextSection("plan", plan_text, estimate_tokens(plan_text), {"chars": len(plan_text)}),
            ContextSection("bible", bible_text, estimate_tokens(bible_text), bible_slice.stats),
            ContextSection("recent", recent_text, estimate_tokens(recent_text), recent_meta),
            ContextSection("recall", recall_text, estimate_tokens(recall_text), recall_meta),
        ]
        dropped: list[dict] = list(bible_slice.dropped)

        # Budget: mandatory = plan + bible. When over budget, shrink recent then recall.
        mandatory = sections[0].tokens + sections[1].tokens
        remaining = max(budget_tokens - mandatory, 0)
        half = max(remaining // 2, 0)
        if sections[2].tokens > half:
            sections[2] = self._shrink(sections[2], half, dropped)
        if sections[3].tokens > half:
            sections[3] = self._shrink(sections[3], half, dropped)
        total = sum(s.tokens for s in sections)
        bundle = ContextBundle(
            bible=sections[1], plan=sections[0], recent=sections[2], recall=sections[3],
            total_tokens=total, budget=budget_tokens, dropped=dropped,
        )
        if total > budget_tokens:
            log.warning("context over budget: %d > %d", total, budget_tokens)
        return bundle

    # ----------------------------------------------------------- helpers
    def _plan_section(self, project, chapter: Chapter) -> str:
        parts: list[str] = []
        book = self.session.execute(select(PlanNode).where(
            PlanNode.project_id == project.id, PlanNode.node_type == "book",
        )).scalars().first()
        if book and book.content:
            content = book.content
            parts.append("【全书总纲】")
            for key, label in (("logline", "一句话"), ("theme", "主题"),
                               ("premise", "前提"), ("protagonist_arc", "主角弧光"),
                               ("antagonist_arc", "对手弧光")):
                if content.get(key):
                    parts.append(label + "：" + str(content[key]))
            structure = content.get("structure") or []
            if structure:
                parts.append("幕结构：" + "；".join(
                    str(s.get("act", "")) + "(" + str(s.get("chapters", "")) + ")" +
                    (" - " + str(s.get("goal", "")) if s.get("goal") else "")
                    for s in structure))
            rules = content.get("world_rules") or []
            if rules:
                parts.append("世界规则：" + "；".join(str(r) for r in rules[:8]))
        volume = None
        if chapter.volume_id:
            volume = self.session.execute(select(Volume).where(Volume.id == chapter.volume_id)).scalar_one_or_none()
        if volume is not None:
            parts.append("【本卷规划】" + "｜".join(filter(None, [
                "第" + str(volume.seq) + "卷 " + (volume.title or ""),
                "意图：" + (volume.intent or ""),
                "弧线：" + (volume.arc or ""),
                "高潮：" + (volume.climax or ""),
            ])))
        node = None
        if chapter.plan_node_id:
            node = self.session.execute(select(PlanNode).where(PlanNode.id == chapter.plan_node_id)).scalar_one_or_none()
        if node is not None and node.content:
            content = node.content
            parts.append("【本章规划】")
            parts.append("章节大纲：" + str(content.get("outline", "")))
            for key, label in (("pov", "视角"), ("goal", "目标"), ("conflict", "冲突"),
                               ("turning_point", "转折"), ("ending_hook", "章末钩子")):
                if content.get(key):
                    parts.append(label + "：" + str(content[key]))
            beats = content.get("beats") or []
            if beats:
                parts.append("节拍：")
                for beat in beats:
                    parts.append("  " + str(beat.get("seq", "")) + ". [" +
                                 str(beat.get("kind", "")) + "] " + str(beat.get("summary", "")) +
                                 ("｜目标：" + str(beat.get("goal", "")) if beat.get("goal") else ""))
            for key, label in (("foreshadow_plant", "本章埋设伏笔"),
                               ("foreshadow_payoff", "本章回收伏笔")):
                if content.get(key):
                    parts.append(label + "：" + "、".join(str(x) for x in content[key]))
        return "\n".join(parts) or "（尚未生成规划）"

    def _bible_slice(self, project_id: int, chapter_seq: int, focus_text: str, budget: int) -> BibleSlice:
        if self._slicer is None:
            from ..bible.slice import BibleSlicer
            self._slicer = BibleSlicer(self.session)
        return self._slicer.slice(project_id, chapter_seq=chapter_seq, focus_text=focus_text,
                                  budget_tokens=max(int(budget * 0.32), 600))

    def _render_bible(self, bible_slice: BibleSlice) -> str:
        from ..bible.slice import BibleSlicer
        slicer = self._slicer or BibleSlicer(self.session)
        return slicer.render(bible_slice)

    def _recent_section(self, chapter: Chapter, count: int) -> tuple[str, dict]:
        chapters = list(self.session.execute(
            select(Chapter).where(Chapter.project_id == chapter.project_id,
                                  Chapter.deleted_at.is_(None),
                                  Chapter.seq < chapter.seq)
            .order_by(Chapter.seq.desc()).limit(max(count, 0) + 2)
        ).scalars())
        picked = []
        for prev in chapters:
            version = None
            if prev.current_version_id:
                version = self.session.execute(
                    select(ChapterVersion).where(ChapterVersion.id == prev.current_version_id)
                ).scalar_one_or_none()
            if version is None or not version.content_md:
                summary = self.session.execute(
                    select(StorySummary).where(StorySummary.chapter_id == prev.id)
                    .order_by(StorySummary.id.desc())
                ).scalars().first()
                if summary:
                    picked.append((prev, "[摘要] " + summary.text))
                continue
            picked.append((prev, version.content_md))
            if len(picked) >= count:
                break
        blocks = []
        for prev, content in reversed(picked):
            blocks.append("=== 第" + str(prev.seq) + "章 " + prev.title + " ===\n" + content)
        return "\n\n".join(blocks) or "（本章是开篇，没有前情正文）", {"chapters": [p.seq for p, _ in picked]}

    def _recall_section(self, chapter: Chapter, focus_text: str, top_k: int) -> tuple[str, dict]:
        terms = self._keywords(focus_text)
        if not terms or top_k <= 0:
            return "（无相关历史片段）", {"hits": [], "terms": terms[:8]}
        hits: list[tuple[float, ChapterSegment, Chapter]] = []
        fts_ok = False
        try:
            query = " OR ".join(terms[:6])
            rows = self.session.execute(sql_text(
                "SELECT s.id FROM chapter_segment s JOIN chapter c ON c.id = s.chapter_id "
                "WHERE s.text MATCH :q AND c.project_id = :pid AND c.seq < :seq LIMIT 40"
            ), {"q": query, "pid": chapter.project_id, "seq": chapter.seq}).fetchall()
            fts_ok = True
            ids = [r[0] for r in rows]
            if ids:
                segments = self.session.execute(
                    select(ChapterSegment).where(ChapterSegment.id.in_(ids))
                ).scalars().all()
                for seg in segments:
                    ch = self.session.execute(select(Chapter).where(Chapter.id == seg.chapter_id)).scalar_one_or_none()
                    if ch is not None:
                        hits.append((1.0, seg, ch))
        except Exception:  # pragma: no cover - dialect without FTS5
            fts_ok = False
        if not hits:
            stmt = select(ChapterSegment).join(Chapter, Chapter.id == ChapterSegment.chapter_id).where(
                Chapter.project_id == chapter.project_id, Chapter.seq < chapter.seq,
            ).order_by(ChapterSegment.id.desc()).limit(400)
            for seg in self.session.execute(stmt).scalars():
                score = sum(1 for t in terms if t in (seg.text or ""))
                if score:
                    ch = self.session.execute(select(Chapter).where(Chapter.id == seg.chapter_id)).scalar_one_or_none()
                    if ch is not None:
                        hits.append((score, seg, ch))
        hits.sort(key=lambda item: (-item[0], -item[1].id))
        blocks = []
        for score, seg, ch in hits[:top_k]:
            blocks.append("〔第" + str(ch.seq) + "章〕" + (seg.text or "")[:420])
        return ("\n".join(blocks) or "（无相关历史片段）", {
            "hits": [{"chapter_seq": ch.seq, "score": score, "chars": len(seg.text or "")}
                     for score, seg, ch in hits[:top_k]],
            "terms": terms[:8], "fts": fts_ok,
        })

    @staticmethod
    def _keywords(text: str) -> list[str]:
        if not text:
            return []
        cjk = re.findall(r"[\u4e00-\u9fff]{2,4}", text)
        latin = re.findall(r"[A-Za-z][A-Za-z0-9_]{2,}", text)
        seen: dict[str, int] = {}
        for word in cjk + latin:
            if any(ch in _STOP_CHARS for ch in word) and len(word) <= 2:
                continue
            seen[word] = seen.get(word, 0) + 1
        ordered = sorted(seen.items(), key=lambda kv: (-kv[1], kv[0]))
        return [w for w, _ in ordered[:12]]

    @staticmethod
    def _shrink(section: ContextSection, budget: int, dropped: list[dict]) -> ContextSection:
        if section.tokens <= budget:
            return section
        keep_ratio = budget / max(section.tokens, 1)
        limit = max(int(len(section.text) * keep_ratio), 200)
        text = section.text[:limit]
        cut = text.rfind("\n")
        if cut > 200:
            text = text[:cut]
        dropped.append({"section": section.name, "reason": "budget",
                        "dropped_chars": len(section.text) - len(text)})
        return ContextSection(section.name, text + "\n…（本节已按预算截断）",
                              estimate_tokens(text), section.meta)
