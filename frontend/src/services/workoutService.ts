
import axios from 'axios';
import apiClient, { API_BASE_URL } from './apiClient';
import { getAccessToken, getCachedPublicConfig, notifyAuthExpired, refreshAccessToken } from './authService';
import {
    ChatMessage,
    ChatStreamEvent,
    GeneratedWorkout,
    GenerationSnapshot,
    WorkoutStreamPartial,
} from '../types';

interface WorkoutErrorDetail {
    error_code?: string;
    message?: string;
}

export class WorkoutApiError extends Error {
    constructor(message: string, public readonly errorCode: string) {
        super(message);
        this.name = 'WorkoutApiError';
    }
}

type WorkoutStreamEvent =
    | { type: 'partial'; title?: string; markdownContent?: string }
    | { type: 'workout'; data: GeneratedWorkout }
    | { type: 'error'; error_code?: string; message?: string };

/**
 * Resolve a bearer token for raw `fetch` calls.
 * Falls back to a single silent refresh; returns null when unauthenticated
 * (allowed when authMode === 'none', where the backend resolves the local user).
 */
const getBearerToken = async (): Promise<string | null> => {
    const token = getAccessToken();
    if (token) return token;
    if (getCachedPublicConfig()?.authMode === 'none') return null;
    return refreshAccessToken();
};

/**
 * `fetch` wrapper for authenticated SSE endpoints:
 * attaches the bearer token and, on HTTP 401 (local auth mode only), retries
 * once with a freshly refreshed access token. Calls notifyAuthExpired() when
 * the refresh fails so AuthContext can end the session.
 */
const authorizedFetch = async (path: string, init: RequestInit = {}): Promise<Response> => {
    const token = await getBearerToken();
    const headers = new Headers(init.headers);
    headers.set('Content-Type', 'application/json');
    if (token) {
        headers.set('Authorization', `Bearer ${token}`);
    }

    let response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
    if (response.status === 401 && getCachedPublicConfig()?.authMode !== 'none') {
        const refreshed = await refreshAccessToken();
        if (refreshed) {
            headers.set('Authorization', `Bearer ${refreshed}`);
            response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
        } else {
            notifyAuthExpired();
        }
    }
    return response;
};

async function* parseSseStream<T>(body: ReadableStream<Uint8Array>): AsyncGenerator<T, void, void> {
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let reading = true;

    while (reading) {
        const { done, value } = await reader.read();
        if (done) {
            reading = false;
            break;
        }

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
            if (!line.startsWith('data: ')) continue;
            const raw = line.slice(6);
            if (raw === '[DONE]') return;
            try {
                yield JSON.parse(raw) as T;
            } catch (e) {
                console.error('Error parsing SSE data', e);
            }
        }
    }
}

export const generateWorkoutStream = async (
    preset: string | null,
    structure: string | null,
    intensity: number,
    customInstructions: string,
    equipment: string[] = [],
    duration: number = 60,
    baseWorkout?: string,
    numberOfAthletes: number = 1,
    onPartial?: (partial: WorkoutStreamPartial) => void
): Promise<GeneratedWorkout> => {
    const response = await authorizedFetch('/api/workouts/generate/stream', {
        method: 'POST',
        body: JSON.stringify({
            preset,
            structure,
            intensity,
            customInstructions,
            equipment,
            duration,
            baseWorkout,
            numberOfAthletes,
        }),
    });

    if (!response.ok) {
        let message = 'Failed to generate workout. Please try again.';
        let errorCode = 'internal_error';
        try {
            const data = await response.json();
            const detail = data?.detail as WorkoutErrorDetail | string | undefined;
            if (typeof detail === 'string') {
                message = detail;
            } else if (detail) {
                message = detail.message ?? message;
                errorCode = detail.error_code ?? errorCode;
            }
        } catch {
            // Keep default error message
        }
        throw new WorkoutApiError(message, errorCode);
    }

    if (!response.body) {
        throw new WorkoutApiError('No response body', 'internal_error');
    }

    let finalWorkout: GeneratedWorkout | null = null;
    for await (const parsed of parseSseStream<WorkoutStreamEvent>(response.body)) {
        if (parsed.type === 'partial') {
            onPartial?.({ title: parsed.title, markdownContent: parsed.markdownContent });
        } else if (parsed.type === 'workout') {
            finalWorkout = parsed.data;
        } else if (parsed.type === 'error') {
            throw new WorkoutApiError(
                parsed.message ?? 'Failed to generate workout. Please try again.',
                parsed.error_code ?? 'internal_error'
            );
        }
    }

    if (finalWorkout) return finalWorkout;
    throw new WorkoutApiError('Stream ended without a workout.', 'internal_error');
};

