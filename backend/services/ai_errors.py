"""Client-safe mapping for AI provider failures.

Raw provider text (HTTP response bodies, SDK messages, prompt fragments, API-key
hints) must never reach an API client, neither through an ``HTTPException``
detail nor through an SSE ``error`` event. Every AI failure is therefore mapped
to a fixed human-readable message plus a stable machine-readable
``error_code``, while the raw detail and a short correlation id are logged
server-side so operators can trace the incident without exposing upstream
internals to callers.

Callers that translate unexpected (non-AI) failures use the ``internal_*``
helpers below, which follow the same contract.
"""

from __future__ import annotations

import logging
import uuid
from typing import Optional

from fastapi import HTTPException, status

from services.ai_client import (
    AIClientError,
    AIInvalidResponseError,
    AINonTransientError,
    AITimeoutError,
    AITransientError,
)

logger = logging.getLogger(__name__)

# Fixed, human-readable messages per stable error code. They never embed raw
# provider text: support conversations rely on the correlation id instead.
GENERIC_MESSAGES: dict[str, str] = {
    "ai_timeout": "AI took too long to respond. Please try again.",
    "ai_unavailable": "AI is temporarily unavailable. Please try again in a moment.",
    "ai_invalid_response": "AI returned an unusable response. Please try again.",
    "ai_error": "AI provider error. Please try again.",
    "internal_error": "Unexpected error. Please report this.",
}

# Ordered mapping from exception class to (HTTP status, stable error code).
_AI_ERROR_MAP: tuple[tuple[type[BaseException], int, str], ...] = (
    (AITimeoutError, status.HTTP_504_GATEWAY_TIMEOUT, "ai_timeout"),
    (AITransientError, status.HTTP_503_SERVICE_UNAVAILABLE, "ai_unavailable"),
    (AIInvalidResponseError, status.HTTP_502_BAD_GATEWAY, "ai_invalid_response"),
    (AINonTransientError, status.HTTP_502_BAD_GATEWAY, "ai_error"),
)


def new_correlation_id() -> str:
    """Return a short random reference tying a client failure to server logs."""
    return uuid.uuid4().hex[:12]


def _classify(exc: BaseException) -> tuple[int, str]:
    """Return the (HTTP status, error code) pair for an AI failure."""
    for exc_type, status_code, error_code in _AI_ERROR_MAP:
        if isinstance(exc, exc_type):
            return status_code, error_code
    # Any other AIClientError subclass (including the base class) is still a
    # provider-side failure, never a client error.
    if isinstance(exc, AIClientError):
        return status.HTTP_502_BAD_GATEWAY, "ai_error"
    return status.HTTP_500_INTERNAL_SERVER_ERROR, "internal_error"


def log_ai_failure(
    operation: str,
    exc: BaseException,
    *,
    correlation_id: str,
    user_id: Optional[str] = None,
) -> None:
    """Log the raw provider detail with its correlation id, server-side only.

    Args:
        operation: Stable operation label (e.g. ``"workouts.generate"``).
        exc: The exception that aborted the AI call.
        correlation_id: Reference returned to the client in the safe payload.
        user_id: Caller identifier, when available, for incident tracing.
    """
    original = getattr(exc, "original_error", None)
    # Collapse newlines and bound the length so an upstream body cannot forge
    # fake log lines or bloat the log file (CWE-117).
    raw_detail = " ".join(str(exc).split())[:500]
    if original is not None:
        raw_detail = f"{raw_detail} | original={' '.join(repr(original).split())[:500]}"
    logger.error(
        "AI failure [%s] operation=%s user=%s type=%s detail=%s",
        correlation_id,
        operation,
        user_id or "-",
        type(exc).__name__,
        raw_detail,
        extra={"correlation_id": correlation_id, "ai_operation": operation},
    )


def safe_detail(
    exc: BaseException,
    *,
    correlation_id: str,
) -> tuple[int, dict]:
    """Build the client-safe (status code, detail payload) for an AI failure.

    The payload carries only the stable ``error_code``, a fixed generic
    ``message`` and the ``reference`` correlation id.
    """
    status_code, error_code = _classify(exc)
    return status_code, {
        "error_code": error_code,
        "message": GENERIC_MESSAGES[error_code],
        "reference": correlation_id,
    }


def ai_http_exception(
    operation: str,
    exc: BaseException,
    *,
    user_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
) -> HTTPException:
    """Translate an AI failure into a leak-free :class:`HTTPException`."""
    cid = correlation_id or new_correlation_id()
    log_ai_failure(operation, exc, correlation_id=cid, user_id=user_id)
    status_code, detail = safe_detail(exc, correlation_id=cid)
    return HTTPException(status_code=status_code, detail=detail)


def ai_sse_error_event(
    operation: str,
    exc: BaseException,
    *,
    user_id: Optional[str] = None,
    correlation_id: Optional[str] = None,
) -> dict:
    """Translate an AI failure into a leak-free SSE ``error`` event payload."""
    cid = correlation_id or new_correlation_id()
    log_ai_failure(operation, exc, correlation_id=cid, user_id=user_id)
    _, detail = safe_detail(exc, correlation_id=cid)
    return {"type": "error", **detail}


def log_internal_failure(
    operation: str,
    exc: BaseException,
    *,
    correlation_id: str,
    user_id: Optional[str] = None,
) -> None:
    """Log an unexpected failure with its traceback and correlation id."""
    # Same hygiene as :func:`log_ai_failure`: no forged log lines, bounded size.
    raw_detail = " ".join(str(exc).split())[:500]
    logger.error(
        "Unhandled failure [%s] operation=%s user=%s type=%s detail=%s",
        correlation_id,
        operation,
        user_id or "-",
        type(exc).__name__,
        raw_detail,
        exc_info=exc,
        extra={"correlation_id": correlation_id, "ai_operation": operation},
    )


def internal_error_detail(*, correlation_id: str) -> dict:
    """Build the client-safe detail payload for an unexpected failure."""
    return {
        "error_code": "internal_error",
        "message": GENERIC_MESSAGES["internal_error"],
        "reference": correlation_id,
    }


def internal_error_exception(
    operation: str,
    exc: BaseException,
    *,
    user_id: Optional[str] = None,
) -> HTTPException:
    """Translate an unexpected failure into a leak-free :class:`HTTPException`."""
    cid = new_correlation_id()
    log_internal_failure(operation, exc, correlation_id=cid, user_id=user_id)
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=internal_error_detail(correlation_id=cid),
    )


def internal_sse_error_event(
    operation: str,
    exc: BaseException,
    *,
    user_id: Optional[str] = None,
) -> dict:
    """Translate an unexpected failure into a leak-free SSE ``error`` event."""
    cid = new_correlation_id()
    log_internal_failure(operation, exc, correlation_id=cid, user_id=user_id)
    return {"type": "error", **internal_error_detail(correlation_id=cid)}
