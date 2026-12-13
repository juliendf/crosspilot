"""Pydantic models for the admin AI-settings API (Phase 4).

Field names use camelCase to match the project's JSON-facing style. The
plaintext API key is accepted on writes but NEVER returned on reads: the
response exposes only ``hasApiKey`` and a masked ``apiKeyPreview``.
"""

from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

AIProvider = Literal["gemini", "openai_compatible"]
TriStateFlag = Literal["auto", "true", "false"]


class AiSettingsResponse(BaseModel):
    """GET/PUT /api/admin/ai-settings response (never contains secrets)."""

    provider: AIProvider
    baseUrl: str
    model: str
    hasApiKey: bool
    apiKeyPreview: Optional[str] = None
    timeoutSeconds: float
    supportsJsonMode: TriStateFlag
    supportsTools: TriStateFlag
    source: Literal["database", "env"]
    editable: bool


class AiSettingsUpdate(BaseModel):
    """PUT /api/admin/ai-settings request body.

    ``apiKey`` is optional: omitted/empty keeps the stored key; ``clearApiKey``
    removes it. Invalid values are rejected by the service layer.
    """

    provider: AIProvider
    baseUrl: str = ""
    model: str = ""
    apiKey: Optional[str] = None
    clearApiKey: bool = False
    timeoutSeconds: float = 60.0
    supportsJsonMode: TriStateFlag = "auto"
    supportsTools: TriStateFlag = "auto"


class AiSettingsTestRequest(BaseModel):
    """POST /api/admin/ai-settings/test request body.

    Same fields as :class:`AiSettingsUpdate`; nothing is persisted. When
    ``apiKey`` is omitted, the stored key (or env key) is used for the test.
    """

    provider: AIProvider
    baseUrl: str = ""
    model: str = ""
    apiKey: Optional[str] = None
    clearApiKey: bool = False
    timeoutSeconds: float = 60.0
    supportsJsonMode: TriStateFlag = "auto"
    supportsTools: TriStateFlag = "auto"


class AiSettingsTestResult(BaseModel):
    """POST /api/admin/ai-settings/test response."""

    ok: bool
    latencyMs: int
    model: str
    error: Optional[str] = None


class AiModelsListResponse(BaseModel):
    """POST /api/admin/ai-settings/models response."""

    ok: bool
    models: List[str] = Field(default_factory=list)
    error: Optional[str] = None
