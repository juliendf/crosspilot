import React from 'react';

export interface WorkoutRequest {
    preset?: string;
    structure?: string;
    intensity: number;
    customInstructions?: string;
    equipment?: string[];
    duration?: number;
    baseWorkout?: string;
}

/**
 * Snapshot of the form parameters captured at generation time.
 * Passed verbatim to POST /api/workouts/regenerate so the re-roll uses
 * the exact same inputs the user originally chose.
 */
export interface GenerationSnapshot {
    preset: string | null;
    structure: string | null;
    intensity: number;
    customInstructions: string;
    equipment: string[];
    duration: number;
    baseWorkout?: string;
    numberOfAthletes: number;
    /** Ordered list of markdownContent strings for all workouts generated in this session (oldest first). */
    previousWorkouts?: string[];
}

export interface PresetOption {
    id: string;
    label: string;
    description: string;
    promptSuffix: string;
    icon?: React.ReactNode;
    category?: 'endurance' | 'strength';
    features?: string[];
    focusMovements?: string[];
}

export type TimerType = 'FOR_TIME' | 'AMRAP' | 'EMOM' | 'TABATA';

export interface TimerConfig {
    type: TimerType;
    durationMinutes?: number; // For AMRAP or Time Cap
    intervalSeconds?: number; // For EMOM (usually 60) or Tabata work
    restSeconds?: number; // For Tabata rest
    transitionSeconds?: number; // For EMOM transition
    rounds?: number; // For EMOM total rounds
}

export interface GeneratedWorkout {
    id?: string;
    userId?: string;
    createdAt?: string;
    title: string;
    markdownContent: string;
    timerConfig: TimerConfig;
    coachNotes?: string;
    completed?: boolean;
    completedAt?: string;
    score?: string;
    rating?: number;
}

export interface WorkoutState {
    data: GeneratedWorkout | null;
    isLoading: boolean;
    error: string | null;
    errorCode?: string | null;
    errorAt?: string | null;
}

export interface WorkoutStreamPartial {
    title?: string;
    markdownContent?: string;
}

export interface ChatMessage {
    role: 'user' | 'model';
    text: string;
}

export interface ChatConfirmationProposal {
    message: string;
    summary: string;
    proposedWorkout: GeneratedWorkout;
    instruction: string;
    actions: Array<'apply' | 'keep' | 'retry'>;
}

export type ChatStreamEvent =
    | { type: 'text'; content: string }
    | { type: 'status'; content: string }
    | { type: 'workout_update'; data: GeneratedWorkout }
    | { type: 'confirmation_required'; message: string; summary: string; proposedWorkout: GeneratedWorkout; instruction: string; actions: Array<'apply' | 'keep' | 'retry'> };

export interface UsageStats {
    count: number;
    limit: number;
    weekStart: string;
}

export interface EngagementMetrics {
    totalWorkoutsGenerated: number;
    loginCount: number;
    lastLoginAt?: string;
    activeDaysLast30: number;
}

export interface UserProfile {
    id?: string;
    email?: string;
    name: string;
    age?: number;
    gender?: 'Male' | 'Female' | 'Other' | 'Prefer not to say';
    fitness_level: 'Beginner' | 'Intermediate' | 'Advanced' | 'Pro';
    additional_info?: string;
    tier?: 'free' | 'premium' | 'elite';
    role?: 'user' | 'admin';
    beta_approved?: boolean;
    usage?: UsageStats;
    engagement_metrics?: EngagementMetrics;

    // Training Goals & Context
    preferred_units?: 'metric' | 'imperial';
    primary_goal?: 'Weight Loss' | 'Muscle Gain' | 'Endurance' | 'Race Prep' | 'General Fitness' | 'Injury Recovery';
    target_race_date?: string;
    training_days_per_week?: number;
    preferred_session_duration?: number;

    // Physical Limitations & Injuries
    current_injuries?: string;
    movement_restrictions?: string[];
    medical_conditions?: string;

    // Experience & Strengths
    hyrox_experience?: 'Never competed' | '1-2 races' | '3-5 races' | '5+ races' | 'Elite';
    running_background?: 'Beginner' | 'Recreational' | 'Competitive' | 'Elite';
    strength_background?: 'Beginner' | 'Intermediate' | 'Advanced';
    weakest_station?: 'SkiErg' | 'Sled Push' | 'Sled Pull' | 'Burpee Broad Jump' | 'Rowing' | 'Farmers Carry' | 'Sandbag Lunges' | 'Wall Balls' | 'None';
    strongest_station?: 'SkiErg' | 'Sled Push' | 'Sled Pull' | 'Burpee Broad Jump' | 'Rowing' | 'Farmers Carry' | 'Sandbag Lunges' | 'Wall Balls' | 'None';
}

// --- Auth (local auth, replaces Firebase Auth) ---

/** Authenticated user as returned by /api/auth/* endpoints. */
export interface AuthUser {
    id: string;
    email?: string | null;
    name: string;
    role: 'user' | 'admin';
    tier: 'free' | 'premium' | 'elite';
    beta_approved: boolean;
}

/** Response of POST /api/auth/register and POST /api/auth/login. */
export interface AuthResponse {
    accessToken: string;
    tokenType: string;
    user: AuthUser;
}

/** Response of POST /api/auth/refresh. */
export interface TokenRefreshResponse {
    accessToken: string;
    tokenType: string;
}

