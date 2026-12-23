"""Project + volume + chapter lifecycle (M10)."""
from __future__ import annotations

import logging
import re

from sqlalchemy import select

from ..config import settings
from ..domain.errors import ConflictError, ErrorCode, ValidationError
from ..models import Chapter, ChapterVersion, NovelProject, Volume
from ..models.base import now_utc
from ..utils import sanitize_filename

log = logging.getLogger(__name__)

STATUS_ORDER = ["draft", "planning", "writing", "reviewing", "done"]


def slugify(title: str) -> str:
    base = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", (title or "").strip()).strip("-")
    return (base or "novel")[:120]


def _unique_slug(session, slug: str) -> str:
    existing = {row for (row,) in session.execute(select(NovelProject.slug)).all()}
    if slug not in existing:
        return slug
    for index in range(2, 1000):
        candidate = slug + "-" + str(index)
        if candidate not in existing:
            return candidate
    raise ValidationError("无法生成唯一作品标识")


class ProjectService:
    def __init__(self, session):
        self.session = session

    # ------------------------------------------------------------ create
    def create(self, payload: dict) -> NovelProject:
        title = (payload.get("title") or "").strip()
        topic = (payload.get("topic") or "").strip()
        if not title:
            title = sanitize_filename(topic, 60) if topic else "未命名作品"
        if len(title) > 200:
            raise ValidationError("作品标题不能超过 200 字符")
        kind = payload.get("kind") or "novel"
        if kind not in ("novel", "course"):
            raise ValidationError("kind 只能是 novel 或 course")
        project = NovelProject(
            tenant_id=int(payload.get("tenant_id") or 1),
            kind=kind,
            title=title,
            topic=topic or None,
            slug=_unique_slug(self.session, slugify(title)),
            synopsis=payload.get("synopsis"),
            genre=payload.get("genre"),
            template_id=payload.get("template_id"),
            status="draft",
            target_words=_int_or_none(payload.get("target_words")),
            target_chapters=_int_or_none(payload.get("target_chapters")) or settings.default_chapters,
            bible_state="empty",
            bible_revision=0,
            settings={"mock": settings.mock_mode},
        )
        self.session.add(project)
        self.session.flush()
        log.info("project created id=%s title=%r", project.id, project.title)
        return project

    # ------------------------------------------------------------ update
    def update(self, project: NovelProject, payload: dict) -> NovelProject:
        expected = payload.get("expected_revision")
        if expected is not None and int(expected) != int(project.revision):
            raise ConflictError("作品已被其他操作更新",
                                code=ErrorCode.VALIDATION_REVISION_CONFLICT,
                                details={"expected_revision": expected,
                                         "current_revision": project.revision})
        for field in ("title", "synopsis", "genre", "topic", "status", "template_id"):
            if field in payload and payload[field] is not None:
                setattr(project, field, payload[field])
        for field in ("target_words", "target_chapters"):
            if field in payload and payload[field] is not None:
                setattr(project, field, _int_or_none(payload[field]))
        if isinstance(payload.get("settings"), dict):
            merged = dict(project.settings or {})
            merged.update(payload["settings"])
            project.settings = merged
        project.revision = int(project.revision or 1) + 1
        project.updated_at = now_utc()
        return project

    def soft_delete(self, project: NovelProject) -> None:
        project.deleted_at = now_utc()
        project.status = "deleted"

    # -------------------------------------------------------------- tree
    def tree(self, project: NovelProject) -> dict:
        volumes = list(self.session.execute(
            select(Volume).where(Volume.project_id == project.id).order_by(Volume.seq)
        ).scalars())
        chapters = list(self.session.execute(
            select(Chapter).where(Chapter.project_id == project.id,
                                  Chapter.deleted_at.is_(None)).order_by(Chapter.seq)
        ).scalars())
        version_ids = [c.current_version_id for c in chapters if c.current_version_id]
        versions = {}
        if version_ids:
            for row in self.session.execute(
                select(ChapterVersion).where(ChapterVersion.id.in_(version_ids))
            ).scalars():
                versions[row.id] = row
        by_volume: dict = {v.id: [] for v in volumes}
        for chapter in chapters:
            version = versions.get(chapter.current_version_id)
            item = {
                "id": chapter.id, "seq": chapter.seq, "title": chapter.title,
                "status": chapter.status, "revision": chapter.revision,
                "volume_id": chapter.volume_id,
                "word_count": version.word_count if version else 0,
                "has_content": bool(version and version.content_md),
                "current_version_id": chapter.current_version_id,
                "stale_reason": chapter.stale_reason,
                "last_error_code": chapter.last_error_code,
                "target_words": chapter.target_words,
            }
            by_volume.setdefault(chapter.volume_id or 0, []).append(item)
        return {
            "project": project_view(project),
            "volumes": [
                {"id": v.id, "seq": v.seq, "title": v.title, "status": v.status,
                 "revision": v.revision, "intent": v.intent, "arc": v.arc,
                 "climax": v.climax, "chapters": by_volume.get(v.id, [])}
                for v in volumes
            ],
            "orphan_chapters": by_volume.get(0, []),
            "total_chapters": len(chapters),
            "written_chapters": sum(1 for c in chapters if c.status in ("ready", "reviewed")),
            "total_words": sum((versions.get(c.current_version_id).word_count
                                if versions.get(c.current_version_id) else 0) for c in chapters),
        }

    # ---------------------------------------------------------- chapters
    def add_chapter(self, project: NovelProject, *, title: str, volume_id=None,
                    target_words=None) -> Chapter:
        max_seq = 0
        for (seq,) in self.session.execute(
            select(Chapter.seq).where(Chapter.project_id == project.id)
        ).all():
            max_seq = max(max_seq, int(seq or 0))
        chapter = Chapter(project_id=project.id, volume_id=volume_id, seq=max_seq + 1,
                          title=(title or ("第" + str(max_seq + 1) + "章"))[:200],
                          status="planned",
                          target_words=target_words or project.target_words or settings.default_word_count)
        self.session.add(chapter)
        self.session.flush()
        # 给已完成的作品新增章节后，进度不再是 100%，状态回到「写作中」
        from ..domain.generation.versioning import sync_project_progress
        sync_project_progress(self.session, project.id)
        return chapter

    def add_volume(self, project: NovelProject, *, title: str, **fields) -> Volume:
        max_seq = 0
        for (seq,) in self.session.execute(
            select(Volume.seq).where(Volume.project_id == project.id)
        ).all():
            max_seq = max(max_seq, int(seq or 0))
        volume = Volume(project_id=project.id, seq=max_seq + 1, title=title, **fields)
        self.session.add(volume)
        self.session.flush()
        return volume


def project_view(project: NovelProject) -> dict:
    return {
        "id": project.id, "kind": project.kind, "title": project.title,
        "topic": project.topic, "slug": project.slug, "synopsis": project.synopsis,
        "genre": project.genre, "status": project.status, "template_id": project.template_id,
        "target_words": project.target_words, "target_chapters": project.target_chapters,
        "bible_state": project.bible_state, "bible_revision": project.bible_revision,
        "revision": project.revision, "settings": project.settings or {},
        "created_at": project.created_at.isoformat() if project.created_at else None,
        "updated_at": project.updated_at.isoformat() if project.updated_at else None,
        "import_source_rel": project.import_source_rel,
    }


def _int_or_none(value):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValidationError("需要整数值，收到 " + repr(value))
