"""Review read models (issues, scores, per-paragraph anchors)."""
from __future__ import annotations

from sqlalchemy import select

from ..models import ReviewIssue, ReviewRun


class ReviewService:
    def __init__(self, session):
        self.session = session

    def detail(self, review: ReviewRun) -> dict:
        issues = list(self.session.execute(
            select(ReviewIssue).where(ReviewIssue.review_id == review.id)).scalars())
        return {
            "id": review.id, "chapter_id": review.chapter_id, "version_id": review.version_id,
            "kind": review.kind, "status": review.status, "scores": review.scores or {},
            "summary": review.summary, "bible_revision": review.bible_revision,
            "issue_count": len(issues),
            "open_issues": sum(1 for i in issues if i.status == "open"),
            "created_at": review.created_at.isoformat() if review.created_at else None,
        }

    def issues(self, review: ReviewRun, *, severity: str | None = None,
               category: str | None = None) -> dict:
        stmt = select(ReviewIssue).where(ReviewIssue.review_id == review.id)
        if severity:
            stmt = stmt.where(ReviewIssue.severity == severity)
        if category:
            stmt = stmt.where(ReviewIssue.category == category)
        rows = list(self.session.execute(stmt.order_by(ReviewIssue.id)).scalars())
        return {"items": [{
            "id": r.id, "category": r.category, "severity": r.severity,
            "description": r.description, "quote": r.quote, "suggestion": r.suggestion,
            "status": r.status, "foreshadow_codes": r.foreshadow_codes or [],
            "char_start": r.char_start, "char_end": r.char_end,
        } for r in rows], "total": len(rows)}
