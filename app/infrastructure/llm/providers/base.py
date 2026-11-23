"""Provider protocol: one method, two shapes (buffered + streaming)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator


@dataclass
class ProviderProfile:
    """Resolved model profile handed to a provider (secrets already resolved)."""

    id: int
    name: str
    provider_kind: str
    base_url: str
    model: str
    api_key: str = ""
    capabilities: dict = field(default_factory=dict)
    default_params: dict = field(default_factory=dict)
    price_prompt_per_1k: float = 0.0
    price_completion_per_1k: float = 0.0
    currency: str = "CNY"


class BaseProvider:
    kind = "base"

    def __init__(self, profile: ProviderProfile):
        self.profile = profile

    def complete(self, messages: list[dict], *, max_tokens: int, temperature: float,
                 json_mode: bool = False, timeout: int | None = None) -> tuple[str, dict]:
        raise NotImplementedError

    def stream(self, messages: list[dict], *, max_tokens: int, temperature: float,
               json_mode: bool = False, timeout: int | None = None) -> Iterator[str]:
        text, usage = self.complete(messages, max_tokens=max_tokens, temperature=temperature,
                                    json_mode=json_mode, timeout=timeout)
        yield text
