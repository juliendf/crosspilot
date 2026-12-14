"""Google Gemini AI provider (Phase 4).

Thin wrapper around ``google.genai`` implementing the same
:class:`services.providers.base.BaseAIProvider` primitives as the
OpenAI-compatible provider, preserving the existing behaviour:

* ``response_mime_type="application/json"`` for structured JSON calls.
* Streaming chunks for ``stream_json``.
* Function-calling for ``stream_chat`` (``update_workout``).
* Timeout, one retry and error classification via
  :class:`services.ai_client.GeminiClient`.

Note: ``gemini_service`` keeps its own Gemini code path for the tests' module
attribute patching; this provider is the shared entry point used by the admin
"Test Connection" endpoint and available for future unified routing.
"""

from __future__ import annotations

import asyncio
import logging
from typing import AsyncIterator, List, Optional

from google import genai
from google.genai import types

from services.ai_client import (
    AIInvalidResponseError,
    AITimeoutError,
    GeminiClient,
    classify_gemini_error,
)
from services.providers.base import (
    BaseAIProvider,
    ChatProviderEvent,
    ChatTurn,
    ToolDefinition,
)

logger = logging.getLogger(__name__)


class GeminiProvider(BaseAIProvider):
    """AI provider backed by the Google GenAI SDK."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float = 20.0,
        client: Optional[GeminiClient] = None,
    ) -> None:
        """Store connection parameters.

        Args:
            api_key: Google AI Studio API key.
            model: Gemini model identifier.
            timeout_seconds: Default per-attempt timeout.
            client: Optional pre-built ``GeminiClient`` (tests inject mocks).
        """
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._client = client or GeminiClient()

    def _sdk_client(self) -> genai.Client:
        # Transport-level deadline (milliseconds in google-genai) so a stalled
        # HTTP connection actually aborts instead of blocking a worker thread.
        return genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(
                timeout=max(1, int(round(self.timeout_seconds * 1000)))
            ),
        )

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
        """Generate JSON text via Gemini with the JSON response MIME type."""
        config = types.GenerateContentConfig(
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            response_mime_type="application/json",
            system_instruction=system_instruction,
        )
        return await self._client.generate_content(
            self._sdk_client(),
            self.model,
            prompt,
            config=config,
            timeout_seconds=timeout_seconds,
        )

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
        """Stream a JSON generation, yielding text chunks.

        Args:
            prompt: Full user prompt.
            system_instruction: System message content.
            temperature: Sampling temperature.
            timeout_seconds: Per-attempt timeout for opening the stream.

        Yields:
            Raw text chunks from the model.

        Raises:
            AITimeoutError: When the stream cannot be opened in time.
            AIClientError subclasses: On classified provider failures.
        """
        config = types.GenerateContentConfig(
            temperature=temperature,
            response_mime_type="application/json",
            system_instruction=system_instruction,
        )
        sdk_client = self._sdk_client()
        stream = await asyncio.wait_for(
            asyncio.to_thread(
                sdk_client.models.generate_content_stream,
                model=self.model,
                contents=prompt,
                config=config,
            ),
            timeout=timeout_seconds,
        )
        for chunk in stream:
            text = getattr(chunk, "text", None)
            if text:
                yield text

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
        """Stream a multi-turn chat, emitting text deltas and tool calls.

        Args:
            messages: Prior conversation turns (user/assistant).
            system_instruction: System message content.
            tools: Function declarations converted to Gemini tools.
            timeout_seconds: Unused here (chat history is built eagerly);
                kept for interface parity.

        Yields:
            ``text_delta`` events for text parts and ``tool_call`` events for
            ``update_workout`` function calls.
        """
        del timeout_seconds
        chat_config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=[
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name=tool.name,
                            description=tool.description,
                            parameters=types.Schema(
                                type=types.Type.OBJECT,
                                properties={
                                    key: types.Schema(
                                        type=getattr(
                                            types.Type,
                                            str(spec.get("type", "STRING")).upper(),
                                            types.Type.STRING,
                                        ),
                                        description=spec.get("description", ""),
                                    )
                                    for key, spec in (tool.parameters or {}).get(
                                        "properties", {}
                                    ).items()
                                },
                                required=list(
                                    (tool.parameters or {}).get("required", [])
                                ),
                            ),
                        )
                    ]
                )
                for tool in tools
            ],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(
                disable=True
            ),
        )

        history = []
        for turn in messages[:-1]:
            role = "model" if turn.role == "assistant" else "user"
            history.append({"role": role, "parts": [{"text": turn.content}]})

        if not messages:
            return
        sdk_client = self._sdk_client()
        chat = sdk_client.chats.create(
            model=self.model, config=chat_config, history=history
        )

        try:
            response = await asyncio.to_thread(chat.send_message_stream, messages[-1].content)
        except Exception as error:
            raise classify_gemini_error(error) from error

        for chunk in response:
            parts = getattr(chunk, "parts", None) or []
            emitted_text = False
            for part in parts:
                function_call = getattr(part, "function_call", None)
                if function_call is not None:
                    yield ChatProviderEvent(
                        type="tool_call",
                        tool_name=function_call.name,
                        arguments=dict(function_call.args or {}),
                    )
                elif getattr(chunk, "text", None) and not emitted_text:
                    emitted_text = True
                    yield ChatProviderEvent(type="text_delta", text=chunk.text)
            if not parts and getattr(chunk, "text", None):
                yield ChatProviderEvent(type="text_delta", text=chunk.text)

    # ------------------------------------------------------------------
    # BaseAIProvider: connectivity ping
    # ------------------------------------------------------------------

    async def health_ping(self, *, timeout_seconds: float) -> str:
        """Send a minimal completion to verify connectivity.

        Args:
            timeout_seconds: Per-attempt timeout.

        Returns:
            The model's response text.

        Raises:
            AIClientError subclasses: On classified provider failures.
            AIInvalidResponseError: When the model answers with empty text.
        """
        # Thinking-enabled Gemini models (2.5 / 3.x) spend thinking tokens from
        # max_output_tokens before emitting text; 8 tokens causes them to hit
        # MAX_TOKENS with an empty response.
        config = types.GenerateContentConfig(
            max_output_tokens=1024,
            system_instruction="Reply with exactly: OK",
        )
        text = await self._client.generate_content(
            self._sdk_client(),
            self.model,
            "Reply with OK",
            config=config,
            timeout_seconds=timeout_seconds,
        )
        if not text or not text.strip():
            raise AIInvalidResponseError("Gemini returned an empty response.")
        return text.strip()