export const generateWorkout = async (
    preset: string | null,
    structure: string | null, // Changed from TimerType | null
    intensity: number,
    customInstructions: string,
    equipment: string[] = [],
    duration: number = 60,
    baseWorkout?: string,
    numberOfAthletes: number = 1
): Promise<GeneratedWorkout> => {
    try {
        const response = await apiClient.post<GeneratedWorkout>('/api/workouts/generate', {
            preset,
            structure,
            intensity,
            customInstructions,
            equipment,
            duration,
            baseWorkout,
            numberOfAthletes
        });

        return response.data;
    } catch (error: unknown) {
        // FastAPI wraps structured errors as { detail: { error_code, message } }
        const detail = axios.isAxiosError(error)
            ? (error.response?.data?.detail as WorkoutErrorDetail | string | undefined)
            : undefined;
        const message = (typeof detail === 'string' ? detail : detail?.message)
            ?? (error instanceof Error ? error.message : undefined)
            ?? 'Failed to generate workout. Please try again.';
        const errorCode = (typeof detail === 'string' ? undefined : detail?.error_code) ?? 'internal_error';
        console.error('Error generating workout:', detail ?? error);
        throw new WorkoutApiError(message, errorCode);
    }
};

/**
 * Re-roll a workout using the same parameters captured at initial generation time.
 *
 * @param sessionId  Client-generated UUID that groups this session's generations.
 * @param snapshot   The frozen form state captured when the session started.
 */
export const regenerateWorkout = async (
    sessionId: string,
    snapshot: GenerationSnapshot
): Promise<GeneratedWorkout> => {
    try {
        const response = await apiClient.post<GeneratedWorkout>('/api/workouts/regenerate', {
            sessionId,
            preset: snapshot.preset,
            structure: snapshot.structure,
            intensity: snapshot.intensity,
            customInstructions: snapshot.customInstructions,
            equipment: snapshot.equipment,
            duration: snapshot.duration,
            baseWorkout: snapshot.baseWorkout,
            numberOfAthletes: snapshot.numberOfAthletes,
            previousWorkouts: snapshot.previousWorkouts,
        });
        return response.data;
    } catch (error: unknown) {
        const detail = axios.isAxiosError(error)
            ? (error.response?.data?.detail as WorkoutErrorDetail | string | undefined)
            : undefined;
        const message = (typeof detail === 'string' ? detail : detail?.message)
            ?? (error instanceof Error ? error.message : undefined)
            ?? 'Failed to regenerate workout. Please try again.';
        const errorCode = (typeof detail === 'string' ? undefined : detail?.error_code) ?? 'internal_error';
        console.error('Error regenerating workout:', detail ?? error);
        throw new WorkoutApiError(message, errorCode);
    }
};

const MAX_CHAT_MESSAGE_CHARS = 1000;
const MAX_CHAT_HISTORY_MESSAGES = 20;
const MAX_CHAT_CONTEXT_CHARS = 10000;

/** Trim workout context if needed so serialized JSON stays below backend ChatRequest cap. */
const fitChatContext = (workout: GeneratedWorkout): GeneratedWorkout => {
    if (JSON.stringify(workout).length <= MAX_CHAT_CONTEXT_CHARS) return workout;
    const trimmed = { ...workout, coachNotes: workout.coachNotes?.slice(0, 500) };
    const excess = JSON.stringify(trimmed).length - MAX_CHAT_CONTEXT_CHARS;
    if (excess > 0 && trimmed.markdownContent) {
        trimmed.markdownContent = trimmed.markdownContent.slice(
            0,
            Math.max(200, trimmed.markdownContent.length - excess - 64)
        );
    }
    return trimmed;
};

