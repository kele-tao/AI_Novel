"""Layered planning: plan nodes (book / volume / chapter / beat) and change log."""
from __future__ import annotations

from sqlalchemy import ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, JSONType, TimestampMixin


class PlanNode(Base, TimestampMixin):
    __tablename__ = "plan_node"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False, index=True)
    volume_id: Mapped[int | None] = mapped_column(ForeignKey("volume.id"))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("plan_node.id"))
    node_type: Mapped[str] = mapped_column(String(16), nullable=False)  # book/volume/chapter/beat
    seq: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(String(200))
    summary: Mapped[str | None] = mapped_column(Text)
    content: Mapped[dict | None] = mapped_column(JSONType)
    revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)


class PlanChange(Base, TimestampMixin):
    __tablename__ = "plan_change"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False, index=True)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_id: Mapped[int] = mapped_column(Integer, nullable=False)
    from_revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    to_revision: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    changed_fields: Mapped[dict | None] = mapped_column(JSONType)
    impact: Mapped[dict | None] = mapped_column(JSONType)
    action: Mapped[str | None] = mapped_column(String(16))
    task_id: Mapped[int | None] = mapped_column(Integer)
