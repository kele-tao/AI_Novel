"""
Chapter version management (REQ-ENG-06).

Every generation / rewrite / manual save produces an immutable version row and
moves chapter.current_version_id.  Failures never create placeholder content.
"""
from __future__ import annotations

import difflib
import logging

from sqlalchemy import select

from ...models import Chapter, ChapterSegment, ChapterVersion, NovelProject
from ...models.base import now_utc
from ...utils import count_words, estimate_tokens, short_hash

log = logging.getLogger(__name__)

WRITTEN_STATUSES = ("ready", "reviewed")


def sync_project_progress(session, project_id: int) -> str | None:
    """Advance the project status from the chapters actually written.

    Every content commit (generate / rewrite / manual save / restore) goes
    through ``commit_version``, so the aggregate status is refreshed here:
    some chapters written -> ``writing``; all chapters written -> ``done``.
    A chapter added later pulls a finished project back to ``writing``.
    """
    project = session.get(NovelProject, project_id)
    if project is None or project.deleted_at is not None:
        return None
    chapters = list(session.execute(
        select(Chapter).where(Chapter.project_id == project_id,
                              Chapter.deleted_at.is_(None))).scalars())
    if not chapters:
        return project.status
    written = sum(1 for chapter in chapters if chapter.status in WRITTEN_STATUSES)
    if written == 0:
        return project.status
    new_status = "done" if written == len(chapters) else "writing"
    if project.status != new_status:
        log.info("project %s status %s -> %s (%s/%s chapters)",
                 project.id, project.status, new_status, written, len(chapters))
        project.status = new_status
    project.updated_at = now_utc()
    return new_status


def next_version_no(session, chapter_id: int) -> int:
    row = session.execute(
        select(ChapterVersion).where(ChapterVersion.chapter_id == chapter_id)
        .order_by(ChapterVersion.version_no.desc()).limit(1)
    ).scalars().first()
    return (row.version_no + 1) if row else 1


def split_segments(content: str) -> list[dict]:
    """Split markdown prose into paragraph segments with char offsets."""
    segments: list[dict] = []
    cursor = 0
    for raw in (content or "").splitlines(keepends=True):
        stripped = raw.strip()
        if not stripped:
            cursor += len(raw)
            continue
        start = cursor + raw.find(stripped)
        end = start + len(stripped)
        kind = "paragraph"
        if stripped.startswith("#"):
            kind = "heading"
        elif stripped.startswith(">"):
            kind = "quote"
        segments.append({"kind": kind, "text": stripped, "char_start": start,
                         "char_end": end, "token_estimate": estimate_tokens(stripped)})
        cursor += len(raw)
    return segments


def commit_version(session, *, chapter: Chapter, content: str, source: str = "generated",
                   version_no: int | None = None, parent_version_id: int | None = None,
                   restored_from_version_id: int | None = None,
                   generation_task_id: int | None = None, model_profile_id: int | None = None,
                   plan_digest: str | None = None, bible_revision: int | None = None,
                   rewrite_scope: dict | None = None,
                   review_summary: dict | None = None) -> ChapterVersion:
    if content is None or not content.strip():
        raise ValueError("章节正文为空，拒绝创建版本")
    version_no = version_no or next_version_no(session, chapter.id)
    version = ChapterVersion(
        chapter_id=chapter.id,
        version_no=version_no,
        content_md=content,
        word_count=count_words(content),
        char_count=len(content),
        source=source,
        parent_version_id=parent_version_id or chapter.current_version_id,
        restored_from_version_id=restored_from_version_id,
        generation_task_id=generation_task_id,
        model_profile_id=model_profile_id,
        plan_digest=plan_digest,
        bible_revision=bible_revision,
        rewrite_scope=rewrite_scope,
        review_summary=review_summary,
        dedupe_key=short_hash(chapter.id.__str__() + str(version_no) + content),
        committed_at=now_utc(),
    )
    session.add(version)
    session.flush()
    for index, segment in enumerate(split_segments(content), start=1):
        session.add(ChapterSegment(
            chapter_id=chapter.id, version_id=version.id, seq=index,
            kind=segment["kind"], text=segment["text"],
            char_start=segment["char_start"], char_end=segment["char_end"],
            token_estimate=segment["token_estimate"], entity_ids=[],
        ))
    chapter.current_version_id = version.id
    chapter.status = "ready"
    chapter.last_error_code = None
    chapter.updated_at = now_utc()
    sync_project_progress(session, chapter.project_id)
    log.info("chapter %s committed version %s (%s chars)", chapter.id, version.version_no, len(content))
    return version


def restore_version(session, *, chapter: Chapter, version_id: int) -> ChapterVersion:
    target = session.execute(
        select(ChapterVersion).where(ChapterVersion.chapter_id == chapter.id,
                                     ChapterVersion.id == version_id)
    ).scalar_one_or_none()
    if target is None:
        raise ValueError("版本不存在")
    return commit_version(session, chapter=chapter, content=target.content_md,
                          source="restored", restored_from_version_id=target.id,
                          plan_digest=target.plan_digest, bible_revision=target.bible_revision)


def diff_versions(old_text: str, new_text: str, context: int = 2) -> list[dict]:
    """Unified diff rendered as structured hunks for the UI."""
    old_lines = (old_text or "").splitlines()
    new_lines = (new_text or "").splitlines()
    hunks: list[dict] = []
    for line in difflib.unified_diff(old_lines, new_lines, lineterm="", n=context):
        if line.startswith("@@") or line.startswith("---") or line.startswith("+++"):
            if line.startswith("@@"):
                hunks.append({"header": line, "lines": []})
            continue
        if not hunks:
            hunks.append({"header": "", "lines": []})
        kind = "keep"
        if line.startswith("+"):
            kind = "add"
        elif line.startswith("-"):
            kind = "remove"
        hunks[-1]["lines"].append({"kind": kind, "text": line[1:]})
    return hunks
