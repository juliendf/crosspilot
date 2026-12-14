from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime
from services.storage_helpers import utc_now
from .workout import GeneratedWorkout

class WOD(BaseModel):
    id: Optional[str] = None
    date: str = Field(..., description="ISO Date YYYY-MM-DD")
    workout: GeneratedWorkout
    created_by: str
    created_at: datetime = Field(default_factory=utc_now)

class WODCreateRequest(BaseModel):
    date: str
    workout: GeneratedWorkout

# Alias for compatibility if needed, though WODCreateRequest is preferred for API input
WODCreate = WODCreateRequest