export const createCoachChat = (workoutData: GeneratedWorkout) => {
    return {
        sendMessageStream: async ({ message, history }: { message: string, history: ChatMessage[] }) => {
            const safeHistory = history
                .filter((m) => m.text && m.text.trim().length > 0)
                .slice(-MAX_CHAT_HISTORY_MESSAGES)
                .map((m) => ({
                    role: m.role,
                    text: m.text.slice(0, MAX_CHAT_MESSAGE_CHARS),
                }));
            const response = await authorizedFetch('/api/chat/message', {
                method: 'POST',
                body: JSON.stringify({
                    workoutId: (workoutData.id || "current").slice(0, 128),
                    message: message.trim().slice(0, MAX_CHAT_MESSAGE_CHARS),
                    context: fitChatContext(workoutData),
                    history: safeHistory,
                })
            });

            if (!response.ok) {
                const errorText = await response.text();
                throw new Error(`Chat error: ${response.status} ${response.statusText} - ${errorText}`);
            }

            if (!response.body) throw new Error("No response body");

            const body = response.body;
            return {
                async *[Symbol.asyncIterator](): AsyncGenerator<ChatStreamEvent, void, void> {
                    yield* parseSseStream<ChatStreamEvent>(body);
                }
            };
        }
    };
};

export const getUserHistory = async (limit: number = 20): Promise<GeneratedWorkout[]> => {
    try {
        const response = await apiClient.get<GeneratedWorkout[]>('/api/workouts/history', {
            params: { limit },
        });
        return response.data;
    } catch (error) {
        console.error('Error fetching history:', error);
        throw error;
    }
};

export const getWorkoutById = async (id: string): Promise<GeneratedWorkout> => {
    try {
        const response = await apiClient.get<GeneratedWorkout>(`/api/workouts/${id}`);
        return response.data;
    } catch (error) {
        console.error('Error fetching workout:', error);
        throw error;
    }
};

/**
 * Fields the bounded write endpoints accept. Server-side write models use
 * `extra="forbid"`, so any other field (id, userId, createdAt) would make the
 * request fail with 422 — strip them before posting.
 */
const WORKOUT_WRITE_FIELDS = [
    'title',
    'markdownContent',
    'timerConfig',
    'coachNotes',
    'completed',
    'completedAt',
    'score',
    'rating',
] as const;

const pickWriteFields = (
    workout: GeneratedWorkout
): Pick<GeneratedWorkout, (typeof WORKOUT_WRITE_FIELDS)[number]> => {
    const result = {} as Pick<GeneratedWorkout, (typeof WORKOUT_WRITE_FIELDS)[number]>;
    for (const field of WORKOUT_WRITE_FIELDS) {
        if (workout[field] !== undefined) {
            // Narrowing cannot know these keys exist on GeneratedWorkout.
            (result as Record<string, unknown>)[field] = workout[field];
        }
    }
    return result;
};

export const saveWorkout = async (workout: GeneratedWorkout): Promise<string> => {
    try {
        const response = await apiClient.post<{ id: string }>(
            '/api/workouts/save',
            pickWriteFields(workout)
        );
        return response.data.id;
    } catch (error) {
        console.error('Error saving workout:', error);
        throw error;
    }
};

export const shareWorkout = async (workout: GeneratedWorkout): Promise<{ shareId: string; shareUrl: string }> => {
    try {
        const response = await apiClient.post<{ shareId: string; shareUrl: string }>(
            '/api/workouts/share',
            { ...pickWriteFields(workout), id: workout.id }
        );
        return response.data;
    } catch (error) {
        console.error('Error sharing workout:', error);
        throw error;
    }
};

export const getSharedWorkout = async (shareId: string): Promise<GeneratedWorkout> => {
    const response = await fetch(`${API_BASE_URL}/api/workouts/shared/${shareId}`);
    if (!response.ok) throw new Error('Shared workout not found');
    const data = await response.json();
    return data.workout as GeneratedWorkout;
};

export const deleteWorkout = async (id: string): Promise<void> => {
    try {
        await apiClient.delete(`/api/workouts/${id}`);
    } catch (error) {
        console.error('Error deleting workout:', error);
        throw error;
    }
};

export const getDailyWod = async (): Promise<GeneratedWorkout | null> => {
    try {
        const response = await apiClient.get<{ workout: GeneratedWorkout }>('/api/wods/today');
        return response.data.workout;
    } catch (error) {
        // Quietly fail for 404s (no WOD today)
        return null;
    }
};
