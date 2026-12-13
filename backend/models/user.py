from pydantic import BaseModel, ConfigDict, Field
from typing import Literal, Optional, List
from enum import Enum

PreferredUnits = Literal["metric", "imperial"]

class UserRole(str, Enum):
    USER = "user"
    ADMIN = "admin"

class Gender(str, Enum):
    MALE = "Male"
    FEMALE = "Female"
    OTHER = "Other"
    PREFER_NOT_TO_SAY = "Prefer not to say"

class FitnessLevel(str, Enum):
    BEGINNER = "Beginner"
    INTERMEDIATE = "Intermediate"
    ADVANCED = "Advanced"
    PRO = "Pro"

class UserTier(str, Enum):
    FREE = "free"
    PREMIUM = "premium"
    ELITE = "elite"

class PrimaryGoal(str, Enum):
    WEIGHT_LOSS = "Weight Loss"
    MUSCLE_GAIN = "Muscle Gain"
    ENDURANCE = "Endurance"
    RACE_PREP = "Race Prep"
    GENERAL_FITNESS = "General Fitness"
    INJURY_RECOVERY = "Injury Recovery"

class HyroxExperience(str, Enum):
    NEVER_COMPETED = "Never competed"
    RACES_1_2 = "1-2 races"
    RACES_3_5 = "3-5 races"
    RACES_5_PLUS = "5+ races"
    ELITE = "Elite"

class RunningBackground(str, Enum):
    BEGINNER = "Beginner"
    RECREATIONAL = "Recreational"
    COMPETITIVE = "Competitive"
    ELITE = "Elite"

class StrengthBackground(str, Enum):
    BEGINNER = "Beginner"
    INTERMEDIATE = "Intermediate"
    ADVANCED = "Advanced"

class Station(str, Enum):
    SKI_ERG = "SkiErg"
    SLED_PUSH = "Sled Push"
    SLED_PULL = "Sled Pull"
    BURPEE_BROAD_JUMP = "Burpee Broad Jump"
    ROWING = "Rowing"
    FARMERS_CARRY = "Farmers Carry"
    SANDBAG_LUNGES = "Sandbag Lunges"
    WALL_BALLS = "Wall Balls"
    NONE = "None"

class UsageStats(BaseModel):
    count: int
    limit: int
    weekStart: str

class EngagementMetrics(BaseModel):
    totalWorkoutsGenerated: int = Field(default=0)
    loginCount: int = Field(default=0)
    lastLoginAt: Optional[str] = None
    activeDaysLast30: int = Field(default=0)

class UserProfile(BaseModel):
    id: Optional[str] = None
    email: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=100)
    age: Optional[int] = Field(None, ge=1, le=120)
    gender: Optional[Gender] = None
    fitness_level: FitnessLevel = Field(default=FitnessLevel.INTERMEDIATE)
    additional_info: Optional[str] = Field(None, max_length=400)
    tier: UserTier = Field(default=UserTier.FREE)
    
    # Role
    role: UserRole = Field(default=UserRole.USER)

    # Beta access
    beta_approved: bool = Field(default=False)

    usage: Optional[UsageStats] = None
    engagement_metrics: Optional[EngagementMetrics] = None

    # Training Goals & Context
    primary_goal: Optional[PrimaryGoal] = None
    target_race_date: Optional[str] = None
    training_days_per_week: Optional[int] = Field(None, ge=1, le=7)
    preferred_session_duration: Optional[int] = None # in minutes

    # Physical Limitations & Injuries
    current_injuries: Optional[str] = Field(None, max_length=200)
    movement_restrictions: Optional[list[str]] = None
    medical_conditions: Optional[str] = Field(None, max_length=200)

    # Experience & Strengths
    hyrox_experience: Optional[HyroxExperience] = None
    running_background: Optional[RunningBackground] = None
    strength_background: Optional[StrengthBackground] = None
    weakest_station: Optional[Station] = None
    strongest_station: Optional[Station] = None

    # Unit system used when writing weights/distances into workouts
    preferred_units: PreferredUnits = Field(default="metric")

class UserProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(None, min_length=1, max_length=100)
    age: Optional[int] = Field(None, ge=1, le=120)
    gender: Optional[Gender] = None
    fitness_level: Optional[FitnessLevel] = None
    additional_info: Optional[str] = Field(None, max_length=400)

    # Training Goals & Context
    primary_goal: Optional[PrimaryGoal] = None
    target_race_date: Optional[str] = None
    training_days_per_week: Optional[int] = Field(None, ge=1, le=7)
    preferred_session_duration: Optional[int] = None

    # Physical Limitations & Injuries
    current_injuries: Optional[str] = Field(None, max_length=200)
    movement_restrictions: Optional[list[str]] = None
    medical_conditions: Optional[str] = Field(None, max_length=200)

    # Experience & Strengths
    hyrox_experience: Optional[HyroxExperience] = None
    running_background: Optional[RunningBackground] = None
    strength_background: Optional[StrengthBackground] = None
    weakest_station: Optional[Station] = None
    strongest_station: Optional[Station] = None
    preferred_units: Optional[PreferredUnits] = None


class AdminUserProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(None, min_length=1, max_length=100)
    age: Optional[int] = Field(None, ge=1, le=120)
    gender: Optional[Gender] = None
    fitness_level: Optional[FitnessLevel] = None
    tier: Optional[UserTier] = None
    role: Optional[UserRole] = None
    additional_info: Optional[str] = Field(None, max_length=400)
    primary_goal: Optional[PrimaryGoal] = None
    target_race_date: Optional[str] = None
    training_days_per_week: Optional[int] = Field(None, ge=1, le=7)
    preferred_session_duration: Optional[int] = None
    current_injuries: Optional[str] = Field(None, max_length=200)
    movement_restrictions: Optional[list[str]] = None
    medical_conditions: Optional[str] = Field(None, max_length=200)
    hyrox_experience: Optional[HyroxExperience] = None
    running_background: Optional[RunningBackground] = None
    strength_background: Optional[StrengthBackground] = None
    weakest_station: Optional[Station] = None
    strongest_station: Optional[Station] = None
    preferred_units: Optional[PreferredUnits] = None
