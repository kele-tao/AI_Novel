"""Pydantic schemas for story-bible extraction (REQ-ENG-01)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

ENTITY_TYPES = ("character", "location", "item", "org", "rule", "concept")
IMPORTANCE = ("major", "minor")
FORESHADOW_STATUS = ("planted", "reinforced", "paid_off", "abandoned", "reserved")


class EntityInput(BaseModel):
    entity_type: str = "character"
    name: str
    aliases: list[str] = Field(default_factory=list)
    summary: str = ""
    attributes: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    importance: str = "major"

    @field_validator("name")
    @classmethod
    def _name_not_empty(cls, value: str) -> str:
        value = (value or "").strip()
        if not value:
            raise ValueError("实体名称不能为空")
        return value

    @field_validator("entity_type")
    @classmethod
    def _known_type(cls, value: str) -> str:
        return value if value in ENTITY_TYPES else "concept"

    @field_validator("importance")
    @classmethod
    def _known_importance(cls, value: str) -> str:
        return value if value in IMPORTANCE else "major"


class StateInput(BaseModel):
    entity_name: str
    state: dict[str, Any] = Field(default_factory=dict)
    delta: dict[str, Any] = Field(default_factory=dict)
    note: str = ""


class RelationInput(BaseModel):
    from_entity: str = Field(alias="from")
    to_entity: str = Field(alias="to")
    relation_type: str = "related"
    description: str = ""
    status: str = "active"

    model_config = {"populate_by_name": True}


class TimelineInput(BaseModel):
    title: str
    story_time: str = ""
    description: str = ""
    location: str = ""
    participants: list[str] = Field(default_factory=list)
    importance: str = "major"


class ForeshadowInput(BaseModel):
    code: str
    title: str
    description: str = ""
    status: str = "planted"
    plant_chapter_seq: int | None = None
    planned_payoff_chapter_seq: int | None = None
    importance: str = "major"

    @field_validator("status")
    @classmethod
    def _known_status(cls, value: str) -> str:
        return value if value in FORESHADOW_STATUS else "planted"


class BibleExtraction(BaseModel):
    """Structured result of post-chapter bible extraction."""

    entities: list[EntityInput] = Field(default_factory=list)
    states: list[StateInput] = Field(default_factory=list)
    relations: list[RelationInput] = Field(default_factory=list)
    timeline: list[TimelineInput] = Field(default_factory=list)
    foreshadows: list[ForeshadowInput] = Field(default_factory=list)


BibleEntityInput = EntityInput


@dataclass
class EntityRef:
    id: int | None
    name: str
    entity_type: str
    summary: str = ""
    aliases: list[str] = field(default_factory=list)
    importance: str = "major"
    attributes: dict[str, Any] = field(default_factory=dict)
    last_seen_chapter_seq: int | None = None


@dataclass
class BibleSlice:
    """A budgeted, relevance-filtered view of the bible for one chapter."""

    entities: list[EntityRef] = field(default_factory=list)
    relations: list[dict] = field(default_factory=list)
    timeline: list[dict] = field(default_factory=list)
    foreshadows: list[dict] = field(default_factory=list)
    world_rules: list[dict] = field(default_factory=list)
    dropped: list[dict] = field(default_factory=list)
    token_estimate: int = 0
    stats: dict = field(default_factory=dict)

    def is_empty(self) -> bool:
        return not (self.entities or self.relations or self.timeline or self.foreshadows or self.world_rules)
