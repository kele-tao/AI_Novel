"""Usage & cost reporting (REQ-OPS-03)."""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta

from sqlalchemy import func, select

from ..models import LLMCallLog, UsageDaily


class UsageService:
    def __init__(self, session):
        self.session = session

    def summary(self, *, project_id: int | None = None, days: int = 30,
                group_by: str = "purpose") -> dict:
        since = date.today() - timedelta(days=max(days, 1))
        stmt = select(UsageDaily).where(UsageDaily.day >= since)
        if project_id:
            stmt = stmt.where(UsageDaily.project_id == project_id)
        rows = list(self.session.execute(stmt).scalars())
        total_prompt = sum(int(r.prompt_tokens or 0) for r in rows)
        total_completion = sum(int(r.completion_tokens or 0) for r in rows)
        total_cost = round(sum(float(r.cost_amount or 0) for r in rows), 6)
        buckets: dict = {}
        for row in rows:
            key = str(getattr(row, group_by if group_by in ("purpose", "project_id", "day") else "purpose"))
            slot = buckets.setdefault(key, {"key": key, "prompt_tokens": 0,
                                            "completion_tokens": 0, "calls": 0,
                                            "cost": 0.0})
            slot["prompt_tokens"] += int(row.prompt_tokens or 0)
            slot["completion_tokens"] += int(row.completion_tokens or 0)
            slot["calls"] += int(row.calls or 0)
            slot["cost"] = round(slot["cost"] + float(row.cost_amount or 0), 6)
        return {
            "since": since.isoformat(),
            "total_prompt_tokens": total_prompt,
            "total_completion_tokens": total_completion,
            "total_tokens": total_prompt + total_completion,
            "total_calls": sum(int(r.calls or 0) for r in rows),
            "total_cost": total_cost,
            "currency": (rows[0].currency if rows else "CNY") or "CNY",
            "buckets": sorted(buckets.values(), key=lambda b: -b["cost"]),
        }

    def recent_calls(self, limit: int = 50) -> list[dict]:
        rows = self.session.execute(
            select(LLMCallLog).order_by(LLMCallLog.id.desc()).limit(limit)).scalars()
        return [{
            "id": r.id, "purpose": r.purpose, "model": r.model,
            "prompt_tokens": r.prompt_tokens, "completion_tokens": r.completion_tokens,
            "latency_ms": r.latency_ms, "status": r.status, "error_code": r.error_code,
            "cost": float(r.cost_amount or 0),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        } for r in rows]

    def export_csv(self, *, project_id: int | None = None) -> str:
        stmt = select(UsageDaily).order_by(UsageDaily.day)
        if project_id:
            stmt = stmt.where(UsageDaily.project_id == project_id)
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["day", "project_id", "purpose", "prompt_tokens",
                         "completion_tokens", "calls", "cost", "currency"])
        for row in self.session.execute(stmt).scalars():
            writer.writerow([row.day, row.project_id, row.purpose, row.prompt_tokens,
                             row.completion_tokens, row.calls, row.cost_amount, row.currency])
        return buffer.getvalue()