/** Public, non-sensitive application configuration from GET /api/config. */
export interface PublicConfig {
    authMode: 'local' | 'none';
    allowRegistration: boolean;
    /** True when AUTH_MODE=none: every request is the single admin user. */
    insecureSingleUser: boolean;
    requireInviteCode: boolean;
    enableRateLimits: boolean;
    showLandingPage: boolean;
    allowUiAiConfig: boolean;
    needsSetup: boolean;
    aiProvider: string;
    version: string;
}

// --- Training plan (macrocycle) — mirrors backend/models/training_plan.py ---

export type SessionStatus = 'pending' | 'generated' | 'completed' | 'skipped';
export type PerceivedDifficulty = 'too_easy' | 'just_right' | 'too_hard';
export type PlanStatus = 'active' | 'completed' | 'archived';

export interface TrainingSessionBrief {
    sessionId: string;
    week: number;
    day: number;
    sessionLabel: string;
    focus: string;
    targetDurationMinutes: number;
    intensity: string;
    briefDescription: string;
    status: SessionStatus;
    perceivedDifficulty?: PerceivedDifficulty | null;
    notes?: string | null;
    completedAt?: string | null;
    hasWorkout: boolean;
}

export interface TrainingPlanWeek {
    weekNumber: number;
    phase: string;
    theme: string;
    sessions: TrainingSessionBrief[];
}

export interface TrainingPlan {
    planId: string;
    userId: string;
    goal: string;
    targetDate?: string | null;
    weeksTotal: number;
    trainingDaysPerWeek: number;
    status: PlanStatus;
    createdAt?: string | null;
    completedSessionsCount: number;
    totalSessionsCount: number;
    weeks: TrainingPlanWeek[];
}

export interface TrainingPlanSummary {
    planId: string;
    goal: string;
    targetDate?: string | null;
    weeksTotal: number;
    trainingDaysPerWeek: number;
    status: PlanStatus;
    createdAt?: string | null;
    completedSessionsCount: number;
    totalSessionsCount: number;
}

/** Request body for POST /api/training-plan/{planId}/sessions/{sessionId}/generate. */
export interface SessionGenerateRequest {
    /** When true, bypass the cached workout and generate a new one (costs quota). */
    forceRegenerate?: boolean;
}

/** Response for the session generate endpoint.
 *  `cached` is true when the stored workout was returned without a Gemini call
 *  (and without consuming weekly quota). */
export interface SessionGenerateResponse {
    sessionId: string;
    planId: string;
    week: number;
    day: number;
    sessionLabel: string;
    focus: string;
    targetDurationMinutes: number;
    intensity: string;
    briefDescription: string;
    status: SessionStatus;
    perceivedDifficulty?: PerceivedDifficulty | null;
    notes?: string | null;
    completedAt?: string | null;
    hasWorkout: boolean;
    workout?: GeneratedWorkout | null;
    cached: boolean;
}

/** Request body for PATCH /api/training-plan/{planId}/sessions/{sessionId}.
 *  At least one field must be provided; `notes: ""` clears stored notes. */
export interface SessionUpdateRequest {
    status?: SessionStatus;
    perceivedDifficulty?: PerceivedDifficulty;
    notes?: string;
}

/** Response for the session update endpoint, with recomputed plan counters. */
export interface SessionUpdateResponse {
    sessionId: string;
    planId: string;
    status: SessionStatus;
    perceivedDifficulty?: PerceivedDifficulty | null;
    notes?: string | null;
    completedAt?: string | null;
    completedSessionsCount: number;
    totalSessionsCount: number;
}

/** Plan counters recomputed by the backend after a session update. */
export interface PlanSessionCounters {
    completedSessionsCount: number;
    totalSessionsCount: number;
}

/** Request body for POST /api/training-plan/generate. */
export interface TrainingPlanGenerateRequest {
    goal: string;
    /** Plan length in weeks (2-12). Required unless targetDate is given. */
    weeksTotal?: number;
    /** ISO-8601 target/race date, 2-12 weeks out. */
    targetDate?: string;
    trainingDaysPerWeek: number;
    notes?: string;
}

// --- Admin AI settings (Phase 4 multi-provider) — mirrors backend admin routes ---

/** Active AI provider kind. */
export type AiProvider = 'gemini' | 'openai_compatible';

/** Three-way capability switch for endpoints that may or may not support a feature. */
export type AiCapabilityMode = 'auto' | 'true' | 'false';

/** Read view of the effective AI configuration (GET /api/admin/ai-settings). */
export interface AiSettings {
    provider: AiProvider;
    baseUrl: string;
    model: string;
    hasApiKey: boolean;
    apiKeyPreview: string | null;
    timeoutSeconds: number;
    supportsJsonMode: AiCapabilityMode;
    supportsTools: AiCapabilityMode;
    /** Where the effective values come from. */
    source: 'database' | 'env';
    /** False when ALLOW_UI_AI_CONFIG is disabled (SaaS mode). */
    editable: boolean;
}

/** Request body for PUT /api/admin/ai-settings and POST /api/admin/ai-settings/test. */
export interface AiSettingsUpdatePayload {
    provider: AiProvider;
    baseUrl: string;
    model: string;
    /** New API key to store. Omit to keep the existing key. */
    apiKey?: string;
    /** Explicitly remove the stored key. */
    clearApiKey?: boolean;
    timeoutSeconds: number;
    supportsJsonMode: AiCapabilityMode;
    supportsTools: AiCapabilityMode;
}

/** Response of POST /api/admin/ai-settings/test. */
export interface AiSettingsTestResult {
    ok: boolean;
    latencyMs: number;
    model: string;
    error?: string | null;
}

/** Response of POST /api/admin/ai-settings/models. */
export interface AiModelsListResult {
    ok: boolean;
    models: string[];
    error?: string | null;
}
