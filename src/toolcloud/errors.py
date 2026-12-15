"""Exceptions raised by the Tool Cloud client."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from .models import Task


class ToolCloudError(Exception):
    """Base class for every error the SDK raises."""

    def __init__(self, message: str, *, status_code: Optional[int] = None, error_code: Optional[str] = None,
                 body: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.body = body


class AuthError(ToolCloudError):
    """401: missing or invalid API key."""


class InsufficientCreditsError(ToolCloudError):
    """402: not enough credits; nothing was charged."""


class NotFoundError(ToolCloudError):
    """404: unknown tool, or a task/download that isn't yours."""


class ValidationError(ToolCloudError):
    """400/413: bad params, missing input, unsupported or too-large file."""


class RateLimitError(ToolCloudError):
    """429: rate limited. ``retry_after`` is in seconds."""

    def __init__(self, message: str, *, retry_after: Optional[float] = None, **kwargs: Any) -> None:
        super().__init__(message, **kwargs)
        self.retry_after = retry_after


class ServerError(ToolCloudError):
    """5xx."""


class ToolError(ToolCloudError):
    """The job ran but failed or was cancelled. ``task`` holds the final task."""

    def __init__(self, message: str, task: "Task") -> None:
        super().__init__(message)
        self.task = task


class TaskTimeout(ToolCloudError, TimeoutError):
    """The job didn't finish within the wait timeout. It may still complete; poll ``task.id`` later."""

    def __init__(self, message: str, task: "Task") -> None:
        super().__init__(message)
        self.task = task


def error_from_response(status: int, body: Any, retry_after: Optional[str]) -> ToolCloudError:
    data = body if isinstance(body, dict) else {}
    message = data.get('error') or f'HTTP {status}'
    kwargs = {'status_code': status, 'error_code': data.get('error_code'), 'body': body}
    if status in (401, 403):
        return AuthError(message, **kwargs)
    if status == 402:
        return InsufficientCreditsError(message, **kwargs)
    if status == 404:
        return NotFoundError(message, **kwargs)
    if status == 429:
        try:
            seconds: Optional[float] = float(retry_after) if retry_after else None
        except ValueError:
            seconds = None
        return RateLimitError(message, retry_after=seconds, **kwargs)
    if status in (400, 413, 422):
        return ValidationError(message, **kwargs)
    if status >= 500:
        return ServerError(message, **kwargs)
    return ToolCloudError(message, **kwargs)
