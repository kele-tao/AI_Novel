"""
Thin OpenAI-compatible LLM client.

* Non-streaming chat() with retries + exponential backoff.
* Streaming chat_stream() yields text chunks as they arrive — the "指挥台"
  view feeds this back to the browser over SSE.
"""
import json
import logging
import time
from typing import Iterator, Optional

import requests

from ..config import DEFAULT_MAX_TOKENS, DEFAULT_TEMPERATURE, LLM_HTTP_TIMEOUT, TLS_VERIFY
from ..exceptions import LLMRequestError, LLMResponseError

log = logging.getLogger(__name__)


class LLMClient:
    def __init__(
        self,
        api_url: str,
        headers: dict,
        model_id: str,
        token_tracker=None,
        max_retries: int = 3,
        backoff_base: float = 2.0,
        http_timeout: int = LLM_HTTP_TIMEOUT,
        verify_tls: bool = TLS_VERIFY,
    ):
        self.api_url = api_url
        self.headers = headers
        self.model_id = model_id
        self.token_tracker = token_tracker
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.http_timeout = http_timeout
        self.verify_tls = verify_tls

    # ---- non-streaming -------------------------------------------------

    def chat(
        self,
        prompt: str,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        temperature: float = DEFAULT_TEMPERATURE,
        system: str = "You are a creative and intelligent assistant.",
    ) -> str:
        """One-shot call. Returns the full assistant text."""
        chunks: list = []
        usage = None
        for ev in self.chat_stream(prompt, max_tokens=max_tokens, temperature=temperature, system=system):
            if ev["type"] == "token":
                chunks.append(ev["text"])
            elif ev["type"] == "usage":
                usage = ev["usage"]
        if usage and self.token_tracker:
            self.token_tracker.update(
                int(usage.get("prompt_tokens", 0)),
                int(usage.get("completion_tokens", 0)),
            )
        return "".join(chunks)

    # ---- streaming -----------------------------------------------------

    def chat_stream(
        self,
        prompt: str,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        temperature: float = DEFAULT_TEMPERATURE,
        system: str = "You are a creative and intelligent assistant.",
    ) -> Iterator[dict]:
        """
        Yield event dicts:
          {"type": "token", "text": "..."}
          {"type": "usage", "usage": {...}}      # final event from the server
        Raises LLMRequestError / LLMResponseError on failure.
        """
        payload = {
            "model": self.model_id,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }

        last_error: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                # `stream=True` lets us read the response as it arrives.
                with requests.post(
                    self.api_url,
                    headers=self.headers,
                    json=payload,
                    timeout=self.http_timeout,
                    stream=True,
                    verify=self.verify_tls,
                ) as response:
                    response.raise_for_status()
                    for event in self._parse_sse(response):
                        yield event
                return
            except requests.exceptions.RequestException as e:
                last_error = e
                if attempt < self.max_retries:
                    sleep_s = self.backoff_base ** (attempt - 1)
                    log.warning("LLM stream failed (attempt %d/%d): %s. Retrying in %.1fs", attempt, self.max_retries, e, sleep_s)
                    time.sleep(sleep_s)
            except (KeyError, ValueError) as e:
                raise LLMResponseError(f"Failed to parse LLM stream: {e}") from e

        raise LLMRequestError(f"LLM stream failed after {self.max_retries} attempts: {last_error}")

    @staticmethod
    def _parse_sse(response) -> Iterator[dict]:
        """
        Parse an OpenAI-compatible SSE stream.
        Lines start with 'data: '. The terminal chunk has 'data: [DONE]'.
        Some chunks have only the usage block (no choices).
        """
        for raw_line in response.iter_lines(decode_unicode=True):
            if not raw_line:
                continue
            line = raw_line.strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                # Not JSON — skip; don't crash the whole stream.
                log.debug("Non-JSON SSE chunk: %r", data[:200])
                continue
            choices = obj.get("choices") or []
            if choices:
                delta = choices[0].get("delta") or {}
                chunk_text = delta.get("content")
                if chunk_text:
                    yield {"type": "token", "text": chunk_text}
            usage = obj.get("usage")
            if usage:
                yield {"type": "usage", "usage": usage}
