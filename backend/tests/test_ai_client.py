import asyncio
from unittest.mock import MagicMock

import pytest

from services.ai_client import (
    AIInvalidResponseError,
    AINonTransientError,
    AITimeoutError,
    AITransientError,
    GeminiClient,
    classify_gemini_error,
)


class _StatusError(Exception):
    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


def _make_response(text: str = '{"ok": true}') -> MagicMock:
    response = MagicMock()
    response.text = text
    return response


class TestClassifyGeminiError:
    def test_transient_status_code(self):
        error = _StatusError("rate limited", status_code=429)
        classified = classify_gemini_error(error)
        assert isinstance(classified, AITransientError)

    def test_non_transient_status_code(self):
        error = _StatusError("forbidden", status_code=403)
        classified = classify_gemini_error(error)
        assert isinstance(classified, AINonTransientError)

    def test_transient_message(self):
        classified = classify_gemini_error(Exception("deadline exceeded by upstream service"))
        assert isinstance(classified, AITransientError)

    def test_non_transient_message(self):
        classified = classify_gemini_error(Exception("invalid argument in request"))
        assert isinstance(classified, AINonTransientError)


class TestGeminiClient:
    @pytest.mark.asyncio
    async def test_generate_content_success_first_attempt(self):
        client = GeminiClient()
        provider = MagicMock()
        provider.models.generate_content.return_value = _make_response("hello")

        result = await client.generate_content(
            provider, "gemini-test", "prompt", timeout_seconds=0.5
        )

        assert result == "hello"
        provider.models.generate_content.assert_called_once_with(
            model="gemini-test", contents="prompt", config=None
        )

    @pytest.mark.asyncio
    async def test_generate_content_forwards_config(self):
        client = GeminiClient()
        provider = MagicMock()
        provider.models.generate_content.return_value = _make_response("hello")
        config = {"temperature": 0.5}

        await client.generate_content(
            provider, "gemini-test", "prompt", config=config, timeout_seconds=0.5
        )

        assert provider.models.generate_content.call_args.kwargs["config"] is config

    @pytest.mark.asyncio
    async def test_generate_content_retries_transient_failure(self):
        client = GeminiClient(retry_backoff_seconds=0)
        provider = MagicMock()
        provider.models.generate_content.side_effect = [
            _StatusError("rate limited", status_code=429),
            _make_response("recovered"),
        ]

        result = await client.generate_content(
            provider, "gemini-test", "prompt", timeout_seconds=0.5
        )

        assert result == "recovered"
        assert provider.models.generate_content.call_count == 2

    @pytest.mark.asyncio
    async def test_generate_content_raises_after_two_transient_failures(self):
        client = GeminiClient(retry_backoff_seconds=0)
        provider = MagicMock()
        provider.models.generate_content.side_effect = _StatusError(
            "unavailable", status_code=503
        )

        with pytest.raises(AITransientError):
            await client.generate_content(
                provider, "gemini-test", "prompt", timeout_seconds=0.5
            )

        assert provider.models.generate_content.call_count == 2

    @pytest.mark.asyncio
    async def test_generate_content_timeout_raises(self):
        client = GeminiClient(retry_backoff_seconds=0)
        provider = MagicMock()

        def slow_generate(**_kwargs):
            import time
            time.sleep(0.05)
            return _make_response("late")

        provider.models.generate_content.side_effect = slow_generate

        with pytest.raises(AITimeoutError):
            await client.generate_content(
                provider, "gemini-test", "prompt", timeout_seconds=0.01
            )

    @pytest.mark.asyncio
    async def test_generate_content_non_transient_does_not_retry(self):
        client = GeminiClient(retry_backoff_seconds=0)
        provider = MagicMock()
        provider.models.generate_content.side_effect = _StatusError(
            "forbidden", status_code=403
        )

        with pytest.raises(AINonTransientError):
            await client.generate_content(
                provider, "gemini-test", "prompt", timeout_seconds=0.5
            )

        assert provider.models.generate_content.call_count == 1

    @pytest.mark.asyncio
    async def test_generate_content_empty_response_raises_invalid_response(self):
        client = GeminiClient()
        provider = MagicMock()
        provider.models.generate_content.return_value = _make_response("   ")

        with pytest.raises(AIInvalidResponseError):
            await client.generate_content(
                provider, "gemini-test", "prompt", timeout_seconds=0.5
            )

        provider.models.generate_content.assert_called_once()
