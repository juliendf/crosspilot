import axios from 'axios';

import apiClient from './apiClient';
import {
    SessionGenerateRequest,
    SessionGenerateResponse,
    SessionUpdateRequest,
    SessionUpdateResponse,
    TrainingPlan,
    TrainingPlanGenerateRequest,
    TrainingPlanSummary,
} from '../types';

interface TrainingPlanErrorDetail {
    error_code?: string;
    message?: string;
}

/**
 * Structured error surfaced by the training plan endpoints.
 * Carries the backend `error_code` and the HTTP status so callers can branch
 * on 429 (weekly quota) and 409 (free-tier active-plan limit).
 */
export class TrainingPlanApiError extends Error {
    constructor(
        message: string,
        public readonly errorCode: string,
        public readonly status?: number
    ) {
        super(message);
        this.name = 'TrainingPlanApiError';
    }
}

function toTrainingPlanError(error: unknown, fallback: string): TrainingPlanApiError {
    if (error instanceof TrainingPlanApiError) return error;

    const detail = axios.isAxiosError(error)
        ? (error.response?.data?.detail as TrainingPlanErrorDetail | string | undefined)
        : undefined;
    const status = axios.isAxiosError(error) ? error.response?.status : undefined;

    if (typeof detail === 'string') {
        return new TrainingPlanApiError(detail, 'internal_error', status);
    }

    const message = detail?.message
        ?? (error instanceof Error ? error.message : undefined)
        ?? fallback;
    return new TrainingPlanApiError(message, detail?.error_code ?? 'internal_error', status);
}

/**
 * Turn any training plan failure into a sentence a user can act on.
 * Quota (429) and active-plan cap (409) get dedicated copy.
 */
export function describeTrainingPlanError(error: unknown, fallback = 'Something went wrong. Please try again.'): string {
    const planError = toTrainingPlanError(error, fallback);

    if (planError.status === 429 || planError.errorCode === 'rate_limit_exceeded') {
        return 'Weekly generation limit reached. Plans and workouts share the same weekly quota — upgrade or try again next week.';
    }
    if (planError.status === 409 || planError.errorCode === 'active_plan_limit_reached') {
        return 'You already have an active training plan. The free tier allows one at a time — delete your current plan, or upgrade to build another.';
    }
    return planError.message;
}

/** Generate and store a plan skeleton. Costs one weekly generation slot. */
export const generateTrainingPlan = async (
    request: TrainingPlanGenerateRequest
): Promise<TrainingPlan> => {
    try {
        const response = await apiClient.post<TrainingPlan>('/api/training-plan/generate', request);
        return response.data;
    } catch (error: unknown) {
        throw toTrainingPlanError(error, 'Failed to generate your training plan. Please try again.');
    }
};

/** The caller's plan summaries, newest first. */
export const listTrainingPlans = async (): Promise<TrainingPlanSummary[]> => {
    try {
        const response = await apiClient.get<TrainingPlanSummary[]>('/api/training-plan/list');
        return response.data;
    } catch (error: unknown) {
        throw toTrainingPlanError(error, 'Failed to load your training plans.');
    }
};

/** Full plan (owner only). */
export const getTrainingPlan = async (planId: string): Promise<TrainingPlan> => {
    try {
        const response = await apiClient.get<TrainingPlan>(`/api/training-plan/${encodeURIComponent(planId)}`);
        return response.data;
    } catch (error: unknown) {
        throw toTrainingPlanError(error, 'Failed to load the training plan.');
    }
};

/** Delete a plan and its sessions subcollection (owner only). */
export const deleteTrainingPlan = async (planId: string): Promise<void> => {
    try {
        await apiClient.delete(`/api/training-plan/${encodeURIComponent(planId)}`);
    } catch (error: unknown) {
        throw toTrainingPlanError(error, 'Failed to delete the training plan.');
    }
};

/**
 * Generate (or return the cached) full workout for one plan session.
 * With `forceRegenerate = false` the backend serves a cached hit with no quota
 * cost; a cache miss consumes one weekly generation slot.
 */
export const generatePlanSession = async (
    planId: string,
    sessionId: string,
    forceRegenerate = false,
): Promise<SessionGenerateResponse> => {
    const body: SessionGenerateRequest = { forceRegenerate };
    try {
        const response = await apiClient.post<SessionGenerateResponse>(
            `/api/training-plan/${encodeURIComponent(planId)}/sessions/${encodeURIComponent(sessionId)}/generate`,
            body,
        );
        return response.data;
    } catch (error: unknown) {
        throw toTrainingPlanError(error, 'Failed to generate this session workout. Please try again.');
    }
};

/** Record status, perceived difficulty and/or notes for one plan session. */
export const updatePlanSession = async (
    planId: string,
    sessionId: string,
    payload: SessionUpdateRequest,
): Promise<SessionUpdateResponse> => {
    try {
        const response = await apiClient.patch<SessionUpdateResponse>(
            `/api/training-plan/${encodeURIComponent(planId)}/sessions/${encodeURIComponent(sessionId)}`,
            payload,
        );
        return response.data;
    } catch (error: unknown) {
        throw toTrainingPlanError(error, 'Failed to update this session. Please try again.');
    }
};
