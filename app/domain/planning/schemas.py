"""Layered plan schemas (REQ-ENG-02): book -> volume -> chapter -> beat."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


class Beat(BaseModel):
    seq: int = 1
    kind: str = "scene"
    summary: str = ""
    goal: str = ""
    entities: list[str] = Field(default_factory=list)
    must_include: list[str] = Field(default_factory=list)


class ChapterPlan(BaseModel):
    title: str = ""
    outline: str = ""
    pov: str = ""
    goal: str = ""
    conflict: str = ""
    turning_point: str = ""
    ending_hook: str = ""
    beats: list[Beat] = Field(default_factory=list)
    foreshadow_plant: list[str] = Field(default_factory=list)
    foreshadow_payoff: list[str] = Field(default_factory=list)
    target_words: int = 2200

    @field_validator("beats")
    @classmethod
    def _fill_seq(cls, beats: list[Beat]) -> list[Beat]:
        for index, beat in enumerate(beats, start=1):
            beat.seq = index
        return beats


class VolumeChapter(BaseModel):
    seq: int
    title: str = ""
    outline: str = ""
    goal: str = ""


class VolumePlan(BaseModel):
    title: str = ""
    intent: str = ""
    arc: str = ""
    climax: str = ""
    chapters: list[VolumeChapter] = Field(default_factory=list)


class VolumeSpec(BaseModel):
    seq: int
    title: str = ""
    intent: str = ""
    arc: str = ""
    climax: str = ""
    target_chapters: int | None = None


class ForeshadowSpec(BaseModel):
    code: str = ""
    title: str = ""
    description: str = ""
    planned_payoff_chapter_seq: int | None = None


class BookStructure(BaseModel):
    act: str = ""
    chapters: str = ""
    goal: str = ""


class BookPlan(BaseModel):
    logline: str = ""
    theme: str = ""
    premise: str = ""
    protagonist_arc: str = ""
    antagonist_arc: str = ""
    structure: list[BookStructure] = Field(default_factory=list)
    volumes: list[VolumeSpec] = Field(default_factory=list)
    foreshadows: list[ForeshadowSpec] = Field(default_factory=list)
    world_rules: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)
