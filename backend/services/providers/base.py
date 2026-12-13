"""Provider-agnostic AI primitives (Phase 4).

CrossPilot makes exactly three kinds of LLM calls:

1. Structured JSON generation (workouts, training plan skeletons).
2. Streaming structured JSON generation (workout generation progress stream).
3. Multi-turn chat streaming with optional tool calling (Coach H).

``BaseAIProvider`` models those primitives so ``gemini_service`` and
``training_plan_service`` can route through whichever provider is active
(Google Gemini by default, or any OpenAI-compatible endpoint configured via
env vars or the admin AI-settings UI), without knowing SDK details.

All providers raise the typed errors from :mod:`services.ai_client`
(``AITimeoutError``, ``AITransientError``, ``AINonTransientError``,
``AIInvalidResponseError``) and never leak API keys in error messages.
"""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from typing import AsyncIterator, Dict, List, Literal, Optional

from pydantic import BaseModel

logger = logging.getLogger(__name__)


class ChatTurn(BaseModel):
    """One history turn for multi-turn chat."""

    role: Literal["user", "assistant"]
    content: str


class ToolDefinition(BaseModel):
    """Provider-agnostic function/tool description for tool calling."""

    name: str
    description: str = ""
    parameters: dict = {}


class ChatProviderEvent(BaseModel):
    """One streamed chat event (text delta or completed tool call)."""

    type: Literal["text_delta", "tool_call"]
    text: Optional[str] = None
    tool_name: Optional[str] = None
    arguments: Optional[dict] = None


class BaseAIProvider(ABC):
    """Interface every AI provider must implement."""

    @abstractmethod
    async def generate_json(
        self,
        prompt: str,
        *,
        system_instruction: str,
        temperature: float,
        timeout_seconds: float,
        max_output_tokens: Optional[int] = None,
    ) -> str:
        """Run a non-streaming generation expected to return JSON text."""

    @abstractmethod
    def stream_json(
        self,
        prompt: str,
        *,
        system_instruction: str,
        temperature: float,
        timeout_seconds: float,
    ) -> AsyncIterator[str]:
        """Stream a JSON generation, yielding raw text chunks."""

    @abstractmethod
    def stream_chat(
        self,
        messages: List[ChatTurn],
        *,
        system_instruction: str,
        tools: List[ToolDefinition],
        timeout_seconds: float,
    ) -> AsyncIterator[ChatProviderEvent]:
        """Stream a multi-turn chat, yielding text deltas and tool calls."""

    @abstractmethod
    async def health_ping(self, *, timeout_seconds: float) -> str:
        """Send a minimal ping ("Reply with OK") for connectivity tests."""


def strip_markdown_fences(text: str) -> str:
    """Remove ```` ```json ... ``` ```` fences a model may wrap JSON in.

    Small local models (Ollama, LM Studio) often add fences even when asked
    for raw JSON, so every JSON parse path calls this first.
    """
    if not isinstance(text, str):
        return ""
    stripped = text.strip()
    if stripped.startswith("```"):
        # Drop the first fence line (```json / ```) and the trailing fence.
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        while lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    return stripped


def extract_json_object(text: str) -> Optional[str]:
    """Extract the first balanced JSON object embedded in ``text``.

    Used as a last-resort fallback when a model wraps JSON in prose or
    trailing commentary. Returns the substring, or None when no balanced
    object is found.
    """
    if not isinstance(text, str):
        return None
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escape = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : idx + 1]
    return None


def parse_json_payload(text: str) -> dict:
    """Parse model text into a dict: fence stripping, then brace extraction.

    Args:
        text: Raw model output (possibly fenced or wrapped in prose).

    Returns:
        The parsed JSON object.

    Raises:
        ValueError: If no usable JSON object can be recovered.
    """
    cleaned = strip_markdown_fences(text)
    try:
        payload = json.loads(cleaned)
        if isinstance(payload, dict):
            return payload
    except (json.JSONDecodeError, TypeError):
        pass
    candidate = extract_json_object(cleaned)
    if candidate is not None:
        try:
            payload = json.loads(candidate)
            if isinstance(payload, dict):
                return payload
        except json.JSONDecodeError:
            pass
    raise ValueError("Model output did not contain a valid JSON object.")


def mask_api_key(api_key: Optional[str]) -> tuple[bool, Optional[str]]:
    """Build the safe ``(hasApiKey, apiKeyPreview)`` pair for API responses.

    Never returns the plaintext key: the preview shows at most the first
    three characters and the last four, e.g. ``"sk-...1234"``.
    """
    if not api_key:
        return False, None
    key = api_key.strip()
    if not key:
        return False, None
    if len(key) <= 8:
        return True, "••••" + key[-2:]
    return True, f"{key[:3]}...{key[-4:]}"


def chat_turns_to_openai_messages(
    messages: List[ChatTurn], system_instruction: str
) -> List[Dict[str, str]]:
    """Convert ChatTurns plus a system instruction to OpenAI chat format."""
    payload: List[Dict[str, str]] = []
    if system_instruction:
        payload.append({"role": "system", "content": system_instruction})
    for turn in messages:
        payload.append({"role": turn.role, "content": turn.content})
    return payload


def tool_to_openai_format(tool: ToolDefinition) -> dict:
    """Convert a ToolDefinition to the OpenAI ``tools`` payload shape."""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters or {"type": "object", "properties": {}},
        },
    }
