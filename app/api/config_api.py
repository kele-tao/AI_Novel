"""Public configuration, rewrite preview and legacy compatibility shims."""
from __future__ import annotations

from ..config import NOVEL_TEMPLATES, TOPIC_SEEDS, settings
from ..domain.errors import ValidationError
from .common import api_route, body, db, gateway, ok


@api_route("/config", ["GET"])
def public_config():
    with db().session() as session:
        from ..infrastructure.llm.gateway import PURPOSES
        return ok({
            "app_name": settings.app_name,
            "version": settings.version,
            "mode": settings.mode,
            "mock_mode": settings.mock_mode,
            "currency": "CNY",
            "topic_seeds": TOPIC_SEEDS,
            "novel_templates": NOVEL_TEMPLATES,
            "purposes": list(PURPOSES),
            "defaults": {
                "word_count": settings.default_word_count,
                "chapters": settings.default_chapters,
                "context_budget": settings.context_budget_tokens,
            },
            "features": {
                "story_bible": True, "layered_planning": True,
                "versioning": True, "review": True, "import_legacy": True,
                "share": True, "usage": True,
            },
        })


@api_route("/rewrite/preview", ["POST"])
def rewrite_preview():
    payload = body()
    text = (payload.get("text") or "").strip()
    instruction = (payload.get("instruction") or "").strip()
    if not text or not instruction:
        raise ValidationError("需要同时提供 text 与 instruction")
    from ..prompts import registry
    with db().session() as session:
        response = gateway().generate(
            purpose="rewrite", system=registry.SYSTEM_WRITER,
            prompt=registry.render(registry.REWRITE_TEMPLATE, instruction=instruction,
                                   bible_slice="（预览模式，不注入圣经）", text=text[:8000]),
            max_tokens=2000, temperature=0.7, prompt_template_id="rewrite_preview",
            context={"kind": "rewrite", "instruction": instruction, "text": text[:4000]},
            session=session,
        )
    return ok({"text": response.text, "latency_ms": response.latency_ms})
