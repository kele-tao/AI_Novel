"""Anthropic Messages API provider (second adapter behind the same protocol)."""
from __future__ import annotations

import json
import logging
from typing import Iterator

import requests

from ...llm.errors import LLMProviderError, LLMRateLimitError, LLMUnavailableError
from .base import BaseProvider

log = logging.getLogger(__name__)


class AnthropicMessagesProvider(BaseProvider):
    kind = "anthropic_messages"

    def _endpoint(self) -> str:
        base = (self.profile.base_url or "https://api.anthropic.com").rstrip("/")
        if base.endswith("/messages"):
            return base
        return base + "/v1/messages"

    def _headers(self) -> dict:
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
        }
        if self.profile.api_key:
            headers["x-api-key"] = self.profile.api_key
        return headers

    @staticmethod
    def _split(messages) -> tuple[str, list[dict]]:
        system_parts, rest = [], []
        for msg in messages:
            if msg.get("role") == "system":
                system_parts.append(str(msg.get("content", "")))
            else:
                rest.append({"role": msg.get("role", "user"), "content": msg.get("content", "")})
        return "\n\n".join(system_parts), rest or [{"role": "user", "content": ""}]

    def _payload(self, messages, *, max_tokens, temperature, json_mode, stream) -> dict:
        system, rest = self._split(messages)
        payload = {
            "model": self.profile.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": rest,
            "stream": stream,
        }
        if system:
            payload["system"] = system
        if json_mode:
            payload["system"] = (system + "\n\n只输出符合 schema 的 JSON 对象。").strip()
        return payload

    def complete(self, messages, *, max_tokens, temperature, json_mode=False, timeout=None):
        try:
            response = requests.post(
                self._endpoint(), headers=self._headers(),
                json=self._payload(messages, max_tokens=max_tokens, temperature=temperature,
                                   json_mode=json_mode, stream=False),
                timeout=timeout,
            )
        except requests.exceptions.RequestException as exc:
            raise LLMProviderError("Anthropic 请求失败：" + str(exc)) from exc
        if response.status_code == 429:
            raise LLMRateLimitError("Anthropic 限流：" + response.text[:300])
        if response.status_code >= 400:
            raise LLMUnavailableError("Anthropic 调用失败（" + str(response.status_code) + "）：" + response.text[:300])
        data = response.json()
        blocks = data.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        usage = data.get("usage") or {}
        normalized = {
            "prompt_tokens": int(usage.get("input_tokens", 0)),
            "completion_tokens": int(usage.get("output_tokens", 0)),
            "estimated": False,
        }
        normalized["total_tokens"] = normalized["prompt_tokens"] + normalized["completion_tokens"]
        return text, normalized

    def stream(self, messages, *, max_tokens, temperature, json_mode=False, timeout=None) -> Iterator[str]:
        text, _ = self.complete(messages, max_tokens=max_tokens, temperature=temperature,
                               json_mode=json_mode, timeout=timeout)
        for idx in range(0, len(text), 32):
            yield text[idx:idx + 32]
