"""Review output schema (strict — validated, never regex-scraped)."""
from __future__ import annotations

from pydantic import BaseModel, Field


class ReviewScores(BaseModel):
    consistency: int = 90
    style: int = 90
    pacing: int = 88
    character_voice: int = 90


class ReviewIssueItem(BaseModel):
    category: str = "consistency"
    severity: str = "minor"
    description: str = ""
    quote: str = ""
    suggestion: str = ""
    foreshadow_codes: list[str] = Field(default_factory=list)


class ReviewResult(BaseModel):
    scores: ReviewScores = Field(default_factory=ReviewScores)
    summary: str = ""
    issues: list[ReviewIssueItem] = Field(default_factory=list)
