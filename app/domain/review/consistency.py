"""
Post-generation review (REQ-ENG-05).

Two passes:
  1. deterministic checks (cheap, no model): empty/too-short, plan beats missing
     from prose, foreshadow mention without status change, repeated openings;
  2. an LLM review constrained by the story bible, parsed via strict schema.

Issues carry severity + a quotable span so the UI can jump to the paragraph and
offer a targeted rewrite.
"""
from __future__ import annotations

import logging

from sqlalchemy import select

from ...models import BibleForeshadow, Chapter, ReviewIssue, ReviewRun
from ...models.base import now_utc
from ...prompts import registry
from ..bible.slice import BibleSlicer

log = logging.getLogger(__name__)


class ReviewIssuePayload:
    pass


class ReviewEngine:
    def __init__(self, session, gateway):
        self.session = session
        self.gateway = gateway

    # --------------------------------------------------------------- run
    def run(self, *, project, chapter: Chapter, version, plan_node=None,
            task_id=None, on_event=None) -> tuple[ReviewRun, int]:
        emit = on_event or (lambda *_: None)
        run = ReviewRun(chapter_id=chapter.id, version_id=version.id, task_id=task_id,
                        kind="consistency", status="running",
                        bible_revision=int(project.bible_revision or 0))
        self.session.add(run)
        self.session.flush()

        issues: list[dict] = []
        issues.extend(self._deterministic_checks(chapter, version, plan_node))
        try:
            issues.extend(self._llm_review(project, chapter, version, plan_node, task_id))
        except Exception as exc:  # degraded but never silent success
            log.warning("LLM review failed for chapter %s: %s", chapter.id, exc)
            run.summary = "自动审校模型调用失败，仅完成规则校验：" + str(exc)

        for item in issues:
            self.session.add(ReviewIssue(
                review_id=run.id,
                category=item.get("category", "consistency"),
                severity=item.get("severity", "minor"),
                description=item.get("description", ""),
                quote=item.get("quote", "")[:600] if item.get("quote") else None,
                suggestion=item.get("suggestion"),
                entity_ids=item.get("entity_ids") or [],
                foreshadow_codes=item.get("foreshadow_codes") or [],
                status="open",
            ))
        scores = self._scores(issues)
        run.scores = scores
        if not run.summary:
            run.summary = self._summary(issues, scores)
        run.status = "done"
        run.finished_at = now_utc()
        run.updated_at = now_utc()
        emit("review_done", {"chapter_id": chapter.id, "review_id": run.id,
                             "issues": len(issues), "scores": scores})
        return run, len(issues)

    # ------------------------------------------------------ deterministic
    def _deterministic_checks(self, chapter, version, plan_node) -> list[dict]:
        issues: list[dict] = []
        content = version.content_md or ""
        target = chapter.target_words or 2200
        words = version.word_count or 0
        if words < target * 0.55:
            issues.append({
                "category": "pacing", "severity": "major",
                "description": "本章字数 " + str(words) + " 明显低于目标 " + str(target) +
                               "，节拍可能被压缩，转折缺少铺垫空间。",
                "suggestion": "重写本章，或提高目标字数后重排节拍。",
            })
        beats = ((plan_node.content or {}) if plan_node else {}).get("beats") or []
        missing = []
        for beat in beats:
            summary = str(beat.get("summary") or "")
            keywords = [w for w in summary.replace("，", " ").replace("。", " ").split() if len(w) >= 2]
            hit = any(word in content for word in keywords[:6])
            if keywords and not hit:
                missing.append(str(beat.get("seq", "")) + "." + summary[:24])
        if missing:
            issues.append({
                "category": "consistency", "severity": "major",
                "description": "规划中的以下节拍在正文中没有明显落地：" + "；".join(missing[:4]),
                "suggestion": "补充对应场景，或回到章节大纲调整节拍。",
            })
        foreshadow_codes = []
        if plan_node is not None:
            foreshadow_codes = list((plan_node.content or {}).get("foreshadow_payoff") or [])
        for code in foreshadow_codes:
            row = self.session.execute(select(BibleForeshadow).where(
                BibleForeshadow.project_id == chapter.project_id,
                BibleForeshadow.code == code)).scalar_one_or_none()
            if row is not None and row.status not in ("paid_off",):
                issues.append({
                    "category": "foreshadow", "severity": "minor",
                    "description": "规划要求在本章回收伏笔 " + code + "《" + row.title + "》，但账本状态仍为 " + row.status + "。",
                    "suggestion": "确认正文是否已交代回收，并在伏笔账本中更新状态。",
                    "foreshadow_codes": [code],
                })
        paragraphs = [p for p in content.split("\n\n") if p.strip()]
        if len(paragraphs) >= 4:
            openings = [p.strip()[:2] for p in paragraphs[:6]]
            if len(set(openings)) <= 2 and len(openings) >= 4:
                issues.append({
                    "category": "style", "severity": "minor",
                    "description": "连续多段以相同方式开头，句式单调。",
                    "quote": paragraphs[0].strip()[:60],
                    "suggestion": "调换其中几段的切入视角或从环境写起。",
                })
        return issues

    # --------------------------------------------------------------- llm
    def _llm_review(self, project, chapter, version, plan_node, task_id) -> list[dict]:
        from .schemas import ReviewResult
        slicer = BibleSlicer(self.session)
        bible_slice = slicer.slice(project.id, chapter_seq=chapter.seq,
                                   focus_text=version.content_md[:1500], budget_tokens=2600)
        prompt = registry.render(
            registry.REVIEW_TEMPLATE,
            bible_slice=slicer.render(bible_slice) or "（暂无圣经，仅做文风与节奏检查）",
            chapter_plan=self._json(plan_node.content if plan_node else {}),
            content=version.content_md[:12000],
        )
        response = self.gateway.generate(
            purpose="review", system=registry.SYSTEM_REVIEWER, prompt=prompt,
            max_tokens=2400, temperature=0.2, json_mode=True,
            project_id=project.id, task_id=task_id,
            prompt_template_id="review", schema_version=registry.PROMPT_VERSION,
            context={"kind": "review", "characters": self._character_names(project.id),
                     "chapter_title": chapter.title},
            session=self.session,
        )
        from ...infrastructure.llm.structured import StructuredParser
        result = StructuredParser().parse(response.text, ReviewResult)
        issues = []
        for item in result.issues:
            if not item.description.strip():
                continue
            issues.append({
                "category": item.category, "severity": item.severity,
                "description": item.description, "quote": item.quote,
                "suggestion": item.suggestion, "foreshadow_codes": item.foreshadow_codes,
            })
        self._llm_scores = result.scores.model_dump()
        return issues

    def _character_names(self, project_id: int) -> list[str]:
        from ...models import BibleEntity
        rows = self.session.execute(select(BibleEntity).where(
            BibleEntity.project_id == project_id,
            BibleEntity.entity_type == "character")).scalars()
        return [r.name for r in rows][:6]

    # ------------------------------------------------------------ scores
    def _scores(self, issues: list[dict]) -> dict:
        base = dict(getattr(self, "_llm_scores", {}) or {})
        penalty = {"blocker": 22, "major": 11, "minor": 4}
        total_penalty = sum(penalty.get(i.get("severity", "minor"), 4) for i in issues)
        scores = {
            "consistency": max(0, int(base.get("consistency", 92) - total_penalty * 0.7)),
            "style": max(0, int(base.get("style", 90) - total_penalty * 0.3)),
            "pacing": max(0, int(base.get("pacing", 88) - total_penalty * 0.3)),
            "character_voice": max(0, int(base.get("character_voice", 90) - total_penalty * 0.3)),
        }
        scores["overall"] = int(sum(scores.values()) / 4)
        return scores

    @staticmethod
    def _summary(issues: list[dict], scores: dict) -> str:
        if not issues:
            return "未发现明显的一致性问题，评分 " + str(scores.get("overall", 0)) + "。"
        major = [i for i in issues if i.get("severity") in ("blocker", "major")]
        return ("共发现 " + str(len(issues)) + " 个问题（其中 " + str(len(major)) +
                " 个需优先处理），综合评分 " + str(scores.get("overall", 0)) + "。")

    @staticmethod
    def _json(value) -> str:
        import json
        return json.dumps(value or {}, ensure_ascii=False, indent=1)
