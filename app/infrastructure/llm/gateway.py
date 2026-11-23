"""
Model gateway: profile registry, purpose routing with ordered fallback,
native structured output, streaming, usage accounting and structured logging.

Design rules (ai-docs 设计_模型网关与结构化输出):
  * capabilities are declared on the profile, never inferred from vendor names;
  * a purpose resolves to an ordered profile chain; failure falls through;
  * every call is logged with purpose/profile/model/latency/error_code;
  * secrets are resolved at this boundary only and never logged.

Transaction note: when a caller already holds a write transaction (task worker
steps), it passes `session=` so usage rows are written in the same transaction —
avoiding SQLite writer contention between two connections.
"""
from __future__ import annotations

import logging
import os
import time
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Iterator

from sqlalchemy import select

from ...config import settings
from ...domain.errors import ErrorCode, LLMError
from ...models import ModelProfile, ModelRoute
from ...utils import short_hash
from .errors import LLMProviderError, LLMSchemaError, LLMUnavailableError
from .providers import PROVIDERS
from .providers.base import ProviderProfile
from .usage import record_call

log = logging.getLogger("app.llm")

PURPOSES = ("plan", "write", "review", "summary", "bible", "rewrite")

DEFAULT_CAPABILITIES = {
    "json_mode": True,
    "json_schema": False,
    "max_context": 128000,
    "returns_usage": True,
    "streaming": True,
}


@dataclass
class LLMRequest:
    purpose: str
    messages: list[dict]
    max_tokens: int = 4096
    temperature: float = 0.75
    json_mode: bool = False
    project_id: int | None = None
    task_id: int | None = None
    step_id: int | None = None
    prompt_template_id: str | None = None
    schema_version: str | None = None
    context_stats: dict | None = None
    context: dict = field(default_factory=dict)


@dataclass
class LLMResponse:
    text: str
    usage: dict
    profile_id: int | None
    model: str
    provider_kind: str
    latency_ms: int
    degraded: bool = False


