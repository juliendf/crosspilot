import axios, { AxiosError, InternalAxiosRequestConfig } from 'axios';
import { getAccessToken, notifyAuthExpired, refreshAccessToken } from './authService';

/**
 * Base URL for all API calls. Empty string = same-origin relative `/api/...`
 * paths in production (frontend served behind the same origin as the API);
 * set VITE_API_URL for CORS-based local development.
 */
export const API_BASE_URL = import.meta.env.VITE_API_URL ?? '';

const apiClient = axios.create({
    baseURL: API_BASE_URL,
    headers: {
        'Content-Type': 'application/json',
    },
    withCredentials: true,
});

// Attach the in-memory access token to every request.
apiClient.interceptors.request.use((config) => {
    const token = getAccessToken();
    if (token) {
        config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
}, (error) => {
    return Promise.reject(error);
});

// Endpoints whose own 401 must never trigger a refresh cycle.
const AUTH_EXEMPT_PATHS = ['/api/auth/login', '/api/auth/register', '/api/auth/refresh'];

interface RetriableConfig extends InternalAxiosRequestConfig {
    _retried?: boolean;
}

// On 401: try a single token refresh, then retry the original request once.
apiClient.interceptors.response.use(
    (response) => response,
    async (error: AxiosError) => {
        const original = error.config as RetriableConfig | undefined;
        const url: string = original?.url ?? '';
        const isAuthExempt = AUTH_EXEMPT_PATHS.some((path) => url.includes(path));

        if (error.response?.status === 401 && original && !isAuthExempt && !original._retried) {
            original._retried = true;
            const token = await refreshAccessToken();
            if (token) {
                original.headers.set('Authorization', `Bearer ${token}`);
                return apiClient(original);
            }
            // Refresh failed (expired/revoked session): drop the stale token
            // and let AuthContext (subscribed via onAuthExpired) end the session.
            notifyAuthExpired();
        }

        return Promise.reject(error);
    }
);

export default apiClient;
