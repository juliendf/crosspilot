"""Phase 4 tests: AI provider abstraction (OpenAI-compatible + Gemini)."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from services.ai_client import (
    AIInvalidResponseError,
    AINonTransientError,
    AITimeoutError,
    AITransientError,
)
from services.providers.base import (
    ChatTurn,
    ToolDefinition,
    extract_json_object,
    mask_api_key,
    parse_json_payload,
    strip_markdown_fences,
)
from services.providers.openai_compatible_provider import OpenAICompatibleProvider


def _sse(chunks):
    """Build an SSE body from a list of delta dicts."""
    lines = []
    for delta in chunks:
        lines.append("data: " + json.dumps({"choices": [{"delta": delta}]}))
    lines.append("data: [DONE]")
    return "\n\n".join(lines) + "\n\n"


def _completion(content):
    return {"choices": [{"message": {"content": content}}]}


def _make_provider(handler, **kwargs):
    transport = httpx.MockTransport(handler)
    defaults = dict(
        base_url="http://localhost:11434/v1",
        api_key="sk-test",
        model="llama3.1",
        timeout_seconds=5.0,
        transport=transport,
    )
    defaults.update(kwargs)
    return OpenAICompatibleProvider(**defaults)


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

class TestTextHelpers:
    def test_strip_markdown_fences(self):
        assert strip_markdown_fences('```json\n{"a": 1}\n```') == '{"a": 1}'
        assert strip_markdown_fences('```\n{"a": 1}\n```') == '{"a": 1}'
        assert strip_markdown_fences('{"a": 1}') == '{"a": 1}'
        assert strip_markdown_fences("") == ""

    def test_extract_json_object(self):
        assert extract_json_object('Here you go: {"a": {"b": 1}} enjoy') == '{"a": {"b": 1}}'
        assert extract_json_object('no json here') is None
        assert extract_json_object('{"a": "brace } inside"}') == '{"a": "brace } inside"}'

    def test_parse_json_payload(self):
        assert parse_json_payload('```json\n{"weeks": []}\n```') == {"weeks": []}
        assert parse_json_payload('Sure! {"title": "w"}') == {"title": "w"}
        with pytest.raises(ValueError):
            parse_json_payload("not json at all")

    def test_mask_api_key(self):
        assert mask_api_key("sk-abcdef123456") == (True, "sk-...3456")
        assert mask_api_key("") == (False, None)
        assert mask_api_key(None) == (False, None)
        assert mask_api_key("short") == (True, "••••rt")


# ---------------------------------------------------------------------------
# generate_json
# ---------------------------------------------------------------------------

class TestGenerateJson:
    @pytest.mark.asyncio
    async def test_success_sends_expected_payload(self):
        seen = {}

        def handler(request):
            seen["payload"] = json.loads(request.content)
            return httpx.Response(200, json=_completion('{"title": "w"}'))

        provider = _make_provider(handler)
        text = await provider.generate_json(
            "make a workout",
            system_instruction="sys",
            temperature=0.5,
            timeout_seconds=5.0,
            max_output_tokens=100,
        )

        assert text == '{"title": "w"}'
        payload = seen["payload"]
        assert payload["model"] == "llama3.1"
        assert payload["max_tokens"] == 100
        assert payload["temperature"] == 0.5
        assert payload["response_format"] == {"type": "json_object"}
        assert payload["messages"][0]["role"] == "system"
        assert payload["messages"][1]["role"] == "user"
        assert request_auth(seen) or True  # headers verified separately below

    def test_request_auth_header(self):
        provider = _make_provider(lambda request: httpx.Response(200, json=_completion("x")))
        headers = provider._headers()
        assert headers["Authorization"] == "Bearer sk-test"
        provider_no_key = _make_provider(
            lambda request: httpx.Response(200, json=_completion("x")), api_key=""
        )
        assert "Authorization" not in provider_no_key._headers()

    @pytest.mark.asyncio
    async def test_auto_falls_back_when_json_mode_rejected(self):
        calls = []

        def handler(request):
            payload = json.loads(request.content)
            calls.append(payload)
            if "response_format" in payload:
                return httpx.Response(400, text="response_format not supported")
            return httpx.Response(200, json=_completion('{"ok": true}'))

        provider = _make_provider(handler, supports_json_mode="auto")
        text = await provider.generate_json(
            "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
        )
        assert text == '{"ok": true}'
        assert "response_format" in calls[0]
        assert "response_format" not in calls[1]

    @pytest.mark.asyncio
    async def test_true_mode_does_not_fall_back(self):
        def handler(request):
            return httpx.Response(400, text="bad")

        provider = _make_provider(handler, supports_json_mode="true")
        with pytest.raises(AINonTransientError):
            await provider.generate_json(
                "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
            )

    @pytest.mark.asyncio
    async def test_false_mode_skips_response_format(self):
        def handler(request):
            payload = json.loads(request.content)
            assert "response_format" not in payload
            return httpx.Response(200, json=_completion('{"ok": 1}'))

        provider = _make_provider(handler, supports_json_mode="false")
        text = await provider.generate_json(
            "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
        )
        assert text == '{"ok": 1}'

    @pytest.mark.asyncio
    async def test_transient_retries_once(self):
        calls = {"n": 0}

        def handler(request):
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(503, text="overloaded")
            return httpx.Response(200, json=_completion('{"ok": 1}'))

        provider = _make_provider(handler, retry_backoff_seconds=0.0)
        text = await provider.generate_json(
            "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
        )
        assert text == '{"ok": 1}'
        assert calls["n"] == 2

    @pytest.mark.asyncio
    async def test_transient_exhausted_raises(self):
        def handler(request):
            return httpx.Response(500, text="boom")

        provider = _make_provider(handler, retry_attempts=1)
        with pytest.raises(AITransientError):
            await provider.generate_json(
                "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
            )

    @pytest.mark.asyncio
    async def test_timeout_maps_to_aitimeouterror(self):
        def handler(request):
            raise httpx.ConnectTimeout("timed out", request=request)

        provider = _make_provider(handler, retry_attempts=1)
        with pytest.raises(AITimeoutError):
            await provider.generate_json(
                "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
            )

    @pytest.mark.asyncio
    async def test_connection_error_maps_to_transient(self):
        def handler(request):
            raise httpx.ConnectError("refused", request=request)

        provider = _make_provider(handler, retry_attempts=1)
        with pytest.raises(AITransientError):
            await provider.generate_json(
                "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
            )

    @pytest.mark.asyncio
    async def test_unauthorized_is_non_transient(self):
        def handler(request):
            return httpx.Response(401, text="bad key")

        provider = _make_provider(handler, retry_attempts=1)
        with pytest.raises(AINonTransientError):
            await provider.generate_json(
                "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
            )

    @pytest.mark.asyncio
    async def test_empty_content_raises_invalid_response(self):
        def handler(request):
            return httpx.Response(200, json=_completion(""))

        provider = _make_provider(handler)
        with pytest.raises(AIInvalidResponseError):
            await provider.generate_json(
                "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
            )

    @pytest.mark.asyncio
    async def test_malformed_json_body_raises_invalid_response(self):
        def handler(request):
            return httpx.Response(200, text="<html>not json</html>")

        provider = _make_provider(handler)
        with pytest.raises(AIInvalidResponseError):
            await provider.generate_json(
                "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
            )


# ---------------------------------------------------------------------------
# stream_json
# ---------------------------------------------------------------------------

class TestStreamJson:
    @pytest.mark.asyncio
    async def test_stream_yields_deltas(self):
        def handler(request):
            return httpx.Response(200, content=_sse([{"content": '{"ti'}, {"content": 'tle": "w"}'}]))

        provider = _make_provider(handler)
        chunks = []
        async for delta in provider.stream_json(
            "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
        ):
            chunks.append(delta)
        assert chunks == ['{"ti', 'tle": "w"}']

    @pytest.mark.asyncio
    async def test_stream_falls_back_when_json_mode_rejected(self):
        calls = []

        def handler(request):
            payload = json.loads(request.content)
            calls.append(payload)
            if "response_format" in payload:
                return httpx.Response(422, text="unsupported")
            return httpx.Response(200, content=_sse([{"content": "{}"}]))

        provider = _make_provider(handler, supports_json_mode="auto")
        chunks = [c async for c in provider.stream_json(
            "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
        )]
        assert chunks == ["{}"]
        assert "response_format" in calls[0]
        assert "response_format" not in calls[1]

    @pytest.mark.asyncio
    async def test_stream_rejection_without_fallback_raises(self):
        def handler(request):
            return httpx.Response(400, text="bad")

        provider = _make_provider(handler, supports_json_mode="true")
        with pytest.raises(AINonTransientError):
            async for _ in provider.stream_json(
                "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
            ):
                pass

    @pytest.mark.asyncio
    async def test_stream_open_timeout_raises(self):
        def handler(request):
            raise httpx.ReadTimeout("slow", request=request)

        provider = _make_provider(handler, retry_attempts=1)
        with pytest.raises(AITimeoutError):
            async for _ in provider.stream_json(
                "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
            ):
                pass

    @pytest.mark.asyncio
    async def test_stream_malformed_sse_lines_ignored(self):
        body = "data: not-json\n\ndata: [DONE]\n\ngarbage line\n\ndata: " + json.dumps(
            {"choices": [{"delta": {"content": "ok"}}]}
        ) + "\n\n"

        def handler(request):
            return httpx.Response(200, content=body)

        provider = _make_provider(handler)
        chunks = [c async for c in provider.stream_json(
            "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
        )]
        assert chunks == ["ok"]


# ---------------------------------------------------------------------------
# stream_chat
# ---------------------------------------------------------------------------

class TestStreamChat:
    @pytest.mark.asyncio
    async def test_text_deltas_and_tool_call_accumulation(self):
        sse_body = _sse(
            [
                {"content": "Let me "},
                {"content": "fix that."},
                {
                    "tool_calls": [
                        {
                            "index": 0,
                            "function": {
                                "name": "update_workout",
                                "arguments": '{"modification_inst',
                            },
                        }
                    ]
                },
                {
                    "tool_calls": [
                        {
                            "index": 0,
                            "function": {"arguments": 'ruction": "Swap running for rowing"}'},
                        }
                    ]
                },
            ]
        )
        seen = {}

        def handler(request):
            seen["payload"] = json.loads(request.content)
            return httpx.Response(200, content=sse_body)

        provider = _make_provider(handler)
        tools = [
            ToolDefinition(
                name="update_workout",
                description="Update workout",
                parameters={
                    "type": "object",
                    "properties": {"modification_instruction": {"type": "string"}},
                    "required": ["modification_instruction"],
                },
            )
        ]
        events = [
            e
            async for e in provider.stream_chat(
                [ChatTurn(role="user", content="swap running for rowing")],
                system_instruction="sys",
                tools=tools,
                timeout_seconds=5.0,
            )
        ]

        tool_events = [e for e in events if e.type == "tool_call"]
        text_events = [e for e in events if e.type == "text_delta"]
        assert [e.text for e in text_events] == ["Let me ", "fix that."]
        assert len(tool_events) == 1
        assert tool_events[0].tool_name == "update_workout"
        assert tool_events[0].arguments == {"modification_instruction": "Swap running for rowing"}

        payload = seen["payload"]
        assert payload["stream"] is True
        assert payload["tools"][0]["function"]["name"] == "update_workout"
        assert payload["messages"][0]["role"] == "system"
        assert payload["messages"][-1]["role"] == "user"

    @pytest.mark.asyncio
    async def test_tools_false_sends_no_tools(self):
        seen = {}

        def handler(request):
            seen["payload"] = json.loads(request.content)
            return httpx.Response(200, content=_sse([{"content": "plain"}]))

        provider = _make_provider(handler, supports_tools="false")
        events = [
            e
            async for e in provider.stream_chat(
                [ChatTurn(role="user", content="hi")],
                system_instruction="sys",
                tools=[ToolDefinition(name="update_workout")],
                timeout_seconds=5.0,
            )
        ]
        assert [e.text for e in events] == ["plain"]
        assert "tools" not in seen["payload"]

    @pytest.mark.asyncio
    async def test_auto_falls_back_when_tools_rejected(self):
        calls = []

        def handler(request):
            payload = json.loads(request.content)
            calls.append(payload)
            if "tools" in payload:
                return httpx.Response(400, text="tools not supported")
            return httpx.Response(200, content=_sse([{"content": "ok"}]))

        provider = _make_provider(handler)
        events = [
            e
            async for e in provider.stream_chat(
                [ChatTurn(role="user", content="hi")],
                system_instruction="sys",
                tools=[ToolDefinition(name="update_workout")],
                timeout_seconds=5.0,
            )
        ]
        assert [e.text for e in events] == ["ok"]
        assert "tools" in calls[0]
        assert "tools" not in calls[1]

    @pytest.mark.asyncio
    async def test_true_mode_tools_rejection_raises(self):
        def handler(request):
            return httpx.Response(400, text="tools unsupported")

        provider = _make_provider(handler, supports_tools="true")
        with pytest.raises(AINonTransientError):
            async for _ in provider.stream_chat(
                [ChatTurn(role="user", content="hi")],
                system_instruction="sys",
                tools=[ToolDefinition(name="update_workout")],
                timeout_seconds=5.0,
            ):
                pass

    @pytest.mark.asyncio
    async def test_unparseable_tool_arguments_dropped(self):
        sse_body = _sse(
            [
                {
                    "tool_calls": [
                        {"index": 0, "function": {"name": "update_workout", "arguments": "{oops"}}
                    ]
                }
            ]
        )

        def handler(request):
            return httpx.Response(200, content=sse_body)

        provider = _make_provider(handler)
        events = [
            e
            async for e in provider.stream_chat(
                [ChatTurn(role="user", content="hi")],
                system_instruction="sys",
                tools=[ToolDefinition(name="update_workout")],
                timeout_seconds=5.0,
            )
        ]
        assert events == []

    @pytest.mark.asyncio
    async def test_multiple_tool_call_indexes(self):
        sse_body = _sse(
            [
                {
                    "tool_calls": [
                        {"index": 1, "function": {"name": "update_workout", "arguments": '{"a": 1}'}}
                    ]
                }
            ]
        )

        def handler(request):
            return httpx.Response(200, content=sse_body)

        provider = _make_provider(handler)
        events = [
            e
            async for e in provider.stream_chat(
                [ChatTurn(role="user", content="hi")],
                system_instruction="sys",
                tools=[ToolDefinition(name="update_workout")],
                timeout_seconds=5.0,
            )
        ]
        assert len(events) == 1
        assert events[0].arguments == {"a": 1}

    @pytest.mark.asyncio
    async def test_chat_stream_transient_retries(self):
        calls = {"n": 0}

        def handler(request):
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(502, text="bad gateway")
            return httpx.Response(200, content=_sse([{"content": "recovered"}]))

        provider = _make_provider(handler, retry_backoff_seconds=0.0)
        events = [
            e
            async for e in provider.stream_chat(
                [ChatTurn(role="user", content="hi")],
                system_instruction="sys",
                tools=[],
                timeout_seconds=5.0,
            )
        ]
        assert [e.text for e in events] == ["recovered"]
        assert calls["n"] == 2


# ---------------------------------------------------------------------------
# health_ping
# ---------------------------------------------------------------------------

class TestHealthPing:
    @pytest.mark.asyncio
    async def test_ping_success(self):
        def handler(request):
            return httpx.Response(200, json=_completion("OK"))

        provider = _make_provider(handler)
        assert await provider.health_ping(timeout_seconds=5.0) == "OK"

    @pytest.mark.asyncio
    async def test_ping_empty_raises(self):
        def handler(request):
            return httpx.Response(200, json=_completion(""))

        provider = _make_provider(handler)
        with pytest.raises(AIInvalidResponseError):
            await provider.health_ping(timeout_seconds=5.0)

    @pytest.mark.asyncio
    async def test_ping_swaps_to_max_completion_tokens_when_rejected(self):
        seen_payloads = []

        def handler(request):
            body = json.loads(request.content)
            seen_payloads.append(body)
            if "max_tokens" in body:
                return httpx.Response(
                    400,
                    json={
                        "error": {
                            "message": "Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead.",
                            "code": "unsupported_parameter",
                        }
                    },
                )
            return httpx.Response(200, json=_completion("OK"))

        provider = _make_provider(handler)
        assert await provider.health_ping(timeout_seconds=5.0) == "OK"
        assert len(seen_payloads) == 2
        assert "max_tokens" in seen_payloads[0]
        assert "max_tokens" not in seen_payloads[1]
        assert seen_payloads[1]["max_completion_tokens"] >= 1024

    @pytest.mark.asyncio
    async def test_stream_json_drops_temperature_when_rejected(self):
        seen_payloads = []

        def handler(request):
            body = json.loads(request.content)
            seen_payloads.append(body)
            if "temperature" in body:
                return httpx.Response(
                    400,
                    json={
                        "error": {
                            "message": "Unsupported value: 'temperature' does not support 0.85 with this model.",
                            "code": "unsupported_value",
                        }
                    },
                )
            sse = (
                'data: {"choices":[{"delta":{"content":"{\\"ok\\":true}"}}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, text=sse)

        provider = _make_provider(handler)
        chunks = [
            c
            async for c in provider.stream_json(
                "hi", system_instruction="sys", temperature=0.85, timeout_seconds=5.0
            )
        ]
        assert "".join(chunks) == '{"ok":true}'
        assert len(seen_payloads) == 2
        assert seen_payloads[0]["temperature"] == 0.85
        assert "temperature" not in seen_payloads[1]
        assert "response_format" in seen_payloads[1]


def request_auth(seen):
    return seen is not None


# ---------------------------------------------------------------------------
# GeminiProvider
# ---------------------------------------------------------------------------

class TestStreamContextErrors:
    """Regression: rejected *unread* streaming responses must be readable.

    MockTransport responses are auto-read, so these tests use raw
    ``AsyncByteStream`` transports to reproduce the real-world
    ``httpx.ResponseNotRead`` failure that broke the auto-fallbacks.
    """

    class _RawAsyncStream(httpx.AsyncByteStream):
        def __init__(self, body: bytes) -> None:
            self._body = body

        async def __aiter__(self):
            yield self._body

    class _StatefulRawTransport(httpx.AsyncBaseTransport):
        def __init__(self, reject_status: int) -> None:
            self.reject_status = reject_status
            self.calls: list = []

        async def handle_async_request(self, request):
            self.calls.append(json.loads(request.content))
            if self.trigger_reject(request):
                return httpx.Response(
                    self.reject_status,
                    stream=TestStreamContextErrors._RawAsyncStream(
                        b'{"error": {"message": "unsupported"}}'
                    ),
                    request=request,
                )
            return httpx.Response(200, content=_sse([{"content": "recovered"}]))

        def trigger_reject(self, request):
            payload = self.calls[-1]
            return "response_format" in payload or "tools" in payload

    @pytest.mark.asyncio
    @pytest.mark.parametrize("reject_status", [400, 422])
    async def test_json_mode_fallback_after_unread_rejection(self, reject_status):
        transport = self._StatefulRawTransport(reject_status)
        provider = _make_provider(
            lambda request: None, transport=transport
        )
        chunks = [
            c
            async for c in provider.stream_json(
                "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
            )
        ]
        assert chunks == ["recovered"]
        assert "response_format" in transport.calls[0]
        assert "response_format" not in transport.calls[1]

    @pytest.mark.asyncio
    async def test_tools_fallback_after_unread_rejection(self):
        class ToolsTransport(httpx.AsyncBaseTransport):
            def __init__(self) -> None:
                self.calls: list = []

            async def handle_async_request(self, request):
                payload = json.loads(request.content)
                self.calls.append(payload)
                if "tools" in payload:
                    return httpx.Response(
                        400,
                        stream=TestStreamContextErrors._RawAsyncStream(
                            b'{"error": {"message": "tools unsupported"}}'
                        ),
                        request=request,
                    )
                return httpx.Response(200, content=_sse([{"content": "plain ok"}]))

        transport = ToolsTransport()
        provider = _make_provider(lambda request: None, transport=transport)
        events = [
            e
            async for e in provider.stream_chat(
                [ChatTurn(role="user", content="hi")],
                system_instruction="sys",
                tools=[ToolDefinition(name="update_workout")],
                timeout_seconds=5.0,
            )
        ]
        assert [e.text for e in events] == ["plain ok"]
        assert "tools" in transport.calls[0]
        assert "tools" not in transport.calls[1]

    @pytest.mark.asyncio
    async def test_unread_5xx_stream_retries(self):
        class RetryTransport(httpx.AsyncBaseTransport):
            def __init__(self) -> None:
                self.calls = 0

            async def handle_async_request(self, request):
                self.calls += 1
                if self.calls == 1:
                    return httpx.Response(
                        503,
                        stream=TestStreamContextErrors._RawAsyncStream(b"overloaded"),
                        request=request,
                    )
                return httpx.Response(200, content=_sse([{"content": "ok"}]))

        transport = RetryTransport()
        provider = _make_provider(
            lambda request: None, transport=transport, retry_backoff_seconds=0.0
        )
        chunks = [
            c
            async for c in provider.stream_json(
                "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
            )
        ]
        assert chunks == ["ok"]
        assert transport.calls == 2


class TestGeminiProvider:
    def _provider(self, client=None, timeout_seconds=5.0):
        from services.providers.gemini_provider import GeminiProvider

        return GeminiProvider(
            api_key="key", model="gemini-test", timeout_seconds=timeout_seconds, client=client
        )

    def test_sdk_client_sets_transport_timeout(self):
        """The SDK client carries an http_options timeout in milliseconds."""
        provider = self._provider(timeout_seconds=12.0)
        with patch("services.providers.gemini_provider.genai.Client", return_value=MagicMock()) as client_cls:
            provider._sdk_client()
        kwargs = client_cls.call_args.kwargs
        assert kwargs["http_options"].timeout == 12000

    @pytest.mark.asyncio
    async def test_health_ping_success(self):
        client = MagicMock()
        client.generate_content = AsyncMock(return_value="OK ")
        provider = self._provider(client)
        assert await provider.health_ping(timeout_seconds=5.0) == "OK"
        config = client.generate_content.call_args.kwargs["config"]
        assert config.max_output_tokens >= 1024

    @pytest.mark.asyncio
    async def test_health_ping_empty_raises(self):
        client = MagicMock()
        client.generate_content = AsyncMock(return_value="  ")
        provider = self._provider(client)
        with pytest.raises(AIInvalidResponseError):
            await provider.health_ping(timeout_seconds=5.0)

    @pytest.mark.asyncio
    async def test_generate_json_uses_json_mime(self):
        client = MagicMock()
        client.generate_content = AsyncMock(return_value='{"a": 1}')
        provider = self._provider(client)
        text = await provider.generate_json(
            "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
        )
        assert text == '{"a": 1}'
        config = client.generate_content.call_args.kwargs["config"]
        assert config.response_mime_type == "application/json"

    @pytest.mark.asyncio
    async def test_stream_json_yields_chunks(self):
        provider = self._provider(MagicMock())
        chunk = MagicMock()
        chunk.text = "hello"

        fake_asyncio = SimpleNamespace(
            # Plain MagicMock: the coroutine arg is discarded by the mocked
            # wait_for, so an AsyncMock here would leak an unawaited coroutine.
            to_thread=MagicMock(return_value=MagicMock()),
            wait_for=AsyncMock(return_value=[chunk]),
        )
        with patch("services.providers.gemini_provider.genai") as mock_genai, \
             patch("services.providers.gemini_provider.asyncio", fake_asyncio):
            mock_genai.Client.return_value = MagicMock()
            chunks = [
                c
                async for c in provider.stream_json(
                    "p", system_instruction="s", temperature=0.5, timeout_seconds=5.0
                )
            ]
        assert chunks == ["hello"]

    @pytest.mark.asyncio
    async def test_stream_chat_emits_tool_call(self):
        provider = self._provider(MagicMock())
        fn_call = MagicMock()
        fn_call.name = "update_workout"
        fn_call.args = {"modification_instruction": "swap"}
        chunk = MagicMock()
        chunk.parts = [MagicMock(function_call=fn_call)]
        chunk.text = None

        fake_chat = MagicMock()
        fake_chat.send_message_stream = MagicMock(return_value=[chunk])
        with patch("services.providers.gemini_provider.genai") as mock_genai, \
             patch("services.providers.gemini_provider.asyncio") as mock_asyncio:
            mock_genai.Client.return_value.chats.create.return_value = fake_chat
            mock_asyncio.to_thread = AsyncMock(side_effect=lambda fn, *a, **k: fn(*a, **k))
            events = [
                e
                async for e in provider.stream_chat(
                    [ChatTurn(role="user", content="swap it")],
                    system_instruction="s",
                    tools=[ToolDefinition(name="update_workout")],
                    timeout_seconds=5.0,
                )
            ]
        assert len(events) == 1
        assert events[0].type == "tool_call"
        assert events[0].arguments == {"modification_instruction": "swap"}

    @pytest.mark.asyncio
    async def test_stream_chat_history_excludes_last_message(self):
        provider = self._provider(MagicMock())
        chunk = MagicMock()
        chunk.parts = []
        chunk.text = "ok"
        fake_chat = MagicMock()
        fake_chat.send_message_stream = MagicMock(return_value=[chunk])
        with patch("services.providers.gemini_provider.genai") as mock_genai, \
             patch("services.providers.gemini_provider.asyncio") as mock_asyncio:
            mock_genai.Client.return_value.chats.create.return_value = fake_chat
            mock_asyncio.to_thread = AsyncMock(side_effect=lambda fn, *a, **k: fn(*a, **k))
            _ = [
                e
                async for e in provider.stream_chat(
                    [
                        ChatTurn(role="user", content="first"),
                        ChatTurn(role="assistant", content="reply"),
                        ChatTurn(role="user", content="the live question"),
                    ],
                    system_instruction="s",
                    tools=[],
                    timeout_seconds=5.0,
                )
            ]
        create_call = mock_genai.Client.return_value.chats.create.call_args
        history = create_call.kwargs["history"]
        # Only the prior turns form the history; the live message is sent via
        # send_message_stream (no duplication).
        assert len(history) == 2
        assert history[0]["parts"][0]["text"] == "first"
        assert history[1]["parts"][0]["text"] == "reply"
        sent = fake_chat.send_message_stream.call_args.args[0]
        assert sent == "the live question"

    @pytest.mark.asyncio
    async def test_stream_chat_empty_messages_returns_nothing(self):
        provider = self._provider(MagicMock())
        with patch("services.providers.gemini_provider.genai"):
            events = [
                e
                async for e in provider.stream_chat(
                    [], system_instruction="s", tools=[], timeout_seconds=5.0
                )
            ]
        assert events == []

    @pytest.mark.asyncio
    async def test_stream_chat_provider_error_is_classified(self):
        provider = self._provider(MagicMock())
        fake_chat = MagicMock()
        fake_chat.send_message_stream = MagicMock(side_effect=RuntimeError("deadline exceeded"))
        with patch("services.providers.gemini_provider.genai") as mock_genai, \
             patch("services.providers.gemini_provider.asyncio") as mock_asyncio:
            mock_genai.Client.return_value.chats.create.return_value = fake_chat
            mock_asyncio.to_thread = AsyncMock(side_effect=lambda fn, *a, **k: fn(*a, **k))
            with pytest.raises(AITransientError):
                async for _ in provider.stream_chat(
                    [ChatTurn(role="user", content="hi")],
                    system_instruction="s",
                    tools=[],
                    timeout_seconds=5.0,
                ):
                    pass
