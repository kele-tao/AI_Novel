"""Generation artefacts: chapter versions, segments, reviews, summaries."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, JSONType, TimestampMixin


class ChapterVersion(Base, TimestampMixin):
    __tablename__ = "chapter_version"
    __table_args__ = (UniqueConstraint("chapter_id", "version_no", name="uk_version_no"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapter.id"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    content_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    word_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source: Mapped[str] = mapped_column(String(16), default="generated", nullable=False)
    parent_version_id: Mapped[int | None] = mapped_column(Integer)
    restored_from_version_id: Mapped[int | None] = mapped_column(Integer)
    generation_task_id: Mapped[int | None] = mapped_column(Integer)
    model_profile_id: Mapped[int | None] = mapped_column(Integer)
    plan_digest: Mapped[str | None] = mapped_column(String(64))
    bible_revision: Mapped[int | None] = mapped_column(Integer)
    rewrite_scope: Mapped[dict | None] = mapped_column(JSONType)
    review_summary: Mapped[dict | None] = mapped_column(JSONType)
    dedupe_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime)


class ChapterSegment(Base, TimestampMixin):
    __tablename__ = "chapter_segment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapter.id"), nullable=False, index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("chapter_version.id"), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), default="paragraph", nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    token_estimate: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    entity_ids: Mapped[list | None] = mapped_column(JSONType)


class ReviewRun(Base, TimestampMixin):
    __tablename__ = "review_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapter.id"), nullable=False, index=True)
    version_id: Mapped[int | None] = mapped_column(Integer)
    task_id: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16), default="consistency", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="running", nullable=False)
    scores: Mapped[dict | None] = mapped_column(JSONType)
    summary: Mapped[str | None] = mapped_column(Text)
    model_profile_id: Mapped[int | None] = mapped_column(Integer)
    bible_revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class ReviewIssue(Base, TimestampMixin):
    __tablename__ = "review_issue"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[int] = mapped_column(ForeignKey("review_run.id"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(24), default="consistency", nullable=False)
    severity: Mapped[str] = mapped_column(String(8), default="minor", nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    quote: Mapped[str | None] = mapped_column(Text)
    segment_id: Mapped[int | None] = mapped_column(Integer)
    char_start: Mapped[int | None] = mapped_column(Integer)
    char_end: Mapped[int | None] = mapped_column(Integer)
    suggestion: Mapped[str | None] = mapped_column(Text)
    entity_ids: Mapped[list | None] = mapped_column(JSONType)
    foreshadow_codes: Mapped[list | None] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)
    resolved_version_id: Mapped[int | None] = mapped_column(Integer)


class StorySummary(Base, TimestampMixin):
    __tablename__ = "story_summary"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False, index=True)
    level: Mapped[str] = mapped_column(String(16), default="chapter", nullable=False)
    chapter_id: Mapped[int | None] = mapped_column(Integer)
    from_seq: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    to_seq: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    version_id: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    token_estimate: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    model_profile_id: Mapped[int | None] = mapped_column(Integer)
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime)
