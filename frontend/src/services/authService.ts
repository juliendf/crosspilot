import axios from 'axios';
import apiClient from './apiClient';
import { AuthResponse, AuthUser, PublicConfig, TokenRefreshResponse } from '../types';

/**
 * Base URL for auth endpoints. Empty string = same-origin relative paths
 * in production (frontend served behind the same origin as the API).
 */
const API_BASE_URL = import.meta.env.VITE_API_URL ?? '';

/** Dedicated axios instance for auth/config endpoints (refresh cookie flows). */
const authHttp = axios.create({
    baseURL: API_BASE_URL,
    headers: {
        'Content-Type': 'application/json',
    },
    withCredentials: true,
});

// --- In-memory access token (never persisted to localStorage) ---

let accessToken: string | null = null;

export const getAccessToken = (): string | null => accessToken;

export const setAccessToken = (token: string | null): void => {
    accessToken = token;
};

// --- Single-flight refresh deduplication ---

let refreshPromise: Promise<string | null> | null = null;

// --- Auth-expired notification (refresh failure propagation) ---

type AuthExpiredCallback = () => void;
let authExpiredSubscribers: AuthExpiredCallback[] = [];

/**
 * Subscribe to session-expiry notifications fired when a token refresh fails
 * after a 401 (e.g. expired/revoked refresh cookie). Returns an unsubscribe fn.
 */
export const onAuthExpired = (callback: AuthExpiredCallback): (() => void) => {
    authExpiredSubscribers.push(callback);
    return () => {
        authExpiredSubscribers = authExpiredSubscribers.filter((fn) => fn !== callback);
    };
};

/** Clear the in-memory access token and notify subscribers that the session ended. */
export const notifyAuthExpired = (): void => {
    accessToken = null;
    for (const callback of [...authExpiredSubscribers]) {
        try {
            callback();
        } catch {
            // Subscriber errors must not break other subscribers
        }
    }
};

/**
 * Refresh the access token using the HttpOnly refresh cookie.
 * Parallel callers share a single in-flight request; resolves to null on failure.
 */
export const refreshAccessToken = async (): Promise<string | null> => {
    if (refreshPromise) return refreshPromise;
    refreshPromise = (async () => {
        try {
            const response = await authHttp.post<TokenRefreshResponse>('/api/auth/refresh');
            accessToken = response.data.accessToken;
            return accessToken;
        } catch {
            accessToken = null;
            notifyAuthExpired();
            return null;
        } finally {
            refreshPromise = null;
        }
    })();
    return refreshPromise;
};

// --- Public config (cached; non-sensitive) ---

let publicConfig: PublicConfig | null = null;

export const fetchPublicConfig = async (force = false): Promise<PublicConfig> => {
    if (publicConfig && !force) return publicConfig;
    const response = await axios.get<PublicConfig>(`${API_BASE_URL}/api/config`);
    publicConfig = response.data;
    return publicConfig;
};

/** Returns the cached public config, or null if it has not been fetched yet. */
export const getCachedPublicConfig = (): PublicConfig | null => publicConfig;

// --- Auth endpoints ---

export const register = async (
    email: string,
    password: string,
    name: string,
    inviteCode?: string
): Promise<AuthUser> => {
    const response = await authHttp.post<AuthResponse>('/api/auth/register', {
        email,
        password,
        name,
        ...(inviteCode ? { inviteCode } : {}),
    });
    setAccessToken(response.data.accessToken);
    return response.data.user;
};

export const login = async (email: string, password: string): Promise<AuthUser> => {
    const response = await authHttp.post<AuthResponse>('/api/auth/login', { email, password });
    setAccessToken(response.data.accessToken);
    return response.data.user;
};

export const logout = async (): Promise<void> => {
    try {
        await authHttp.post('/api/auth/logout');
    } finally {
        setAccessToken(null);
    }
};

/** Fetch the current user. Works unauthenticated when authMode === 'none'. */
export const getMe = async (): Promise<AuthUser> => {
    const headers: Record<string, string> = {};
    if (accessToken) {
        headers.Authorization = `Bearer ${accessToken}`;
    }
    const response = await authHttp.get<AuthUser>('/api/auth/me', { headers });
    return response.data;
};

export const changePassword = async (currentPassword: string, newPassword: string): Promise<void> => {
    // Routed through apiClient so an expired access token is refreshed
    // transparently on 401 before the retry (Bearer attached by interceptor).
    await apiClient.post('/api/auth/change-password', { currentPassword, newPassword });
};
