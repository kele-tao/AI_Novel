"""
Task model + TaskManager.

This is the big one. v3 adds:
  * **Sliding-window context** for novels (recent summaries + compressed
    distant arc; the chapter-bomb fix).
  * **Streaming chapter generation** — text is published to the EventBus
    chunk by chunk, the SSE endpoint forwards it to the browser.
  * **Per-chapter retry** — `/tasks/<id>/retry/<index>` just deletes the
    file and bumps the worker.
  * **Soft pause** — the worker checks a flag *every chapter*.
  * **Re-queue an outline change** — `/tasks/<id>/regenerate/<index>`
    deletes the file and triggers regen, also editing the outline title.
  * **Memory bounding** — completed tasks are pruned, event subscribers
    get bounded queues.
  * **Atomic file writes** — partial writes can't corrupt a chapter.
"""
import json
import logging
import os
import queue
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ..config import (
    MIND_LIBRARY_DIR_NAME,
    MIND_LIBRARY_FILE_NAME,
    RECENT_SUMMARY_WINDOW,
    WORLDVIEW_DIR_NAME,
    WORLDVIEW_FILE_NAME,
    WORKS_LIBRARY_PATH,
)
from ..exceptions import ChapterScriptError, LLMError
from ..utils import atomic_write_text, sanitize_filename
from .events import EventBus, bus
from .generator import ContentGenerator

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# Task
# --------------------------------------------------------------------------

@dataclass
class Task:
    topic: str
    outline: str
    outline_type: str
    word_count: Optional[int] = None
    template_id: Optional[str] = None  # which template the user picked

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: str = "queued"
    is_cancellation_requested: bool = False
    is_paused: bool = False
    base_dir: str = ""
    sub_tasks: list = field(default_factory=list)
    completed_chapters: int = 0
    total_chapters: int = 0
    current_chapter_title: str = ""
    error_message: str = ""
    # Set of sub-task indices to re-generate. Cleared as they're processed.
    retry_queue: list = field(default_factory=list)
    created_at: float = field(default_factory=time.time)

    def __post_init__(self):
        if not self.base_dir:
            self.base_dir = os.path.join(
                WORKS_LIBRARY_PATH,
                self.outline_type,
                sanitize_filename(self.topic),
            )
        if not self.sub_tasks:
            self.sub_tasks = self._create_sub_tasks()
        self.total_chapters = len(self.sub_tasks)
        if not self.sub_tasks:
            raise ValueError("Failed to parse outline or no sub-tasks were created.")

    @staticmethod
    def _sanitize(name: str, max_length: int = 100) -> str:
        return sanitize_filename(name, max_length)

    def _create_sub_tasks(self) -> list:
        sub_tasks: list = []
        current_chapter_dir = ""

        if self.outline_type == "novel":
            chapter_counter = 1
            for line in self.outline.strip().split("\n"):
                line = line.strip()
                if not line or line.lower().startswith("书名："):
                    continue
                if line.startswith("###"):
                    chapter_title = line.replace("###", "").strip()
                    file_name = f"第{chapter_counter:03d}章-{self._sanitize(chapter_title)}.md"
                    sub_tasks.append({
                        "id": self.id,
                        "topic": self.topic,
                        "outline_type": self.outline_type,
                        "section_title": chapter_title,
                        "file_path": os.path.join(self.base_dir, file_name),
                        "base_dir": self.base_dir,
                        "word_count": self.word_count,
                        "index": len(sub_tasks),
                    })
                    chapter_counter += 1
        else:  # course
            for line in self.outline.strip().split("\n"):
                line = line.strip()
                if not line or line.lower().startswith("标题："):
                    continue
                if line.startswith("###"):
                    chapter_title = self._sanitize(line.replace("###", "").strip())
                    current_chapter_dir = os.path.join(self.base_dir, chapter_title)
                elif re.match(r"^\d+\.", line) and current_chapter_dir:
                    section_title = line.strip()
                    file_name = self._sanitize(section_title) + ".md"
                    sub_tasks.append({
                        "id": self.id,
                        "topic": self.topic,
                        "outline_type": self.outline_type,
                        "section_title": section_title,
                        "file_path": os.path.join(current_chapter_dir, file_name),
                        "base_dir": self.base_dir,
                        "word_count": self.word_count,
                        "index": len(sub_tasks),
                    })
        return sub_tasks

    def replace_outline(self, new_outline: str) -> int:
        """
        Edit the outline mid-run. Rebuilds sub_tasks: existing finished
        chapters keep their files; new / renamed chapters get appended
        to retry_queue. Returns the number of newly-queued chapters.
        """
        self.outline = new_outline
        old_filenames = {os.path.basename(st["file_path"]) for st in self.sub_tasks}
        old_total = len(self.sub_tasks)

        # Old retry_queue refers to indices in the *old* sub_tasks list —
        # map them to filenames first so we can rebuild a consistent queue
        # against the new sub_tasks list afterwards.
        pending_filenames = set()
        for idx in list(self.retry_queue):
            if 0 <= idx < len(self.sub_tasks):
                pending_filenames.add(os.path.basename(self.sub_tasks[idx]["file_path"]))

        self.sub_tasks = self._create_sub_tasks()
        self.total_chapters = len(self.sub_tasks)

        # Re-map pending_filenames into the new index space.
        new_retry = []
        for st in self.sub_tasks:
            base = os.path.basename(st["file_path"])
            if base in pending_filenames and st["index"] not in new_retry:
                new_retry.append(st["index"])

        added = 0
        for st in self.sub_tasks:
            base = os.path.basename(st["file_path"])
            if base not in old_filenames:
                if st["index"] not in new_retry:
                    new_retry.append(st["index"])
                added += 1

        self.retry_queue = new_retry
        return added


