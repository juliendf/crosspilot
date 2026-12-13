import json
from pydantic import BaseModel, Field, field_validator
from typing import List, Optional, Dict, Any

# Caps on client-controlled material that is serialized into a Gemini prompt.
MAX_CHAT_MESSAGE_CHARS = 1000
MAX_HISTORY_MESSAGES = 20
MAX_HISTORY_MESSAGE_CHARS = 1000
MAX_CONTEXT_CHARS = 10000
MAX_WORKOUT_ID_CHARS = 128


class ChatMessage(BaseModel):
    role: str = Field(max_length=20)
    text: str = Field(min_length=1, max_length=MAX_HISTORY_MESSAGE_CHARS)


class ChatRequest(BaseModel):
    workoutId: str = Field(default="current", min_length=1, max_length=MAX_WORKOUT_ID_CHARS)
    message: str = Field(min_length=1, max_length=MAX_CHAT_MESSAGE_CHARS)
    context: Optional[Dict[str, Any]] = None
    history: List[ChatMessage] = Field(default_factory=list, max_length=MAX_HISTORY_MESSAGES)

    @field_validator("context")
    @classmethod
    def _limit_context_size(cls, value: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Reject oversized workout contexts before they reach the prompt.

        The endpoint keeps accepting ``context: None`` so it can return its
        existing 400 "context is required" response instead of a 422.
        """
        if value is None:
            return value
        if len(json.dumps(value, default=str)) > MAX_CONTEXT_CHARS:
            raise ValueError("Workout context is too large")
        return value
