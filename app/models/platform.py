"""Platform & configuration tables: tenant, model profile, model route, share link."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, JSONType, TimestampMixin


class Tenant(Base, TimestampMixin):
    __tablename__ = "tenant"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), default="private", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)


class ModelProfile(Base, TimestampMixin):
    """One provider + model pairing.  Secrets are referenced, never stored in clear."""

    __tablename__ = "model_profile"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_kind: Mapped[str] = mapped_column(String(32), default="openai_compatible", nullable=False)
    base_url: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    model: Mapped[str] = mapped_column(String(128), default="mock", nullable=False)
    secret_ref: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    capabilities: Mapped[dict | None] = mapped_column(JSONType)
    default_params: Mapped[dict | None] = mapped_column(JSONType)
    price_prompt_per_1k: Mapped[float | None] = mapped_column(Float, default=0.0)
    price_completion_per_1k: Mapped[float | None] = mapped_column(Float, default=0.0)
    currency: Mapped[str] = mapped_column(String(8), default="CNY")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    last_probe: Mapped[dict | None] = mapped_column(JSONType)


class ModelRoute(Base, TimestampMixin):
    """Ordered fallback chain per purpose (plan / write / review / summary / embed)."""

    __tablename__ = "model_route"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(Integer, default=1)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    profile_id: Mapped[int] = mapped_column(ForeignKey("model_profile.id"), nullable=False)
    rank: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ShareLink(Base, TimestampMixin):
    __tablename__ = "share_link"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False)
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
    view_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ExportArtifact(Base, TimestampMixin):
    """Exported package produced by an export task (downloaded, never stored in the library)."""

    __tablename__ = "export_artifact"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("novel_project.id"), nullable=False)
    task_id: Mapped[int | None] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    path: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="ready", nullable=False)
