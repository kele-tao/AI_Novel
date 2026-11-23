"""Usage accounting: per-call log + daily rollup (REQ-OPS-03)."""
from __future__ import annotations

import logging
from datetime import date

from sqlalchemy import select

from ...models import LLMCallLog, UsageDaily
from ...models.base import now_utc

log = logging.getLogger(__name__)


def _cost(profile, prompt_tokens: int, completion_tokens: int) -> float:
    if profile is None:
        return 0.0
    p = float(profile.price_prompt_per_1k or 0.0)
    c = float(profile.price_completion_per_1k or 0.0)
    return round(prompt_tokens / 1000 * p + completion_tokens / 1000 * c, 6)


def record_call(session, *, tenant_id: int = 1, project_id: int | None, task_id: int | None,
                step_id: int | None = None, purpose: str, profile, usage: dict,
                latency_ms: int, status: str = "ok", error_code: str | None = None,
                prompt_template_id: str | None = None, schema_version: str | None = None,
                request_digest: str | None = None, response_digest: str | None = None,
                context_stats: dict | None = None) -> LLMCallLog:
    prompt_tokens = int(usage.get("prompt_tokens", 0) or 0)
    completion_tokens = int(usage.get("completion_tokens", 0) or 0)
    cached_tokens = int(usage.get("cached_tokens", 0) or 0)
    cost = _cost(profile, prompt_tokens, completion_tokens)
    row = LLMCallLog(
        tenant_id=tenant_id,
        project_id=project_id,
        task_id=task_id,
        step_id=step_id,
        purpose=purpose,
        profile_id=getattr(profile, "id", None),
        provider_kind=getattr(profile, "provider_kind", "mock"),
        model=getattr(profile, "model", "mock"),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cached_tokens=cached_tokens,
        is_usage_estimated=bool(usage.get("estimated")),
        latency_ms=latency_ms,
        status=status,
        error_code=error_code,
        cost_amount=cost,
        currency=getattr(profile, "currency", "CNY"),
        prompt_template_id=prompt_template_id,
        schema_version=schema_version,
        request_digest=request_digest,
        response_digest=response_digest,
        context_stats=context_stats,
    )
    session.add(row)
    _rollup(session, row)
    return row


def _rollup(session, call: LLMCallLog) -> None:
    key_project = call.project_id or 0
    today = date.today()
    stmt = select(UsageDaily).where(
        UsageDaily.tenant_id == call.tenant_id,
        UsageDaily.project_id == key_project,
        UsageDaily.day == today,
        UsageDaily.purpose == call.purpose,
    )
    row = session.execute(stmt).scalar_one_or_none()
    if row is None:
        row = UsageDaily(tenant_id=call.tenant_id, project_id=key_project, day=today,
                         purpose=call.purpose, currency=call.currency)
        session.add(row)
        session.flush()
    row.prompt_tokens = int(row.prompt_tokens or 0) + int(call.prompt_tokens or 0)
    row.completion_tokens = int(row.completion_tokens or 0) + int(call.completion_tokens or 0)
    row.cached_tokens = int(row.cached_tokens or 0) + int(call.cached_tokens or 0)
    row.calls = int(row.calls or 0) + 1
    row.cost_amount = round(float(row.cost_amount or 0) + float(call.cost_amount or 0), 6)
    row.updated_at = now_utc()
