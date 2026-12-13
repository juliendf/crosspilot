from pydantic import BaseModel, Field
from typing import Optional
from enum import Enum
from datetime import datetime
from models.user import FitnessLevel, PrimaryGoal, HyroxExperience, RunningBackground, StrengthBackground

class FeedbackCategory(str, Enum):
    BUG_REPORT = "Bug Report"
    NEW_FEATURE = "New Feature Request"
    CHANGE_REQUEST = "Change Existing Feature"
    TECHNICAL_LIMITATION = "Technical Limitation"
    OTHER = "Other"

class FeedbackMetadata(BaseModel):
    browser: str
    os: str
    device_type: str  # mobile, tablet, desktop
    viewport: str
    language: str

class FeedbackUserContext(BaseModel):
    age: Optional[int] = None
    gender: Optional[str] = None
    fitness_level: Optional[FitnessLevel] = None
    primary_goal: Optional[PrimaryGoal] = None
    hyrox_experience: Optional[HyroxExperience] = None
    running_background: Optional[RunningBackground] = None
    strength_background: Optional[StrengthBackground] = None

class FeedbackSubmission(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    category: FeedbackCategory
    message: str = Field(..., min_length=10, max_length=1000)
    metadata: FeedbackMetadata

class FeedbackRecord(BaseModel):
    id: Optional[str] = None
    userId: str # Keeping userId for internal reference if needed, but not exposing name/email
    rating: int
    category: FeedbackCategory
    message: str
    metadata: FeedbackMetadata
    user_context: FeedbackUserContext
    created_at: datetime
    read: bool = False # For admin to mark as read