# --------------------------------------------------------------------------
# TaskManager
# --------------------------------------------------------------------------

class TaskManager:
    def __init__(self, generator: ContentGenerator, bus_: Optional[EventBus] = None):
        self.task_queue: "queue.Queue[Task]" = queue.Queue()
        self.generator = generator
        self.bus = bus_ or bus
        self.is_running = False
        self.thread: Optional[threading.Thread] = None
        self.current_task: Optional[Task] = None
        self._lock = threading.Lock()
        self._tasks: Dict[str, Task] = {}
        self._max_retained_completed = 20

    # ---- lifecycle ----

    def start(self) -> None:
        if self.is_running:
            return
        self.is_running = True
        self.thread = threading.Thread(target=self.worker, daemon=True)
        self.thread.start()
        log.info("Task manager started.")

    def stop(self) -> None:
        self.is_running = False
        if self.thread:
            self.thread.join(timeout=5)

    # ---- queue ops ----

    def add_task(self, task: Task) -> None:
        with self._lock:
            self._tasks[task.id] = task
        self.task_queue.put(task)
        self.bus.publish_global("task:added", task_id=task.id, topic=task.topic)
        log.info("Task %r (%s) added to queue.", task.topic, task.id)

    def cancel_task(self, task_id: str):
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False, "Task not found."
            if task.status == "running":
                task.is_cancellation_requested = True
                return True, "Cancellation requested."
            if task.status == "queued":
                task.status = "cancelled"
                self._purge_from_queue(task_id)
                return True, "Task removed from queue."
            return False, f"Task is already {task.status}."

    def pause_task(self, task_id: str):
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False, "Task not found."
            if task.status != "running":
                return False, "Only running tasks can be paused."
            task.is_paused = True
            return True, "Pause requested."

    def resume_task(self, task_id: str):
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False, "Task not found."
            if not task.is_paused:
                return False, "Task is not paused."
            task.is_paused = False
            return True, "Resumed."

    def retry_chapter(self, task_id: str, chapter_index: int):
        """Delete the chapter file and queue a regen. Works on any non-running state too."""
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False, "Task not found."
            if chapter_index < 0 or chapter_index >= len(task.sub_tasks):
                return False, "Chapter index out of range."
            sub = task.sub_tasks[chapter_index]
            try:
                if os.path.exists(sub["file_path"]):
                    os.remove(sub["file_path"])
            except OSError as e:
                return False, f"Could not remove file: {e}"
            # Add to retry queue; the worker checks this on every iteration.
            if chapter_index not in task.retry_queue:
                task.retry_queue.append(chapter_index)
            return True, "Chapter queued for retry."

    def regenerate_chapter(self, task_id: str, chapter_index: int, new_title: Optional[str] = None):
        """
        Like retry_chapter, but optionally also renames the section_title
        (so the file path and downstream references use the new name).
        """
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False, "Task not found."
            if chapter_index < 0 or chapter_index >= len(task.sub_tasks):
                return False, "Chapter index out of range."
            sub = task.sub_tasks[chapter_index]
            if new_title and new_title.strip():
                # Compute the new filename following the same pattern.
                safe = sanitize_filename(new_title.strip())
                if task.outline_type == "novel":
                    new_filename = f"第{chapter_index+1:03d}章-{safe}.md"
                else:
                    new_filename = safe + ".md"
                # Remove the old file and reset the sub-task entry.
                try:
                    if os.path.exists(sub["file_path"]):
                        os.remove(sub["file_path"])
                except OSError:
                    pass
                sub["file_path"] = os.path.join(os.path.dirname(sub["file_path"]), new_filename)
                sub["section_title"] = new_title.strip()
            else:
                try:
                    if os.path.exists(sub["file_path"]):
                        os.remove(sub["file_path"])
                except OSError as e:
                    return False, f"Could not remove file: {e}"
            if chapter_index not in task.retry_queue:
                task.retry_queue.append(chapter_index)
            return True, "Chapter queued for regeneration."

    def update_outline(self, task_id: str, new_outline: str):
        with self._lock:
            task = self._tasks.get(task_id)
            if not task:
                return False, "Task not found."
            added = task.replace_outline(new_outline)
            return True, f"Outline updated; {added} new chapter(s) queued."

    def _purge_from_queue(self, task_id: str) -> None:
        remaining = []
        while not self.task_queue.empty():
            try:
                item = self.task_queue.get_nowait()
                if item.id != task_id:
                    remaining.append(item)
            except queue.Empty:
                break
        for item in remaining:
            self.task_queue.put(item)

    def get_tasks_status(self) -> list:
        with self._lock:
            items = []
            if self.current_task:
                items.append(self._status_dict(self.current_task))
            for t in list(self.task_queue.queue):
                items.append(self._status_dict(t))
            for t in self._tasks.values():
                if t.status in ("completed", "cancelled", "failed") and not any(i["id"] == t.id for i in items):
                    items.append(self._status_dict(t))
            return items

    def get_task(self, task_id: str) -> Optional[Task]:
        with self._lock:
            return self._tasks.get(task_id)

    @staticmethod
    def _status_dict(t: Task) -> dict:
        return {
            "id": t.id,
            "topic": t.topic,
            "status": t.status,
            "outline_type": t.outline_type,
            "template_id": t.template_id,
            "completed_chapters": t.completed_chapters,
            "total_chapters": t.total_chapters,
            "current_chapter_title": t.current_chapter_title,
            "is_paused": t.is_paused,
            "is_cancellation_requested": t.is_cancellation_requested,
            "retry_queue": list(t.retry_queue),
            "error_message": t.error_message,
            "created_at": t.created_at,
        }

    # ---- core loop ----

    def worker(self) -> None:
        log.info("Worker thread started.")
        while self.is_running:
            try:
                task: Task = self.task_queue.get(timeout=1)
            except queue.Empty:
                continue
            with self._lock:
                # If the user already cancelled while the task was queued,
                # honor that and don't start it.
                if task.status == "cancelled":
                    log.info("Skipping cancelled task before start: %s", task.id)
                    self.task_queue.task_done()
                    continue
                self.current_task = task
                self.current_task.status = "running"
            self.bus.publish_global(
                "task:started", task_id=task.id, topic=task.topic, total=task.total_chapters
            )
            log.info("--- Starting task: %r (ID: %s) ---", task.topic, task.id)
            try:
                self._execute_task(task)
            except Exception as e:  # last-resort safety net
                log.exception("Task %s crashed: %s", task.id, e)
                task.status = "failed"
                task.error_message = str(e)
                self.bus.publish_global("task:failed", task_id=task.id, error=str(e))

            with self._lock:
                self._tasks[task.id] = task
                self.current_task = None
                completed = [t for t in self._tasks.values() if t.status == "completed"]
                if len(completed) > self._max_retained_completed:
                    for old in completed[: -self._max_retained_completed]:
                        self._tasks.pop(old.id, None)
            self.task_queue.task_done()
        log.info("Worker thread has stopped.")

    def _execute_task(self, task: Task) -> None:
        try:
            self._execute_task_inner(task)
        except Exception as e:
            # Guarantee a meaningful state even if a bug slipped through.
            if task.status not in ("cancelled", "completed", "failed"):
                task.status = "failed"
                task.error_message = str(e) or e.__class__.__name__
                log.exception("Unhandled error in task %s: %s", task.id, e)
                self.bus.publish_global("task:failed", task_id=task.id, error=task.error_message)

    def _execute_task_inner(self, task: Task) -> None:
        # Watchdog: if the LLM hasn't produced anything for STALL_TIMEOUT
        # seconds, assume the connection died and fail the chapter.
        from ..config import STALL_TIMEOUT_SECONDS
        STALL_TIMEOUT = STALL_TIMEOUT_SECONDS
        task._last_activity = time.time()
        # Periodic stall check on the main loop:
        # If we haven't even started a chapter in STALL_TIMEOUT seconds,
        # something is wrong upstream. We don't kill the LLM mid-flight
        # (we can't), but we mark the chapter failed on the next loop turn.
        # ---- prep mind library (novels only) ----
        mind_library: list = []
        mind_library_path = None
        if task.outline_type == "novel":
            mind_library_dir = os.path.join(task.base_dir, MIND_LIBRARY_DIR_NAME)
            os.makedirs(mind_library_dir, exist_ok=True)
            mind_library_path = os.path.join(mind_library_dir, MIND_LIBRARY_FILE_NAME)
            if os.path.exists(mind_library_path):
                with open(mind_library_path, "r", encoding="utf-8") as f:
                    mind_library = json.load(f)

        all_summaries: list = []
        last_distant_arc_for: int = -1
        distant_arc: str = ""

        for index, sub_task in enumerate(task.sub_tasks):
            # ---- honor control flags ----
            if task.is_cancellation_requested:
                task.status = "cancelled"
                self.bus.publish_global("task:cancelled", task_id=task.id)
                log.info("Task %r cancelled by user.", task.topic)
                break

            # Soft pause: spin-wait with a small sleep until resumed.
            while task.is_paused and not task.is_cancellation_requested and self.is_running:
                log.info("Task %r paused, waiting…", task.topic)
                self.bus.publish_global("task:paused", task_id=task.id)
                time.sleep(1)
            if task.is_cancellation_requested:
                task.status = "cancelled"
                self.bus.publish_global("task:cancelled", task_id=task.id)
                break
            if not self.is_running:
                break

            # Watchdog: if the last LLM call was too long ago, the upstream
            # is probably dead. Bail out so the user can requeue.
            if getattr(task, "_last_activity", None):
                idle = time.time() - task._last_activity
                if idle > STALL_TIMEOUT:
                    log.error("Task %r stalled for %.0fs, giving up", task.topic, idle)
                    task.status = "failed"
                    task.error_message = f"生成停滞超过 {int(STALL_TIMEOUT/60)} 分钟，疑似上游连接断开"
                    self.bus.publish_global("task:failed", task_id=task.id, error=task.error_message)
                    break

            os.makedirs(os.path.dirname(sub_task["file_path"]), exist_ok=True)

            # ---- resume / skip ----
            is_retry = index in task.retry_queue
            if os.path.exists(sub_task["file_path"]) and not is_retry:
                log.info("[Skip] file exists: %s", sub_task["file_path"])
                if task.outline_type == "novel":
                    # Reuse the cached summary from the mind library if we
                    # have one; otherwise fall back to a fresh summarization.
                    summary = None
                    if index < len(mind_library) and mind_library[index].get("summary"):
                        summary = mind_library[index]["summary"]
                    if summary is None:
                        with open(sub_task["file_path"], "r", encoding="utf-8") as f:
                            previous_content = f.read()
                        summary = self._safe_summarize(previous_content, task.id)
                    if len(all_summaries) <= index:
                        all_summaries.append(summary)
                task.completed_chapters = max(task.completed_chapters, index + 1)
                self.bus.publish_global(
                    "chapter:skipped", task_id=task.id, index=index,
                    title=sub_task["section_title"]
                )
                continue

            # Clear retry flag.
            if is_retry:
                task.retry_queue.remove(index)

            task.current_chapter_title = sub_task["section_title"]
            self.bus.publish_global(
                "chapter:started", task_id=task.id, index=index,
                title=sub_task["section_title"],
                total=task.total_chapters, completed=task.completed_chapters,
            )

            # ---- build context (novel only) ----
            chapter_plan_obj = None
            recent_summaries = ""
            worldview_context = ""

            if task.outline_type == "novel":
                worldview_path = os.path.join(
                    task.base_dir, WORLDVIEW_DIR_NAME, WORLDVIEW_FILE_NAME
                )
                if os.path.exists(worldview_path):
                    with open(worldview_path, "r", encoding="utf-8") as f:
                        worldview_context = f.read()

                if index >= len(mind_library):
                    prev_summary = (
                        all_summaries[-1] if all_summaries else "这是小说的第一章。"
                    )
                    try:
                        new_script = self.generator.generate_chapter_script(
                            worldview_context, prev_summary, sub_task["section_title"]
                        )
                    except ChapterScriptError as e:
                        log.error("Script gen failed for %r: %s", sub_task["section_title"], e)
                        self.bus.publish_global(
                            "chapter:failed", task_id=task.id, index=index,
                            title=sub_task["section_title"], error=str(e),
                        )
                        self._write_failure_marker(sub_task, str(e))
                        continue
                    mind_library.append(new_script)
                    if mind_library_path:
                        atomic_write_text(mind_library_path, json.dumps(mind_library, ensure_ascii=False, indent=2))
                    chapter_plan_obj = new_script
                else:
                    chapter_plan_obj = mind_library[index]

                if (
                    len(all_summaries) > RECENT_SUMMARY_WINDOW
                    and last_distant_arc_for != len(all_summaries) - RECENT_SUMMARY_WINDOW
                ):
                    cutoff = len(all_summaries) - RECENT_SUMMARY_WINDOW
                    if cutoff > 0:
                        try:
                            distant_arc = self.generator.compress_arc(all_summaries[:cutoff])
                            last_distant_arc_for = cutoff
                        except LLMError as e:
                            log.warning("Arc compression failed: %s", e)
                            distant_arc = ""
                            last_distant_arc_for = cutoff

                tail = all_summaries[-RECENT_SUMMARY_WINDOW:]
                recent_summaries = "\n".join(
                    f"第{index - len(tail) + i + 1}章：{s}"
                    for i, s in enumerate(tail)
                ) or "这是小说的第一章。"

            # ---- generate (streaming) ----
            try:
                content, final_summary = self._generate_chapter_streaming(
                    task, sub_task, chapter_plan_obj,
                    recent_summaries, distant_arc, worldview_context,
                )
            except LLMError as e:
                log.error("Generation failed for %r: %s", sub_task["section_title"], e)
                self.bus.publish_global(
                    "chapter:failed", task_id=task.id, index=index,
                    title=sub_task["section_title"], error=str(e),
                )
                self._write_failure_marker(sub_task, str(e))
                continue

            atomic_write_text(sub_task["file_path"], content)
            log.info("[Saved] %s", sub_task["file_path"])
            self.bus.publish_global(
                "chapter:done", task_id=task.id, index=index,
                title=sub_task["section_title"],
            )

            if task.outline_type == "novel" and "内容生成失败" not in content:
                # Worldview deltas
                worldview_path = os.path.join(
                    task.base_dir, WORLDVIEW_DIR_NAME, WORLDVIEW_FILE_NAME
                )
                if os.path.exists(worldview_path):
                    with open(worldview_path, "r", encoding="utf-8") as f:
                        existing_worldview = f.read()
                    try:
                        updates = self.generator.extract_worldview_updates(
                            existing_worldview, content, sub_task["section_title"]
                        )
                        if updates and updates.strip():
                            with open(worldview_path, "a", encoding="utf-8") as f:
                                f.write(
                                    f"\n\n---\n\n### 《{sub_task['section_title']}》章节更新\n\n{updates}"
                                )
                            log.info("Appended worldview updates.")
                    except LLMError as e:
                        log.warning("Worldview update extraction failed: %s", e)

                if mind_library and mind_library_path and index < len(mind_library):
                    # Stash the summary in the mind library so we don't have
                    # to re-summarize on resume.
                    mind_library[index]["status"] = "completed"
                    mind_library[index]["summary"] = final_summary
                    atomic_write_text(
                        mind_library_path, json.dumps(mind_library, ensure_ascii=False, indent=2)
                    )

                if len(all_summaries) <= index:
                    all_summaries.append(final_summary)
                else:
                    all_summaries[index] = final_summary

            task.completed_chapters = index + 1
            # Bump the watchdog so we don't give up on a task that is
            # happily progressing chapter by chapter.
            task._last_activity = time.time()
            self.bus.publish_global(
                "chapter:progress", task_id=task.id,
                completed=task.completed_chapters, total=task.total_chapters,
            )
            time.sleep(0.5)  # softer pacing

        if task.status not in ("cancelled", "failed"):
            task.status = "completed"
            self.bus.publish_global("task:done", task_id=task.id)
        log.info("--- Task %r %s ---", task.topic, task.status)

    # ---- chapter generation w/ streaming ----

    def _generate_chapter_streaming(
        self, task, sub_task, chapter_plan_obj, recent_summaries, distant_arc, worldview_context,
    ):
        """
        Run the generator and stream chunks to the bus as they arrive.
        Returns (full_content, summary).
        """
        prompt = self.generator.build_chapter_prompt(
            task=task,
            sub_task=sub_task,
            chapter_plan_obj=chapter_plan_obj or {},
            recent_summaries=recent_summaries,
            distant_arc=distant_arc,
            worldview_context=worldview_context,
        )

        # Scale max_tokens with the requested word_count. 1 Chinese char ≈ 1.5
        # tokens for safety, so word_count * 1.6 + 512 (prompt overhead).
        target_words = sub_task.get("word_count") or task.get("word_count") or 2500
        max_tokens = min(int(target_words * 1.6) + 512, 8192)

        # Stream the generation; publish each chunk to the bus.
        buf: list = []
        usage = None
        # Periodic cancellation check — we can't abort an in-flight HTTP stream,
        # but we can stop writing the result and propagate up so the next chapter
        # doesn't get generated.
        cancel_check_every = 64
        tokens_since_check = 0
        for ev in self.generator.llm.chat_stream(prompt, max_tokens=max_tokens):
            if ev["type"] == "token":
                buf.append(ev["text"])
                tokens_since_check += 1
                self.bus.publish({
                    "kind": "chapter:token",
                    "task_id": task["id"],
                    "index": sub_task["index"],
                    "text": ev["text"],
                })
                if tokens_since_check >= cancel_check_every:
                    tokens_since_check = 0
                    if task.get("is_cancellation_requested") or task.get("is_paused"):
                        log.info("Aborting stream for %r due to control flag", sub_task["section_title"])
                        break
            elif ev["type"] == "usage":
                usage = ev["usage"]

        content = "".join(buf)
        if usage and self.generator.llm.token_tracker:
            self.generator.llm.token_tracker.update(
                int(usage.get("prompt_tokens", 0)),
                int(usage.get("completion_tokens", 0)),
            )

        if task["outline_type"] == "novel":
            full = f"# {task['topic']}\n\n## {sub_task['section_title']}\n\n{content}"
        else:
            full = content

        # Summarize for downstream context (non-streaming; it's quick).
        summary = self._safe_summarize(full, task["id"])
        return full, summary

    def _safe_summarize(self, text: str, task_id: str) -> str:
        try:
            return self.generator.summarize_chapter(text)
        except LLMError as e:
            log.warning("Summarization failed (task %s): %s", task_id, e)
            return text[:200].replace("\n", " ") + "..."

    def _write_failure_marker(self, sub_task, error: str) -> None:
        marker = (
            f"# {sub_task['topic']}\n\n## {sub_task['section_title']}\n\n"
            f"*内容生成失败：{error}*"
        )
        try:
            atomic_write_text(sub_task["file_path"], marker)
        except OSError as e:
            log.error("Could not write failure marker: %s", e)
