from __future__ import annotations


class RagBaseError(Exception):
    """Base class for every error the SDK raises."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class AuthError(RagBaseError):
    """401/403: missing, invalid or revoked API key."""


class NotFoundError(RagBaseError):
    """404: the collection or document doesn't exist (or isn't yours)."""


class ConflictError(RagBaseError):
    """409: e.g. a collection with that name already exists."""


class ValidationError(RagBaseError):
    """400/413/415/422: the server rejected the request."""


class QuotaExceededError(RagBaseError):
    """402: the plan's document or monthly query quota is used up."""


class RateLimitError(RagBaseError):
    """429: too many requests. Wait `retry_after` seconds (if given) and retry."""

    def __init__(
        self, message: str, *, status_code: int | None = 429, retry_after: float | None = None
    ) -> None:
        super().__init__(message, status_code=status_code)
        self.retry_after = retry_after


class ServerError(RagBaseError):
    """5xx: something broke on the server."""


class DocumentFailedError(RagBaseError):
    """Ingestion of a document ended in status `failed`."""


class WaitTimeoutError(RagBaseError):
    """`wait_until_ready` ran out of time before the document finished."""


class StreamError(RagBaseError):
    """The query stream sent an `error` event."""


def error_for_response(
    status_code: int, detail: str, retry_after: float | None = None
) -> RagBaseError:
    if status_code in (401, 403):
        return AuthError(detail, status_code=status_code)
    if status_code == 402:
        return QuotaExceededError(detail, status_code=status_code)
    if status_code == 404:
        return NotFoundError(detail, status_code=status_code)
    if status_code == 409:
        return ConflictError(detail, status_code=status_code)
    if status_code == 429:
        return RateLimitError(detail, status_code=status_code, retry_after=retry_after)
    if status_code >= 500:
        return ServerError(detail, status_code=status_code)
    return ValidationError(detail, status_code=status_code)
