"""
Structured output parsing — no regex guessing.

Strategy (ai-docs REQ-ENG-04):
  1. ask providers for native JSON mode / json_schema when the profile declares it;
  2. if the payload still carries prose, repair it in a *strict, bounded* way:
     strip a single ``` fence, then balanced-brace scan from the first
     opening brace — never a greedy regex that swallows the whole response;
  3. validate with pydantic; on failure retry with the validation error echoed
     back to the model, then fall back to a caller-supplied degraded path.
"""
from __future__ import annotations

import json
import logging
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from .errors import LLMSchemaError

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

_FENCE = "```"


def _strip_fence(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith(_FENCE):
        lines = stripped.splitlines()
        if lines:
            lines = lines[1:]
        while lines and lines[-1].strip().startswith(_FENCE[:3]):
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return stripped


def _balanced_object(text: str) -> "str | None":
    """Return the first balanced {...} / [...] block, respecting string escapes."""
    start = None
    opener = ""
    for idx, ch in enumerate(text):
        if ch in "{[":
            start = idx
            opener = ch
            break
    if start is None:
        return None
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return text[start:idx + 1]
    return None


def parse_json_object(raw: str) -> dict[str, Any]:
    """Best-effort, bounded extraction of a JSON object from model output."""
    if raw is None:
        raise LLMSchemaError("模型返回为空，无法解析结构化结果")
    text = _strip_fence(str(raw))
    if not text:
        raise LLMSchemaError("模型返回为空，无法解析结构化结果")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        block = _balanced_object(text)
        if block is None:
            raise LLMSchemaError("模型输出不含 JSON 对象，前 80 字符：" + repr(text[:80]))
        try:
            value = json.loads(block)
        except json.JSONDecodeError as exc:
            raise LLMSchemaError("JSON 解析失败：" + str(exc)) from exc
    if isinstance(value, list):
        value = {"items": value}
    if not isinstance(value, dict):
        raise LLMSchemaError("期望 JSON 对象，实际得到 " + type(value).__name__)
    return value


class StructuredParser:
    """Validate model output into a pydantic model with a bounded repair pass."""

    def __init__(self, gateway=None):
        self.gateway = gateway

    def parse(self, text: str, response_model: type[T]) -> T:
        payload = parse_json_object(text)
        return self._validate(payload, response_model)

    @staticmethod
    def _validate(payload: dict[str, Any], response_model: type[T]) -> T:
        try:
            return response_model.model_validate(payload)
        except ValidationError as exc:
            parts = []
            for err in exc.errors()[:5]:
                loc = ".".join(str(x) for x in err.get("loc", ()))
                parts.append(loc + ": " + str(err.get("msg", "")))
            raise LLMSchemaError(
                "结构化输出校验失败：" + "; ".join(parts),
                details={"errors": exc.errors()[:10]},
            ) from exc

    def parse_with_retry(self, *, invoke, response_model: type[T],
                         repair_hint: str = "", attempts: int = 2) -> T:
        """
        invoke(suffix) -> raw model text.  First call is plain; later calls echo
        the concrete validation error so the model can self-correct.
        """
        last = None
        for attempt in range(attempts):
            suffix = ""
            if attempt > 0:
                suffix = (
                    "\n\n上一次输出未通过 schema 校验："
                    + (last.message if last else "")
                    + ("\n补充约束：" + repair_hint if repair_hint else "")
                    + "\n请只输出符合 schema 的 JSON 对象，不要任何解释。"
                )
            raw = invoke(suffix)
            try:
                return self.parse(raw, response_model)
            except LLMSchemaError as exc:
                last = exc
                log.warning("structured parse attempt %d/%d failed: %s",
                            attempt + 1, attempts, exc.message)
        raise last or LLMSchemaError("结构化输出失败")
