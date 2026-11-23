from .mock import MockProvider
from .openai_compatible import OpenAICompatibleProvider
from .anthropic_messages import AnthropicMessagesProvider

PROVIDERS = {
    MockProvider.kind: MockProvider,
    OpenAICompatibleProvider.kind: OpenAICompatibleProvider,
    AnthropicMessagesProvider.kind: AnthropicMessagesProvider,
}

__all__ = ["MockProvider", "OpenAICompatibleProvider", "AnthropicMessagesProvider", "PROVIDERS"]
