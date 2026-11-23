"""Story bible: entities, states, relations, timeline, foreshadow ledger, patches."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, JSONType, TimestampMixin


class BibleEntity(Base, TimestampMixin):
    __tablename__ = "bible_entity"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(24), nullable=False)  # character/location/item/org/rule/concept
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    aliases: Mapped[list | None] = mapped_column(JSONType)
    summary: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[dict | None] = mapped_column(JSONType)
    tags: Mapped[list | None] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    importance: Mapped[str] = mapped_column(String(8), default="major", nullable=False)
    first_chapter_seq: Mapped[int | None] = mapped_column(Integer)
    last_seen_chapter_seq: Mapped[int | None] = mapped_column(Integer)
    locked_fields: Mapped[list | None] = mapped_column(JSONType)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)


class BibleEntityState(Base, TimestampMixin):
    __tablename__ = "bible_entity_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_id: Mapped[int] = mapped_column(ForeignKey("bible_entity.id"), nullable=False, index=True)
    chapter_id: Mapped[int | None] = mapped_column(Integer)
    chapter_seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    version_id: Mapped[int | None] = mapped_column(Integer)
    state: Mapped[dict | None] = mapped_column(JSONType)
    delta: Mapped[dict | None] = mapped_column(JSONType)
    note: Mapped[str | None] = mapped_column(Text)
    source_patch_id: Mapped[int | None] = mapped_column(Integer)


class BibleRelation(Base, TimestampMixin):
    __tablename__ = "bible_relation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False, index=True)
    from_entity_id: Mapped[int] = mapped_column(ForeignKey("bible_entity.id"), nullable=False, index=True)
    to_entity_id: Mapped[int] = mapped_column(ForeignKey("bible_entity.id"), nullable=False, index=True)
    relation_type: Mapped[str] = mapped_column(String(48), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    since_chapter_seq: Mapped[int | None] = mapped_column(Integer)
    until_chapter_seq: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    source_patch_id: Mapped[int | None] = mapped_column(Integer)


class BibleTimelineEvent(Base, TimestampMixin):
    __tablename__ = "bible_timeline_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False, index=True)
    chapter_id: Mapped[int | None] = mapped_column(Integer)
    chapter_seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    story_time: Mapped[str | None] = mapped_column(String(120))
    story_time_sort: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    location_entity_id: Mapped[int | None] = mapped_column(Integer)
    participants: Mapped[list | None] = mapped_column(JSONType)
    importance: Mapped[str] = mapped_column(String(8), default="major", nullable=False)
    source_patch_id: Mapped[int | None] = mapped_column(Integer)


class BibleForeshadow(Base, TimestampMixin):
    __tablename__ = "bible_foreshadow"
    __table_args__ = (UniqueConstraint("project_id", "code", name="uk_foreshadow_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    plant_chapter_seq: Mapped[int | None] = mapped_column(Integer)
    planned_payoff_chapter_seq: Mapped[int | None] = mapped_column(Integer)
    actual_payoff_chapter_seq: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), default="planted", nullable=False)
    importance: Mapped[str] = mapped_column(String(8), default="major", nullable=False)
    entity_ids: Mapped[list | None] = mapped_column(JSONType)
    notes: Mapped[str | None] = mapped_column(Text)
    source_patch_id: Mapped[int | None] = mapped_column(Integer)


class BiblePatch(Base, TimestampMixin):
    """Structured diff proposed by post-generation extraction, pending human/db apply."""

    __tablename__ = "bible_patch"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False, index=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapter.id"), nullable=False)
    version_id: Mapped[int | None] = mapped_column(Integer)
    task_id: Mapped[int | None] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSONType, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False, index=True)
    conflict_detail: Mapped[dict | None] = mapped_column(JSONType)
    applied_revision: Mapped[int | None] = mapped_column(Integer)
    model_profile_id: Mapped[int | None] = mapped_column(Integer)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime)
