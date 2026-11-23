"""
Unified error catalogue.

Every failure that can reach the API layer is an AppError carrying a stable
error code (see ai-docs/后端设计/API_Contract §1.4).  Fixed prose never hides
the underlying cause: `message` is composed from the real reason.
"""
from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    VALIDATION_INVALID = "VALIDATION_INVALID"
    VALIDATION_REVISION_CONFLICT = "VALIDATION_REVISION_CONFLICT"
    VERSION_CONFLICT = "VERSION_CONFLICT"
    PROJECT_NOT_FOUND = "PROJECT_NOT_FOUND"
    CHAPTER_NOT_FOUND = "CHAPTER_NOT_FOUND"
    NODE_NOT_FOUND = "NODE_NOT_FOUND"
    ENTITY_NOT_FOUND = "ENTITY_NOT_FOUND"
    TASK_NOT_FOUND = "TASK_NOT_FOUND"
    REVIEW_NOT_FOUND = "REVIEW_NOT_FOUND"
    VERSION_NOT_FOUND = "VERSION_NOT_FOUND"
    TASK_PROJECT_BUSY = "TASK_PROJECT_BUSY"
    TASK_NOT_RETRYABLE = "TASK_NOT_RETRYABLE"
    PLAN_INCOMPLETE = "PLAN_INCOMPLETE"
    BIBLE_NOT_READY = "BIBLE_NOT_READY"
    BIBLE_PATCH_CONFLICT = "BIBLE_PATCH_CONFLICT"
    BIBLE_ENTITY_CONFLICT = "BIBLE_ENTITY_CONFLICT"
    CONTEXT_OVERFLOW = "CONTEXT_OVERFLOW"
    LLM_SCHEMA_INVALID = "LLM_SCHEMA_INVALID"
    LLM_NO_CANDIDATE = "LLM_NO_CANDIDATE"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
    LLM_RATE_LIMIT = "LLM_RATE_LIMIT"
    LLM_UPSTREAM = "LLM_UPSTREAM"
    IMPORT_SOURCE_INVALID = "IMPORT_SOURCE_INVALID"
    EXPORT_NOT_READY = "EXPORT_NOT_READY"
    RATE_LIMITED = "RATE_LIMITED"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"


_HTTP_STATUS = {
    ErrorCode.VALIDATION_INVALID: 400,
    ErrorCode.VALIDATION_REVISION_CONFLICT: 409,
    ErrorCode.VERSION_CONFLICT: 409,
    ErrorCode.PROJECT_NOT_FOUND: 404,
    ErrorCode.CHAPTER_NOT_FOUND: 404,
    ErrorCode.NODE_NOT_FOUND: 404,
    ErrorCode.ENTITY_NOT_FOUND: 404,
    ErrorCode.TASK_NOT_FOUND: 404,
    ErrorCode.REVIEW_NOT_FOUND: 404,
    ErrorCode.VERSION_NOT_FOUND: 404,
    ErrorCode.TASK_PROJECT_BUSY: 409,
    ErrorCode.TASK_NOT_RETRYABLE: 409,
    ErrorCode.PLAN_INCOMPLETE: 400,
    ErrorCode.BIBLE_NOT_READY: 400,
    ErrorCode.BIBLE_PATCH_CONFLICT: 409,
    ErrorCode.BIBLE_ENTITY_CONFLICT: 409,
    ErrorCode.CONTEXT_OVERFLOW: 400,
    ErrorCode.LLM_SCHEMA_INVALID: 502,
    ErrorCode.LLM_NO_CANDIDATE: 503,
    ErrorCode.MODEL_UNAVAILABLE: 503,
    ErrorCode.LLM_RATE_LIMIT: 429,
    ErrorCode.LLM_UPSTREAM: 502,
    ErrorCode.IMPORT_SOURCE_INVALID: 400,
    ErrorCode.EXPORT_NOT_READY: 409,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.INTERNAL_ERROR: 500,
    ErrorCode.NOT_IMPLEMENTED: 501,
}


class AppError(Exception):
    """Base class for all expected failures."""

    code: ErrorCode = ErrorCode.INTERNAL_ERROR
    http_status: int = 500

    def __init__(self, message: str, *, code: ErrorCode | None = None,
                 status: int | None = None, details: dict[str, Any] | None = None):
        super().__init__(message)
        if code is not None:
            self.code = code
        self.message = message
        self.details = details or {}
        self.http_status = status if status is not None else _HTTP_STATUS.get(self.code, 500)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code.value, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return {"error": payload}

    def __str__(self) -> str:  # pragma: no cover - trivially covered
        return f"[{self.code.value}] {self.message}"


class NotFoundError(AppError):
    code = ErrorCode.PROJECT_NOT_FOUND


class ValidationError(AppError):
    code = ErrorCode.VALIDATION_INVALID


class ConflictError(AppError):
    code = ErrorCode.VERSION_CONFLICT


class LLMError(AppError):
    code = ErrorCode.LLM_UPSTREAM


class SchemaError(AppError):
    code = ErrorCode.LLM_SCHEMA_INVALID


class TaskError(AppError):
    code = ErrorCode.TASK_NOT_RETRYABLE
