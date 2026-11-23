"""LLM transport / protocol level errors (mapped to error codes at the edge)."""
from __future__ import annotations

from ...domain.errors import ErrorCode, LLMError, SchemaError


class LLMProviderError(LLMError):
    code = ErrorCode.LLM_UPSTREAM


class LLMRateLimitError(LLMError):
    code = ErrorCode.LLM_RATE_LIMIT


class LLMUnavailableError(LLMError):
    code = ErrorCode.MODEL_UNAVAILABLE


class LLMSchemaError(SchemaError):
    code = ErrorCode.LLM_SCHEMA_INVALID
