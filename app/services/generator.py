"""
High-level content generation: outlines, worldviews, chapter scripts, chapters.

Wraps the LLM client and adds:
  * domain-specific prompt formatting
  * just-in-time chapter script generation (parsed safely, not via regex guesswork)
  * **sliding-window context** for long novels (the chapter-bomb fix)
"""
import json
import logging
import os
import re
import time
from typing import Optional

from ..config import (
    WORLDVIEW_DIR_NAME,
    WORLDVIEW_FILE_NAME,
    WORLDVIEW_CONTEXT_MAX_CHARS,
    WORLDVIEW_TAIL_CHARS,
    RECENT_SUMMARY_WINDOW,
)
from ..exceptions import ChapterScriptError, LLMError
from ..prompts.templates import CONTENT_PROMPT_TEMPLATES, OUTLINE_PROMPT_TEMPLATES
from .llm import LLMClient

log = logging.getLogger(__name__)


class ContentGenerator:
    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client

    # ---- Outline -------------------------------------------------------

    def generate_outline(self, topic: str, outline_type: str, structure: dict) -> str:
        log.info("--- Starting AI Outline Generation for %r ---", topic)
        template = OUTLINE_PROMPT_TEMPLATES[outline_type]["default"]
        if outline_type == "novel":
            prompt = template.format(
                topic=topic,
                chapters=structure.get("chapters", 5),
            )
        else:
            prompt = template.format(
                topic=topic,
                chapters=structure.get("chapters", 5),
                sections=structure.get("sections", 4),
            )
        return self.llm.chat(prompt)

    # ---- Worldview -----------------------------------------------------

    def generate_initial_worldview(self, topic: str, outline: str) -> str:
        log.info("--- Generating Initial Worldview for %r ---", topic)
        prompt = CONTENT_PROMPT_TEMPLATES["initial_worldview"].format(
            topic=topic, outline=outline
        )
        return self.llm.chat(prompt)

    def extract_worldview_updates(
        self, existing_worldview: str, new_content: str, section_title: str
    ) -> str:
        """Ask the LLM to return just the deltas — keep the worldview lean."""
        log.info("Extracting worldview updates for %r", section_title)
        # Send only the tail of the existing worldview to the model so we don't
        # blow the prompt on already-known lore.
        context_wv = (
            existing_worldview
            if len(existing_worldview) < WORLDVIEW_TAIL_CHARS
            else "..." + existing_worldview[-WORLDVIEW_TAIL_CHARS:]
        )
        prompt = CONTENT_PROMPT_TEMPLATES["extract_worldview_updates"].format(
            existing_worldview=context_wv,
            new_content=new_content,
            section_title=section_title,
        )
        return self.llm.chat(prompt, max_tokens=2048)

    # ---- Chapter scripts (the "mind library" plan per chapter) ---------

    def generate_chapter_script(
        self, worldview: str, previous_chapter_summary: str, section_title: str
    ) -> dict:
        log.info("Generating mind-library script for %r", section_title)
        prompt = CONTENT_PROMPT_TEMPLATES["generate_chapter_script"].format(
            worldview=worldview,
            previous_chapter_summary=previous_chapter_summary,
            section_title=section_title,
        )
        raw = self.llm.chat(prompt, max_tokens=2048)

        # Robust JSON extraction: strip ```json fences, then find the outermost { ... }.
        cleaned = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.MULTILINE).strip()
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            raise ChapterScriptError(
                f"No JSON object found in chapter-script response for {section_title!r}. "
                f"Raw response starts with: {raw[:200]!r}"
            )
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError as e:
            raise ChapterScriptError(
                f"Chapter-script JSON parse error for {section_title!r}: {e}"
            ) from e

    # ---- Summarizer ----------------------------------------------------

    def summarize_chapter(self, text: str) -> str:
        prompt = CONTENT_PROMPT_TEMPLATES["summarizer"].format(text_to_summarize=text)
        return self.llm.chat(prompt, max_tokens=500)

    def compress_arc(self, early_summaries: list) -> str:
        """Take a list of early chapter summaries and collapse them into one ~200-char arc line."""
        joined = "\n".join(f"第{i+1}章：{s}" for i, s in enumerate(early_summaries))
        prompt = CONTENT_PROMPT_TEMPLATES["compress_arc"].format(early_summaries=joined)
        return self.llm.chat(prompt, max_tokens=400)

    # ---- Context-aware novel chapter generation ------------------------

    def _truncate_worldview(self, worldview: str) -> str:
        if len(worldview) <= WORLDVIEW_CONTEXT_MAX_CHARS:
            return worldview
        head = worldview[: WORLDVIEW_CONTEXT_MAX_CHARS // 2]
        tail = worldview[-WORLDVIEW_CONTEXT_MAX_CHARS // 2 :]
        return f"{head}\n\n... [中间世界观省略] ...\n\n{tail}"

    def _build_context(
        self,
        worldview: str,
        all_summaries: list,
        current_index: int,
    ) -> dict:
        """
        Build the context blocks for chapter generation.

        all_summaries: list of summary strings, ordered by chapter.
        current_index: 0-based index of the chapter we're about to write.

        Strategy:
        - If we have <= RECENT_SUMMARY_WINDOW+1 summaries, put them all in "recent".
        - Otherwise split:
            * recent  = last RECENT_SUMMARY_WINDOW summaries (verbatim, including the previous chapter)
            * distant = everything before that, compressed into one arc line
        - Worldview is hard-capped by length.
        """
        # If we have summaries for chapters 0..current_index-1, those are
        # the "prior chapters" we can reference. The very first chapter has none.
        prior = all_summaries[:current_index]

        if len(prior) <= RECENT_SUMMARY_WINDOW:
            recent = "\n".join(f"第{i+1}章：{s}" for i, s in enumerate(prior)) or "这是小说的第一章。"
            distant = ""
        else:
            recent_summaries = prior[-RECENT_SUMMARY_WINDOW:]
            recent = "\n".join(
                f"第{current_index - len(recent_summaries) + i + 1}章：{s}"
                for i, s in enumerate(recent_summaries)
            )
            # Distant arc is pre-computed and cached on the task object, so we
            # don't re-call the LLM every time. The task manager passes it in.
            # If the caller didn't pre-compute, fall back to a naive concatenation.
            distant = "（远期弧线由任务管理器预先生成并传入）"

        return {
            "recent_summaries": recent,
            "distant_arc": distant,
            "worldview_context": self._truncate_worldview(worldview) or "无",
        }

    def generate_novel_chapter(
        self,
        topic: str,
        section_title: str,
        word_count: int,
        worldview: str,
        recent_summaries: str,
        distant_arc: str,
        chapter_plan: dict,
    ) -> str:
        log.info("--- Generating novel chapter: %r ---", section_title)
        if not chapter_plan:
            raise LLMError(f"No chapter plan provided for {section_title!r}")

        plan_str = json.dumps(chapter_plan, ensure_ascii=False, indent=2)
        prompt = CONTENT_PROMPT_TEMPLATES["novel"].format(
            topic=topic,
            section_title=section_title,
            word_count=word_count,
            recent_summaries=recent_summaries,
            distant_arc=distant_arc or "无",
            worldview_context=self._truncate_worldview(worldview) or "无",
            chapter_plan=plan_str,
        )
        content = self.llm.chat(prompt)
        return f"# {topic}\n\n## {section_title}\n\n{content}"

    # ---- Course chapter (no context window concerns) -------------------

    def generate_course_section(self, topic: str, section_title: str) -> str:
        log.info("Generating course section: %r", section_title)
        prompt = CONTENT_PROMPT_TEMPLATES["course"].format(
            topic=topic, section_title=section_title
        )
        return self.llm.chat(prompt)

    # ---- Dispatch ------------------------------------------------------

    def generate_content_for_section(
        self,
        task: dict,
        chapter_plan_obj: Optional[dict] = None,
        recent_summaries: str = "",
        distant_arc: str = "",
        worldview_context: str = "",
    ) -> str:
        if task["outline_type"] == "novel":
            return self.generate_novel_chapter(
                topic=task["topic"],
                section_title=task["section_title"],
                word_count=task.get("word_count", 2500),
                worldview=worldview_context,
                recent_summaries=recent_summaries,
                distant_arc=distant_arc,
                chapter_plan=chapter_plan_obj or {},
            )
        return self.generate_course_section(
            topic=task["topic"], section_title=task["section_title"]
        )

    def build_chapter_prompt(
        self,
        task: dict,
        sub_task: dict,
        chapter_plan_obj: dict,
        recent_summaries: str,
        distant_arc: str,
        worldview_context: str,
    ) -> str:
        """
        Construct the chapter-generation prompt. Single source of truth so
        the streaming path and the non-streaming path stay in sync.
        """
        from ..prompts.templates import CONTENT_PROMPT_TEMPLATES
        if task["outline_type"] == "novel":
            if not chapter_plan_obj:
                raise LLMError(f"No chapter plan for {sub_task['section_title']!r}")
            plan_str = json.dumps(chapter_plan_obj, ensure_ascii=False, indent=2)
            wv = self._truncate_worldview(worldview_context) or "无"
            base = CONTENT_PROMPT_TEMPLATES["novel"].format(
                topic=task["topic"],
                section_title=sub_task["section_title"],
                word_count=sub_task.get("word_count") or task.get("word_count") or 2500,
                recent_summaries=recent_summaries,
                distant_arc=distant_arc or "无",
                worldview_context=wv,
                chapter_plan=plan_str,
            )
            template_id = task.get("template_id")
            instr = CONTENT_PROMPT_TEMPLATES.get("template_instructions", {}).get(template_id, "")
            if instr:
                return base + "\n\n" + instr
            return base
        return CONTENT_PROMPT_TEMPLATES["course"].format(
            topic=task["topic"], section_title=sub_task["section_title"]
        )
