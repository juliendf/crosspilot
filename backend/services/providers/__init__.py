"""Provider package exposing the Phase 4 AI provider abstraction."""

from services.providers.base import (
    BaseAIProvider,
    ChatProviderEvent,
    ChatTurn,
    ToolDefinition,
    extract_json_object,
    mask_api_key,
    parse_json_payload,
    strip_markdown_fences,
)
from services.providers.gemini_provider import GeminiProvider
from services.providers.openai_compatible_provider import OpenAICompatibleProvider

__all__ = [
    "BaseAIProvider",
    "ChatProviderEvent",
    "ChatTurn",
    "GeminiProvider",
    "OpenAICompatibleProvider",
    "ToolDefinition",
    "extract_json_object",
    "mask_api_key",
    "parse_json_payload",
    "strip_markdown_fences",
]
