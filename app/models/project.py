"""Project structure: novel project, volume, chapter."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, JSONType, TimestampMixin


class NovelProject(Base, TimestampMixin):
    __tablename__ = "novel_project"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), default="novel", nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    topic: Mapped[str | None] = mapped_column(String(500))
    slug: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    synopsis: Mapped[str | None] = mapped_column(Text)
    genre: Mapped[str | None] = mapped_column(String(64))
    template_id: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    target_words: Mapped[int | None] = mapped_column(Integer)
    target_chapters: Mapped[int | None] = mapped_column(Integer)
    bible_state: Mapped[str] = mapped_column(String(16), default="empty", nullable=False)
    bible_revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    import_batch_id: Mapped[int | None] = mapped_column(Integer)
    import_source_rel: Mapped[str | None] = mapped_column(String(512), unique=True)
    settings: Mapped[dict | None] = mapped_column(JSONType)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)


class Volume(Base, TimestampMixin):
    __tablename__ = "volume"
    __table_args__ = (UniqueConstraint("project_id", "seq", name="uk_volume_seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    intent: Mapped[str | None] = mapped_column(Text)
    synopsis: Mapped[str | None] = mapped_column(Text)
    arc: Mapped[str | None] = mapped_column(Text)
    climax: Mapped[str | None] = mapped_column(Text)
    target_chapters: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class Chapter(Base, TimestampMixin):
    __tablename__ = "chapter"
    __table_args__ = (UniqueConstraint("project_id", "seq", name="uk_chapter_seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False, index=True)
    volume_id: Mapped[int | None] = mapped_column(ForeignKey("volume.id"))
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="planned", nullable=False)
    target_words: Mapped[int | None] = mapped_column(Integer)
    plan_node_id: Mapped[int | None] = mapped_column(Integer)
    current_version_id: Mapped[int | None] = mapped_column(Integer)
    plan_book_rev: Mapped[int | None] = mapped_column(Integer)
    plan_volume_rev: Mapped[int | None] = mapped_column(Integer)
    plan_chapter_rev: Mapped[int | None] = mapped_column(Integer)
    stale_reason: Mapped[str | None] = mapped_column(String(16))
    last_error_code: Mapped[str | None] = mapped_column(String(48))
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
