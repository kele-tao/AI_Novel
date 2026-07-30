"""
Custom exceptions so we don't pass error info around as magic strings.
The old code did `if "API_" in content:` — that's gone now.
"""


class LLMError(Exception):
    """Anything that goes wrong talking to the upstream LLM."""


class LLMRequestError(LLMError):
    """Network / HTTP-layer failure (timeout, 5xx, connection refused...)."""


class LLMResponseError(LLMError):
    """Got a response back but couldn't parse the payload we expected."""


class ChapterScriptError(LLMError):
    """The chapter-script endpoint returned something that isn't valid JSON."""
