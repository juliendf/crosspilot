from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional


logger = logging.getLogger(__name__)


class AIClientError(Exception):
    """Base exception for AI client errors."""

    def __init__(self, message: str, *, original_error: Optional[Exception] = None) -> None:
        super().__init__(message)
        self.original_error = original_error


class AITimeoutError(AIClientError):
    """Raised when the AI provider times out."""


class AITransientError(AIClientError):
    """Raised for retryable AI provider failures."""


class AINonTransientError(AIClientError):
    """Raised for non-retryable AI provider failures."""


class AIInvalidResponseError(AIClientError):
    """Raised when the AI provider returns an unusable response."""


def _extract_status_code(error: Exception) -> Optional[int]:
    """Best-effort extraction of an HTTP-like status code."""
    for attr in ("status_code", "code"):
        value = getattr(error, attr, None)
        if isinstance(value, int):
            return value

    response = getattr(error, "response", None)
    status_code = getattr(response, "status_code", None)
    if isinstance(status_code, int):
        return status_code

    return None


def classify_gemini_error(error: Exception) -> AIClientError:
    """Classify a Gemini exception into a typed AI client error."""
    status_code = _extract_status_code(error)
    message = str(error).lower()

    if status_code in {429, 500, 502, 503, 504}:
        return AITransientError(f"Transient AI provider failure: {error}", original_error=error)

    if status_code in {400, 401, 403, 404}:
        return AINonTransientError(f"Non-transient AI provider failure: {error}", original_error=error)

    transient_markers = (
        "timeout",
        "timed out",
        "deadline exceeded",
        "rate limit",
        "too many requests",
        "resource exhausted",
        "temporarily unavailable",
        "service unavailable",
        "connection reset",
        "connection aborted",
        "internal error",
        "backend error",
    )
    if any(marker in message for marker in transient_markers):
        return AITransientError(f"Transient AI provider failure: {error}", original_error=error)

    non_transient_markers = (
        "invalid argument",
        "invalid request",
        "api key",
        "permission denied",
        "forbidden",
        "unauthorized",
        "unauthenticated",
        "safety",
        "blocked",
        "unsupported",
    )
    if any(marker in message for marker in non_transient_markers):
        return AINonTransientError(f"Non-transient AI provider failure: {error}", original_error=error)

    return AINonTransientError(f"AI provider failure: {error}", original_error=error)


class GeminiClient:
    """Thin Gemini wrapper with timeout and one retry."""

    def __init__(self, retry_attempts: int = 2, retry_backoff_seconds: float = 0.25) -> None:
        self.retry_attempts = retry_attempts
        self.retry_backoff_seconds = retry_backoff_seconds

    async def generate_content(
        self,
        client: Any,
        model_name: str,
        prompt: str,
        *,
        config: Any = None,
        timeout_seconds: float,
    ) -> str:
        """Generate text content from Gemini with timeout and retry handling.

        Args:
            client: Configured ``google.genai.Client`` instance.
            model_name: Gemini model identifier.
            prompt: Final prompt to send to the model.
            config: Optional ``GenerateContentConfig`` (or config dict).
            timeout_seconds: Maximum duration for each provider attempt.

        Returns:
            The response text returned by the provider.

        Raises:
            AITimeoutError: If all attempts time out.
            AITransientError: If all retryable attempts fail.
            AINonTransientError: If a non-retryable provider failure occurs.
            AIInvalidResponseError: If the provider returns an empty response.
        """
        for attempt in range(1, self.retry_attempts + 1):
            try:
                response = await asyncio.wait_for(
                    asyncio.to_thread(
                        client.models.generate_content,
                        model=model_name,
                        contents=prompt,
                        config=config,
                    ),
                    timeout=timeout_seconds,
                )
                text = getattr(response, "text", None)
                if not isinstance(text, str) or not text.strip():
                    raise AIInvalidResponseError("Gemini returned an empty response.")
                return text
            except AIInvalidResponseError:
                raise
            except asyncio.TimeoutError as error:
                classified_error: AIClientError = AITimeoutError(
                    "Gemini request timed out.",
                    original_error=error,
                )
            except Exception as error:  # noqa: BLE001
                classified_error = classify_gemini_error(error)

            if attempt < self.retry_attempts and isinstance(classified_error, (AITimeoutError, AITransientError)):
                logger.warning(
                    "Retrying Gemini request after %s on attempt %s/%s",
                    classified_error.__class__.__name__,
                    attempt,
                    self.retry_attempts,
                )
                await asyncio.sleep(self.retry_backoff_seconds)
                continue

            raise classified_error