class LLMGateway:
    def __init__(self, db=None):
        self._db = db

    # ------------------------------------------------------------- registry
    @property
    def db(self):
        if self._db is None:
            from ..db import get_db
            return get_db()
        return self._db

    def ensure_seed(self, session) -> None:
        """Guarantee at least one usable profile + route chain exists."""
        existing = session.execute(select(ModelProfile).limit(1)).scalar_one_or_none()
        if existing is not None:
            return
        if settings.mock_mode:
            profiles = [
                ModelProfile(
                    name="本地模拟模型", provider_kind="mock", base_url="", model="mock-novelist",
                    secret_ref="", capabilities=dict(DEFAULT_CAPABILITIES, json_schema=False),
                    default_params={}, enabled=True, priority=10, currency="CNY",
                    price_prompt_per_1k=0.0, price_completion_per_1k=0.0,
                )
            ]
        else:
            profiles = [
                ModelProfile(
                    name="默认模型", provider_kind="openai_compatible",
                    base_url=settings.llm_base_url, model=settings.llm_model,
                    secret_ref="env:AI_NOVEL_API_KEY" if settings.llm_api_key else "",
                    capabilities=dict(DEFAULT_CAPABILITIES),
                    default_params={}, enabled=True, priority=10,
                    currency=os.environ.get("AI_NOVEL_CURRENCY", "CNY"),
                    price_prompt_per_1k=float(os.environ.get("AI_NOVEL_PRICE_PROMPT", "0") or 0),
                    price_completion_per_1k=float(os.environ.get("AI_NOVEL_PRICE_COMPLETION", "0") or 0),
                )
            ]
        session.add_all(profiles)
        session.flush()
        for purpose in PURPOSES:
            for profile in profiles:
                session.add(ModelRoute(purpose=purpose, profile_id=profile.id, rank=0, enabled=True))
        session.flush()
        log.info("seeded model profile(s) and route table")

    @staticmethod
    def resolve_secret(secret_ref: str) -> str:
        ref = (secret_ref or "").strip()
        if not ref:
            return ""
        if ref.startswith("env:"):
            return os.environ.get(ref[4:], "")
        if ref.startswith("literal:"):  # pragma: no cover - discouraged, kept for tests
            return ref[8:]
        return ""

    def chain_for(self, session, purpose: str) -> list[ModelProfile]:
        stmt = (
            select(ModelProfile)
            .join(ModelRoute, ModelRoute.profile_id == ModelProfile.id)
            .where(ModelRoute.purpose == purpose, ModelRoute.enabled.is_(True),
                   ModelProfile.enabled.is_(True))
            .order_by(ModelRoute.rank.asc(), ModelProfile.priority.asc())
        )
        profiles = list(session.execute(stmt).scalars().unique())
        if profiles:
            return profiles
        stmt2 = select(ModelProfile).where(ModelProfile.enabled.is_(True)).order_by(ModelProfile.priority.asc())
        return list(session.execute(stmt2).scalars())

    @staticmethod
    def to_provider_profile(profile: ModelProfile) -> ProviderProfile:
        return ProviderProfile(
            id=profile.id,
            name=profile.name,
            provider_kind=profile.provider_kind,
            base_url=profile.base_url,
            model=profile.model,
            api_key=LLMGateway.resolve_secret(profile.secret_ref),
            capabilities=profile.capabilities or dict(DEFAULT_CAPABILITIES),
            default_params=profile.default_params or {},
            price_prompt_per_1k=float(profile.price_prompt_per_1k or 0),
            price_completion_per_1k=float(profile.price_completion_per_1k or 0),
            currency=profile.currency or "CNY",
        )

    def _build_messages(self, request: LLMRequest) -> list[dict]:
        messages = [dict(m) for m in request.messages]
        if request.context:
            import json
            messages[-1] = {
                "role": messages[-1]["role"],
                "content": messages[-1]["content"] + "\n<<MOCK_CTX:" +
                           json.dumps(request.context, ensure_ascii=False) + ">>",
            }
        return messages

    # ------------------------------------------------------------- invoke
    def invoke(self, request: LLMRequest, session=None) -> LLMResponse:
        if session is not None:
            return self._invoke(session, request)
        with self.db.session() as own:
            return self._invoke(own, request)

    def _invoke(self, session, request: LLMRequest) -> LLMResponse:
        digest = short_hash(str(request.messages) + str(request.purpose))
        errors: list[str] = []
        self.ensure_seed(session)
        chain = self.chain_for(session, request.purpose)
        if not chain:
            raise LLMError("没有可用的模型档案，请先在设置中配置模型",
                           code=ErrorCode.LLM_NO_CANDIDATE)
        messages = self._build_messages(request)
        for profile in chain:
            provider_profile = self.to_provider_profile(profile)
            factory = PROVIDERS.get(profile.provider_kind)
            if factory is None:
                errors.append(profile.name + ": 未知的 provider_kind " + profile.provider_kind)
                continue
            provider = factory(provider_profile)
            started = time.perf_counter()
            try:
                text, usage = provider.complete(
                    messages,
                    max_tokens=request.max_tokens,
                    temperature=request.temperature,
                    json_mode=request.json_mode and provider_profile.capabilities.get("json_mode", True),
                    timeout=settings.llm_timeout,
                )
            except (LLMProviderError, LLMUnavailableError, LLMSchemaError, LLMError) as exc:
                latency = int((time.perf_counter() - started) * 1000)
                errors.append(profile.name + ": " + str(exc))
                code = getattr(exc, "code", ErrorCode.LLM_UPSTREAM)
                log.warning("llm candidate failed", extra={
                    "purpose": request.purpose, "profile_id": profile.id,
                    "model": profile.model, "latency_ms": latency,
                    "error_code": code.value if hasattr(code, "value") else "LLM_UPSTREAM",
                    "project_id": request.project_id, "task_id": request.task_id,
                })
                record_call(session, project_id=request.project_id, task_id=request.task_id,
                            step_id=request.step_id, purpose=request.purpose, profile=profile,
                            usage={}, latency_ms=latency, status="error",
                            error_code=code.value if hasattr(code, "value") else "LLM_UPSTREAM",
                            request_digest=digest)
                continue
            latency = int((time.perf_counter() - started) * 1000)
            record_call(session, project_id=request.project_id, task_id=request.task_id,
                        step_id=request.step_id, purpose=request.purpose, profile=profile,
                        usage=usage, latency_ms=latency,
                        prompt_template_id=request.prompt_template_id,
                        schema_version=request.schema_version,
                        request_digest=digest, response_digest=short_hash(text),
                        context_stats=request.context_stats)
            log.info("llm call ok", extra={
                "purpose": request.purpose, "profile_id": profile.id, "model": profile.model,
                "latency_ms": latency, "prompt_tokens": usage.get("prompt_tokens", 0),
                "completion_tokens": usage.get("completion_tokens", 0),
                "project_id": request.project_id, "task_id": request.task_id,
            })
            return LLMResponse(text=text, usage=usage, profile_id=profile.id,
                               model=profile.model, provider_kind=profile.provider_kind,
                               latency_ms=latency, degraded=bool(errors))
        raise LLMError("全部模型候选均失败：" + " | ".join(errors[:3]),
                       code=ErrorCode.LLM_NO_CANDIDATE, details={"errors": errors})

    def stream(self, request: LLMRequest, session=None) -> Iterator[str]:
        if session is None:
            with self.db.session() as own:
                yield from self._stream(own, request)
            return
        yield from self._stream(session, request)

    def _stream(self, session, request: LLMRequest) -> Iterator[str]:
        self.ensure_seed(session)
        chain = self.chain_for(session, request.purpose)
        if not chain:
            raise LLMError("没有可用的模型档案", code=ErrorCode.LLM_NO_CANDIDATE)
        profile = chain[0]
        provider = PROVIDERS[profile.provider_kind](self.to_provider_profile(profile))
        messages = self._build_messages(request)
        started = time.perf_counter()
        collected: list[str] = []
        for chunk in provider.stream(messages, max_tokens=request.max_tokens,
                                     temperature=request.temperature,
                                     json_mode=request.json_mode,
                                     timeout=settings.llm_timeout):
            collected.append(chunk)
            yield chunk
        latency = int((time.perf_counter() - started) * 1000)
        text = "".join(collected)
        record_call(session, project_id=request.project_id, task_id=request.task_id,
                    step_id=request.step_id, purpose=request.purpose, profile=profile,
                    usage={"prompt_tokens": sum(len(str(m.get("content", ""))) for m in messages) // 3,
                           "completion_tokens": len(text) // 2, "estimated": True},
                    latency_ms=latency, prompt_template_id=request.prompt_template_id,
                    schema_version=request.schema_version)

    # --------------------------------------------------------- convenience
    def generate(self, *, purpose: str, system: str, prompt: str, max_tokens: int = 4096,
                 temperature: float = 0.75, json_mode: bool = False,
                 project_id: int | None = None, task_id: int | None = None,
                 step_id: int | None = None, prompt_template_id: str | None = None,
                 schema_version: str | None = None, context: dict | None = None,
                 context_stats: dict | None = None, session=None) -> LLMResponse:
        return self.invoke(LLMRequest(
            purpose=purpose,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": prompt}],
            max_tokens=max_tokens,
            temperature=temperature,
            json_mode=json_mode,
            project_id=project_id,
            task_id=task_id,
            step_id=step_id,
            prompt_template_id=prompt_template_id,
            schema_version=schema_version,
            context=context or {},
            context_stats=context_stats,
        ), session=session)

    def health(self) -> dict:
        with self.db.session() as session:
            self.ensure_seed(session)
            profiles = list(session.execute(
                select(ModelProfile).where(ModelProfile.enabled.is_(True))).scalars())
            routes = list(session.execute(select(ModelRoute)).scalars())
        return {
            "profiles": len(profiles),
            "routes": len(routes),
            "mock_mode": settings.mock_mode,
            "providers": sorted({p.provider_kind for p in profiles}),
        }
