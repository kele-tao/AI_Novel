"""OpenAI-compatible Chat Completions provider (the default for most vendors)."""
from __future__ import annotations

import json
import logging
from typing import Iterator

import requests

from ...llm.errors import LLMProviderError, LLMRateLimitError, LLMUnavailableError
from .base import BaseProvider

log = logging.getLogger(__name__)


class OpenAICompatibleProvider(BaseProvider):
    kind = "openai_compatible"

    def _endpoint(self) -> str:
        base = (self.profile.base_url or "").rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return base + "/chat/completions"

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.profile.api_key:
            headers["Authorization"] = "Bearer " + self.profile.api_key
        return headers

    def _payload(self, messages, *, max_tokens, temperature, json_mode, stream) -> dict:
        payload = {
            "model": self.profile.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": stream,
        }
        caps = self.profile.capabilities or {}
        if stream:
            payload["stream_options"] = {"include_usage": True}
        if json_mode:
            if caps.get("json_schema") and self.profile.default_params.get("json_schema_payload"):
                payload["response_format"] = self.profile.default_params["json_schema_payload"]
            else:
                payload["response_format"] = {"type": "json_object"}
        payload.update({k: v for k, v in (self.profile.default_params or {}).items()
                        if k in ("top_p", "presence_penalty", "frequency_penalty", "seed")})
        return payload

    def _post(self, messages, *, max_tokens, temperature, json_mode, stream, timeout):
        return requests.post(
            self._endpoint(),
            headers=self._headers(),
            json=self._payload(messages, max_tokens=max_tokens, temperature=temperature,
                               json_mode=json_mode, stream=stream),
            timeout=timeout,
            stream=stream,
        )

    @staticmethod
    def _raise_for_status(response) -> None:
        if response.status_code < 400:
            return
        body = ""
        try:
            body = response.text[:400]
        except Exception:  # pragma: no cover - defensive
            pass
        if response.status_code == 429:
            raise LLMRateLimitError("上游模型限流（429）：" + body)
        if response.status_code in (401, 403):
            raise LLMUnavailableError("模型认证失败（" + str(response.status_code) + "）：" + body)
        if response.status_code >= 500:
            raise LLMUnavailableError("模型服务不可用（" + str(response.status_code) + "）：" + body)
        raise LLMProviderError("模型调用失败（" + str(response.status_code) + "）：" + body)

    def complete(self, messages, *, max_tokens, temperature, json_mode=False, timeout=None):
        try:
            response = self._post(messages, max_tokens=max_tokens, temperature=temperature,
                                  json_mode=json_mode, stream=False, timeout=timeout)
        except requests.exceptions.Timeout as exc:
            raise LLMProviderError("模型请求超时：" + str(exc)) from exc
        except requests.exceptions.RequestException as exc:
            raise LLMProviderError("模型请求失败：" + str(exc)) from exc
        self._raise_for_status(response)
        try:
            data = response.json()
        except ValueError as exc:
            raise LLMProviderError("模型返回非 JSON：" + response.text[:200]) from exc
        choices = data.get("choices") or []
        if not choices:
            raise LLMProviderError("模型返回缺少 choices：" + json.dumps(data, ensure_ascii=False)[:300])
        message = choices[0].get("message") or {}
        text = message.get("content") or ""
        usage = data.get("usage") or {}
        usage.setdefault("estimated", not bool(usage))
        return text, usage

    def stream(self, messages, *, max_tokens, temperature, json_mode=False, timeout=None) -> Iterator[str]:
        try:
            response = self._post(messages, max_tokens=max_tokens, temperature=temperature,
                                  json_mode=json_mode, stream=True, timeout=timeout)
        except requests.exceptions.RequestException as exc:
            raise LLMProviderError("模型流式请求失败：" + str(exc)) from exc
        self._raise_for_status(response)
        for raw in response.iter_lines(decode_unicode=True):
            if not raw:
                continue
            line = raw.strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            for choice in obj.get("choices") or []:
                delta = choice.get("delta") or {}
                chunk = delta.get("content")
                if chunk:
                    yield chunk
