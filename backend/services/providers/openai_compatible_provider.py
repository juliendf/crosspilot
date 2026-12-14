"""OpenAI-compatible AI provider (Phase 4).

Speaks the OpenAI ``/chat/completions`` protocol over ``httpx`` so any
compatible endpoint works: OpenAI, OpenRouter, Groq, Mistral, DeepSeek, local
Ollama/LM Studio/vLLM/LiteLLM. Implemented with httpx directly (no ``openai``
SDK dependency) so the payload shape and streaming parsing stay fully under
our control and the compatibility fallbacks below remain explicit.

Compatibility behaviour (``supports_json_mode`` / ``supports_tools`` are
``"auto"`` | ``"true"`` | ``"false"``):

* ``auto`` for JSON mode: send ``response_format={"type": "json_object"}``;
  on HTTP 400/422 retry once without it (prompt + fence stripping then carry
  the JSON contract).
* ``auto`` for tools: send OpenAI ``tools``; on HTTP 400/422 retry once
  without them and stream plain text.
* ``false`` disables the corresponding payload entirely.

Errors are classified into the typed ``ai_client`` errors; API keys are never
included in error messages.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

import httpx

from services.ai_client import (
    AIInvalidResponseError,
    AINonTransientError,
    AITimeoutError,
    AITransientError,
)
from services.providers.base import (
    BaseAIProvider,
    ChatProviderEvent,
    ChatTurn,
    ToolDefinition,
    chat_turns_to_openai_messages,
    tool_to_openai_format,
)

logger = logging.getLogger(__name__)

_RETRY_TRANSIENT_STATUS = {429, 500, 502, 503, 504}


class OpenAICompatibleProvider(BaseAIProvider):
    """AI provider speaking the OpenAI chat-completions protocol via httpx."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str = "",
        model: str,
        timeout_seconds: float = 60.0,
        supports_json_mode: str = "auto",
        supports_tools: str = "auto",
        retry_attempts: int = 2,
        retry_backoff_seconds: float = 0.25,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        """Store connection parameters.

        Args:
            base_url: API root, e.g. ``https://api.openai.com/v1``.
            api_key: Bearer token; requests are sent without it when empty.
            model: Model identifier (e.g. ``gpt-4o-mini``, ``llama3.1``).
            timeout_seconds: Per-attempt timeout in seconds.
            supports_json_mode: ``auto`` | ``true`` | ``false``.
            supports_tools: ``auto`` | ``true`` | ``false``.
            retry_attempts: Total attempts per request (1 retry by default).
            retry_backoff_seconds: Sleep between attempts.
            transport: Optional httpx transport (tests inject a mock).
        """
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key or ""
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.supports_json_mode = supports_json_mode
        self.supports_tools = supports_tools
        self.retry_attempts = retry_attempts
        self.retry_backoff_seconds = retry_backoff_seconds
        self._transport = transport

    # ------------------------------------------------------------------
    # Low-level HTTP
    # ------------------------------------------------------------------

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _timeout(self, timeout_seconds: float) -> httpx.Timeout:
        return httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 10.0))

    def _classify_http_status(self, status_code: int, body: str) -> AINonTransientError | AITransientError:
        detail = body[:300] if body else f"HTTP {status_code}"
        if status_code in _RETRY_TRANSIENT_STATUS:
            error: AINonTransientError | AITransientError = AITransientError(
                f"OpenAI-compatible endpoint returned {status_code}: {detail}"
            )
        else:
            error = AINonTransientError(
                f"OpenAI-compatible endpoint returned {status_code}: {detail}"
            )
        # Attach the status so "auto" compatibility fallbacks can inspect it
        # without parsing error strings.
        error.status_code = status_code
        return error

    async def _request_json(
        self, payload: Dict[str, Any], timeout_seconds: float
    ) -> Dict[str, Any]:
        """POST a non-streaming chat completion with timeout and one retry."""
        url = f"{self.base_url}/chat/completions"
        last_error: Exception | None = None
        for attempt in range(1, self.retry_attempts + 1):
            try:
                async with httpx.AsyncClient(
                    timeout=self._timeout(timeout_seconds),
                    transport=self._transport,
                ) as client:
                    response = await client.post(
                        url, json=payload, headers=self._headers()
                    )
            except httpx.TimeoutException:
                last_error = AITimeoutError("OpenAI-compatible request timed out.")
            except httpx.HTTPError as error:
                last_error = AITransientError(
                    f"OpenAI-compatible connection failure: {type(error).__name__}"
                )
            else:
                if response.status_code < 400:
                    try:
                        return response.json()
                    except (json.JSONDecodeError, ValueError) as error:
                        raise AIInvalidResponseError(
                            "OpenAI-compatible endpoint returned a malformed JSON body."
                        ) from error
                last_error = self._classify_http_status(
                    response.status_code, response.text
                )

            if attempt < self.retry_attempts and isinstance(
                last_error, (AITimeoutError, AITransientError)
            ):
                logger.warning(
                    "Retrying OpenAI-compatible request after %s on attempt %s/%s",
                    last_error.__class__.__name__,
                    attempt,
                    self.retry_attempts,
                )
                await asyncio.sleep(self.retry_backoff_seconds)
                continue
            raise last_error  # type: ignore[misc]
        raise last_error  # type: ignore[misc]  # pragma: no cover - loop always raises/returns

    @staticmethod
    def _chat_payload(messages: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {"messages": messages}

    @staticmethod
    def _first_choice_content(data: Dict[str, Any]) -> str:
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            return ""

    # ------------------------------------------------------------------
    # BaseAIProvider: non-streaming JSON generation
    # ------------------------------------------------------------------

    async def generate_json(
        self,
        prompt: str,
        *,
        system_instruction: str,
        temperature: float,
        timeout_seconds: float,
        max_output_tokens: Optional[int] = None,
    ) -> str:
        """Generate JSON text, honouring the JSON-mode compatibility flag.

        Args:
            prompt: Full user prompt.
            system_instruction: System message content.
            temperature: Sampling temperature.
            timeout_seconds: Per-attempt timeout.
            max_output_tokens: Optional ``max_tokens`` ceiling.

        Returns:
            Raw model text (JSON expected; callers strip fences).

        Raises:
            AITimeoutError: On timeouts across retries.
            AITransientError: On retryable endpoint failures.
            AINonTransientError: On 40x rejections (after JSON-mode fallback).
            AIInvalidResponseError: On an empty or malformed completion.
        """
        payload = self._chat_payload(
            chat_turns_to_openai_messages(
                [ChatTurn(role="user", content=prompt)], system_instruction
            )
        )
        payload["model"] = self.model
        payload["temperature"] = temperature
        if max_output_tokens:
            payload["max_tokens"] = max_output_tokens

        use_json_mode = self.supports_json_mode != "false"
        if use_json_mode:
            payload["response_format"] = {"type": "json_object"}

        data = await self._request_with_compat_fallbacks(
            payload, timeout_seconds, use_json_mode=use_json_mode
        )

        content = self._first_choice_content(data)
        if not content:
            raise AIInvalidResponseError(
                "OpenAI-compatible endpoint returned an empty response."
            )
        return content

    @staticmethod
    def _should_swap_max_completion_tokens(
        payload: Dict[str, Any], error: AINonTransientError
    ) -> bool:
        """Whether a 400/422 rejection asks for ``max_completion_tokens`` instead of ``max_tokens``."""
        rejected = getattr(error, "status_code", None)
        return (
            "max_tokens" in payload
            and rejected in (400, 422)
            and "max_completion_tokens" in str(error).lower()
        )

    @staticmethod
    def _should_drop_temperature(
        payload: Dict[str, Any], error: AINonTransientError
    ) -> bool:
        """Whether a 400/422 rejection asks to omit or keep default ``temperature``."""
        rejected = getattr(error, "status_code", None)
        return (
            "temperature" in payload
            and rejected in (400, 422)
            and "temperature" in str(error).lower()
        )

    async def _request_with_compat_fallbacks(
        self,
        payload: Dict[str, Any],
        timeout_seconds: float,
        *,
        use_json_mode: bool = False,
    ) -> Dict[str, Any]:
        """Send a JSON completion with automatic compatibility fallbacks.

        Handles models that require ``max_completion_tokens`` instead of
        ``max_tokens``, reject custom ``temperature`` values, or reject
        ``response_format`` when ``supports_json_mode == "auto"``.
        """
        for _ in range(4):
            try:
                return await self._request_json(payload, timeout_seconds)
            except AINonTransientError as error:
                if self._should_swap_max_completion_tokens(payload, error):
                    payload["max_completion_tokens"] = payload.pop("max_tokens")
                    continue
                if self._should_drop_temperature(payload, error):
                    payload.pop("temperature", None)
                    continue
                if self._can_fallback_json_mode(use_json_mode, error) and "response_format" in payload:
                    payload.pop("response_format", None)
                    continue
                raise
        return await self._request_json(payload, timeout_seconds)  # pragma: no cover

    def _can_fallback_json_mode(
        self, use_json_mode: bool, error: AINonTransientError
    ) -> bool:
        """Whether a rejected ``response_format`` should be retried without it."""
        rejected = getattr(error, "status_code", None)
        return (
            use_json_mode
            and self.supports_json_mode == "auto"
            and rejected in (400, 422)
        )

    def _can_fallback_tools(
        self, use_tools: bool, error: AINonTransientError
    ) -> bool:
        """Whether a rejected ``tools`` payload should be retried without it."""
        rejected = getattr(error, "status_code", None)
        return use_tools and self.supports_tools == "auto" and rejected in (400, 422)

    # ------------------------------------------------------------------
    # BaseAIProvider: streaming JSON generation
    # ------------------------------------------------------------------

    async def stream_json(
        self,
        prompt: str,
        *,
        system_instruction: str,
        temperature: float,
        timeout_seconds: float,
    ) -> AsyncIterator[str]:
        """Stream a JSON generation as raw text chunks (SSE)."""
        payload = self._chat_payload(
            chat_turns_to_openai_messages(
                [ChatTurn(role="user", content=prompt)], system_instruction
            )
        )
        payload["model"] = self.model
        payload["temperature"] = temperature
        payload["stream"] = True

        use_json_mode = self.supports_json_mode != "false"
        if use_json_mode:
            payload["response_format"] = {"type": "json_object"}

        stream_ctx = await self._open_stream(payload, timeout_seconds)
        try:
            if (
                self._stream_rejected_with(stream_ctx, (400, 422))
                and stream_ctx.error is not None
                and self._should_drop_temperature(payload, stream_ctx.error)
            ):
                logger.warning(
                    "Endpoint rejected temperature while streaming (HTTP %s); retrying with default temperature",
                    getattr(stream_ctx.error, "status_code", None),
                )
                await stream_ctx.aclose()
                payload.pop("temperature", None)
                stream_ctx = await self._open_stream(payload, timeout_seconds)
            stream_ctx = await self._maybe_fallback_json_mode(
                stream_ctx, payload, use_json_mode, timeout_seconds
            )
            async for delta in self._iter_content_deltas(stream_ctx.response):
                if delta:
                    yield delta
        finally:
            await stream_ctx.aclose()

    # ------------------------------------------------------------------
    # BaseAIProvider: multi-turn chat streaming with tools
    # ------------------------------------------------------------------

    async def stream_chat(
        self,
        messages: List[ChatTurn],
        *,
        system_instruction: str,
        tools: List[ToolDefinition],
        timeout_seconds: float,
    ) -> AsyncIterator[ChatProviderEvent]:
        """Stream chat events, accumulating streamed tool-call fragments.

        Args:
            messages: Prior conversation turns (user/assistant).
            system_instruction: System message content.
            tools: Provider-agnostic tool definitions (OpenAI formatted).
            timeout_seconds: Per-attempt timeout.

        Yields:
            ``text_delta`` events for content pieces, then one ``tool_call``
            event per accumulated streamed tool call (arguments parsed from
            the concatenated JSON fragments; unparseable calls are dropped).
        """
        payload = self._chat_payload(
            chat_turns_to_openai_messages(messages, system_instruction)
        )
        payload["model"] = self.model
        payload["stream"] = True

        use_tools = self.supports_tools != "false" and bool(tools)
        if use_tools:
            payload["tools"] = [tool_to_openai_format(tool) for tool in tools]

        stream_ctx = await self._open_stream(payload, timeout_seconds)
        try:
            if self._stream_rejected_with(stream_ctx, (400, 422)) and self._can_fallback_tools(
                use_tools, stream_ctx.error
            ):
                logger.warning(
                    "Endpoint rejected tools (HTTP %s); retrying without tool calling",
                    getattr(stream_ctx.error, "status_code", None),
                )
                await stream_ctx.aclose()
                payload.pop("tools", None)
                stream_ctx = await self._open_stream(payload, timeout_seconds)
                stream_ctx.raise_if_rejected()
            else:
                stream_ctx.raise_if_rejected()

            accumulated: Dict[int, Dict[str, str]] = {}
            async for delta in self._iter_chat_deltas(
                stream_ctx.response, accumulated
            ):
                yield delta

            for index in sorted(accumulated):
                entry = accumulated[index]
                name = entry["name"] or "update_workout"
                try:
                    arguments = json.loads(entry["arguments"] or "{}")
                except json.JSONDecodeError:
                    logger.warning("Unparseable tool-call arguments; ignoring tool call")
                    continue
                yield ChatProviderEvent(
                    type="tool_call", tool_name=name, arguments=arguments
                )
        finally:
            await stream_ctx.aclose()

    # ------------------------------------------------------------------
    # SSE plumbing
    # ------------------------------------------------------------------

    async def _open_stream(
        self, payload: Dict[str, Any], timeout_seconds: float
    ) -> "_StreamContext":
        """Open an SSE chat-completions stream with timeout and one retry.

        Returns a ``_StreamContext`` owning both the response and its client.
        A rejected (4xx/5xx) response is recorded on the context instead of
        being raised immediately so callers can decide on a fallback.
        """
        url = f"{self.base_url}/chat/completions"
        last_error: Exception | None = None
        for attempt in range(1, self.retry_attempts + 1):
            client = httpx.AsyncClient(
                timeout=self._timeout(timeout_seconds),
                transport=self._transport,
            )
            try:
                request = client.build_request(
                    "POST", url, json=payload, headers=self._headers()
                )
                response = await client.send(request, stream=True)
            except httpx.TimeoutException:
                await client.aclose()
                last_error = AITimeoutError("OpenAI-compatible stream timed out.")
            except httpx.HTTPError as error:
                await client.aclose()
                last_error = AITransientError(
                    f"OpenAI-compatible connection failure: {type(error).__name__}"
                )
            else:
                if response.status_code < 400:
                    return _StreamContext(client=client, response=response)
                # Streaming responses are unread at this point; response.text
                # would raise httpx.ResponseNotRead without aread().
                body = (await response.aread()).decode("utf-8", "replace")
                error = self._classify_http_status(response.status_code, body)
                await response.aclose()
                await client.aclose()
                if isinstance(error, AINonTransientError):
                    # Non-transient: no retry. Hand the classification back so
                    # callers can decide on an "auto" compatibility fallback.
                    return _StreamContext.rejected(error)
                last_error = error

            if attempt < self.retry_attempts and isinstance(
                last_error, (AITimeoutError, AITransientError)
            ):
                logger.warning(
                    "Retrying OpenAI-compatible stream after %s on attempt %s/%s",
                    last_error.__class__.__name__,
                    attempt,
                    self.retry_attempts,
                )
                await asyncio.sleep(self.retry_backoff_seconds)
                continue
            raise last_error  # type: ignore[misc]
        raise last_error  # type: ignore[misc]  # pragma: no cover - loop always raises/returns

    @staticmethod
    def _stream_rejected_with(
        stream_ctx: "_StreamContext", statuses: Tuple[int, ...]
    ) -> bool:
        return getattr(stream_ctx.error, "status_code", None) in statuses

    async def _maybe_fallback_json_mode(
        self,
        stream_ctx: "_StreamContext",
        payload: Dict[str, Any],
        use_json_mode: bool,
        timeout_seconds: float,
    ) -> "_StreamContext":
        """Retry a rejected stream without ``response_format`` when in auto."""
        if self._stream_rejected_with(stream_ctx, (400, 422)) and self._can_fallback_json_mode(
            use_json_mode, stream_ctx.error
        ):
            logger.warning(
                "Endpoint rejected response_format while streaming (HTTP %s); retrying without JSON mode",
                getattr(stream_ctx.error, "status_code", None),
            )
            await stream_ctx.aclose()
            payload.pop("response_format", None)
            retry_ctx = await self._open_stream(payload, timeout_seconds)
            retry_ctx.raise_if_rejected()
            return retry_ctx
        stream_ctx.raise_if_rejected()
        return stream_ctx

    async def _iter_content_deltas(self, response: httpx.Response) -> AsyncIterator[str]:
        """Yield text content pieces from an SSE stream."""
        async for line in response.aiter_lines():
            for delta in self._parse_sse_line(line):
                content = delta.get("content")
                if isinstance(content, str) and content:
                    yield content

    async def _iter_chat_deltas(
        self, response: httpx.Response, accumulated: Dict[int, Dict[str, str]]
    ) -> AsyncIterator[ChatProviderEvent]:
        """Yield ``text_delta`` events and accumulate streamed tool calls."""
        async for line in response.aiter_lines():
            for delta in self._parse_sse_line(line):
                if isinstance(delta.get("content"), str) and delta["content"]:
                    yield ChatProviderEvent(type="text_delta", text=delta["content"])
                for tool_fragment in delta.get("tool_calls") or []:
                    self._accumulate_tool_fragment(tool_fragment, accumulated)

    @staticmethod
    def _parse_sse_line(line: str) -> List[Dict[str, Any]]:
        """Parse one SSE line into a list of choice deltas."""
        data = line.strip()
        if not data.startswith("data:"):
            return []
        data = data[len("data:") :].strip()
        if not data or data == "[DONE]":
            return []
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            logger.warning("Ignoring malformed SSE chunk from OpenAI-compatible endpoint")
            return []
        try:
            return [event["choices"][0].get("delta") or {}]
        except (KeyError, IndexError, TypeError):
            return []

    @staticmethod
    def _accumulate_tool_fragment(
        fragment: Any, accumulated: Dict[int, Dict[str, str]]
    ) -> None:
        """Merge one streamed ``tool_calls`` delta fragment by index."""
        if not isinstance(fragment, dict):
            return
        try:
            index = int(fragment.get("index", 0))
        except (TypeError, ValueError):
            return
        entry = accumulated.setdefault(index, {"name": "", "arguments": ""})
        function = fragment.get("function") or {}
        name_part = function.get("name")
        if isinstance(name_part, str) and name_part:
            if not entry["name"]:
                entry["name"] = name_part
        arguments_part = function.get("arguments")
        if isinstance(arguments_part, str) and arguments_part:
            entry["arguments"] += arguments_part

    # ------------------------------------------------------------------
    # BaseAIProvider: connectivity ping
    # ------------------------------------------------------------------

    async def health_ping(self, *, timeout_seconds: float) -> str:
        """Send a minimal completion to verify connectivity.

        Args:
            timeout_seconds: Per-attempt timeout (capped by the caller).

        Returns:
            The model's response text.

        Raises:
            AIClientError subclasses: On classified endpoint failures.
        """
        payload = self._chat_payload([{"role": "user", "content": "Reply with OK"}])
        payload["model"] = self.model
        # Reasoning models count thinking tokens against max_completion_tokens;
        # 1024 avoids empty responses while keeping the completion trivial.
        payload["max_tokens"] = 1024
        data = await self._request_with_compat_fallbacks(payload, timeout_seconds)
        content = self._first_choice_content(data)
        if not content:
            raise AIInvalidResponseError(
                "OpenAI-compatible endpoint returned an empty response."
            )
        return content.strip()


class _StreamContext:
    """Owns an open streaming response and its httpx client.

    A rejected response (non-2xx) is recorded as ``error`` instead of being
    raised immediately, letting callers implement the ``auto`` fallbacks.
    """

    def __init__(
        self,
        client: Optional[httpx.AsyncClient] = None,
        response: Optional[httpx.Response] = None,
        error: Optional[Exception] = None,
    ) -> None:
        self.client = client
        self.response = response
        self.error = error

    @classmethod
    def rejected(cls, error: Exception) -> "_StreamContext":
        """Build a context that carries a rejected-request error."""
        return cls(error=error)

    def raise_if_rejected(self) -> None:
        """Raise the recorded classification error if the stream was rejected."""
        if self.error is not None:
            raise self.error

    async def aclose(self) -> None:
        """Close the response body and the underlying client (if any)."""
        if self.response is not None:
            try:
                await self.response.aclose()
            except Exception:  # noqa: BLE001 - closing must never mask real errors
                pass
        if self.client is not None:
            try:
                await self.client.aclose()
            except Exception:  # noqa: BLE001
                pass
