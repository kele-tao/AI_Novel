"""Model profiles, routing table, capability probe."""
from __future__ import annotations

import os

from sqlalchemy import select

from ..domain.errors import ErrorCode, NotFoundError, ValidationError
from ..infrastructure.llm.gateway import PURPOSES, DEFAULT_CAPABILITIES
from ..models import ModelProfile, ModelRoute
from .common import api_route, body, db, gateway, listed, ok


def _profile_view(profile: ModelProfile) -> dict:
    return {
        "id": profile.id, "name": profile.name, "provider_kind": profile.provider_kind,
        "base_url": profile.base_url, "model": profile.model,
        "secret_ref": profile.secret_ref,
        "has_secret": bool(profile.secret_ref),
        "capabilities": profile.capabilities or {},
        "default_params": profile.default_params or {},
        "price_prompt_per_1k": profile.price_prompt_per_1k,
        "price_completion_per_1k": profile.price_completion_per_1k,
        "currency": profile.currency, "enabled": profile.enabled,
        "priority": profile.priority, "last_probe": profile.last_probe,
    }


@api_route("/model-profiles", ["GET"])
def list_profiles():
    with db().session() as session:
        gateway().ensure_seed(session)
        rows = list(session.execute(select(ModelProfile).order_by(ModelProfile.priority)).scalars())
        return listed([_profile_view(p) for p in rows])


@api_route("/model-profiles", ["POST"])
def create_profile():
    payload = body()
    if not payload.get("name") or not payload.get("model"):
        raise ValidationError("必须提供 name 与 model")
    with db().session() as session:
        profile = ModelProfile(
            name=payload["name"],
            provider_kind=payload.get("provider_kind") or "openai_compatible",
            base_url=payload.get("base_url") or "",
            model=payload["model"],
            secret_ref=payload.get("secret_ref") or "",
            capabilities=payload.get("capabilities") or dict(DEFAULT_CAPABILITIES),
            default_params=payload.get("default_params") or {},
            price_prompt_per_1k=float(payload.get("price_prompt_per_1k") or 0),
            price_completion_per_1k=float(payload.get("price_completion_per_1k") or 0),
            currency=payload.get("currency") or "CNY",
            enabled=bool(payload.get("enabled", True)),
            priority=int(payload.get("priority") or 100),
        )
        session.add(profile)
        session.flush()
        return ok(_profile_view(profile), 201)


@api_route("/model-profiles/<int:profile_id>", ["PATCH"])
def update_profile(profile_id):
    payload = body()
    with db().session() as session:
        profile = session.get(ModelProfile, profile_id)
        if profile is None:
            raise NotFoundError("模型档案不存在", code=ErrorCode.MODEL_UNAVAILABLE)
        for field in ("name", "provider_kind", "base_url", "model", "secret_ref",
                      "currency"):
            if payload.get(field) is not None:
                setattr(profile, field, payload[field])
        for field in ("price_prompt_per_1k", "price_completion_per_1k"):
            if payload.get(field) is not None:
                setattr(profile, field, float(payload[field]))
        for field in ("capabilities", "default_params"):
            if isinstance(payload.get(field), dict):
                merged = dict(getattr(profile, field) or {})
                merged.update(payload[field])
                setattr(profile, field, merged)
        for field in ("enabled", "priority"):
            if payload.get(field) is not None:
                setattr(profile, field, payload[field])
        return ok(_profile_view(profile))


@api_route("/model-profiles/<int:profile_id>", ["DELETE"])
def delete_profile(profile_id):
    with db().session() as session:
        profile = session.get(ModelProfile, profile_id)
        if profile is None:
            raise NotFoundError("模型档案不存在", code=ErrorCode.MODEL_UNAVAILABLE)
        routes = list(session.execute(select(ModelRoute).where(
            ModelRoute.profile_id == profile_id)).scalars())
        if routes:
            raise ValidationError("该档案仍被路由引用，请先调整路由表")
        session.delete(profile)
    return ok(None, 204)


@api_route("/model-profiles/<int:profile_id>/probe", ["POST"])
def probe_profile(profile_id):
    with db().session() as session:
        profile = session.get(ModelProfile, profile_id)
        if profile is None:
            raise NotFoundError("模型档案不存在", code=ErrorCode.MODEL_UNAVAILABLE)
        ok_flag, detail = True, {}
        if profile.provider_kind == "mock":
            detail = {"capabilities": profile.capabilities, "latency_ms": 3,
                      "message": "本地模拟模型始终可用"}
        else:
            from ..infrastructure.llm.providers import PROVIDERS
            factory = PROVIDERS.get(profile.provider_kind)
            if factory is None:
                ok_flag, detail = False, {"message": "未知 provider_kind"}
            else:
                provider = factory(gateway().to_provider_profile(profile))
                import time as _time
                started = _time.perf_counter()
                try:
                    provider.complete([{"role": "user", "content": "ping"}],
                                      max_tokens=8, temperature=0, timeout=20)
                    detail = {"latency_ms": int((_time.perf_counter() - started) * 1000),
                              "message": "探测成功"}
                except Exception as exc:
                    ok_flag = False
                    detail = {"message": str(exc)[:300]}
        profile.last_probe = {"ok": ok_flag, **detail}
        return ok({"profile_id": profile.id, "ok": ok_flag, **detail})


@api_route("/model-routes", ["GET"])
def list_routes():
    with db().session() as session:
        gateway().ensure_seed(session)
        rows = list(session.execute(
            select(ModelRoute).order_by(ModelRoute.purpose, ModelRoute.rank)).scalars())
        profiles = {p.id: p for p in session.execute(select(ModelProfile)).scalars()}
        return listed([{"id": r.id, "purpose": r.purpose, "profile_id": r.profile_id,
                        "profile_name": profiles[r.profile_id].name if r.profile_id in profiles else "",
                        "rank": r.rank, "enabled": r.enabled} for r in rows])


@api_route("/model-routes", ["PUT"])
def save_routes():
    payload = body()
    routes = payload.get("routes")
    if not isinstance(routes, list):
        raise ValidationError("routes 必须是数组")
    with db().session() as session:
        session.query(ModelRoute).delete()
        for index, item in enumerate(routes):
            purpose = item.get("purpose")
            if purpose not in PURPOSES:
                raise ValidationError("不支持的用途：" + str(purpose))
            session.add(ModelRoute(purpose=purpose, profile_id=int(item["profile_id"]),
                                   rank=int(item.get("rank") or index),
                                   enabled=bool(item.get("enabled", True))))
        return ok({"saved": len(routes)})
