import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { AuthUser, PublicConfig, UserProfile } from '../types';
import {
    getMe,
    login as loginRequest,
    logout as logoutRequest,
    onAuthExpired,
    refreshAccessToken,
    register as registerRequest,
} from '../services/authService';
import { getUserProfile } from '../services/userService';
import { useConfig } from './ConfigContext';

const PROFILE_CACHE_PREFIX = 'cp:profile:';

function readCachedProfile(uid: string): UserProfile | null {
    try {
        const raw = sessionStorage.getItem(`${PROFILE_CACHE_PREFIX}${uid}`);
        return raw ? (JSON.parse(raw) as UserProfile) : null;
    } catch {
        return null;
    }
}

function writeCachedProfile(uid: string, profile: UserProfile | null): void {
    try {
        if (profile) {
            sessionStorage.setItem(`${PROFILE_CACHE_PREFIX}${uid}`, JSON.stringify(profile));
        } else {
            sessionStorage.removeItem(`${PROFILE_CACHE_PREFIX}${uid}`);
        }
    } catch {
        // Ignore storage quota / private mode errors
    }
}

function clearCachedProfiles(): void {
    try {
        const keysToRemove: string[] = [];
        for (let i = 0; i < sessionStorage.length; i++) {
            const key = sessionStorage.key(i);
            if (key?.startsWith(PROFILE_CACHE_PREFIX)) {
                keysToRemove.push(key);
            }
        }
        keysToRemove.forEach((key) => sessionStorage.removeItem(key));
    } catch {
        // Ignore storage errors
    }
}

interface AuthContextType {
    currentUser: AuthUser | null;
    userProfile: UserProfile | null;
    setUserProfile: React.Dispatch<React.SetStateAction<UserProfile | null>>;
    loading: boolean;
    refreshProfile: () => Promise<void>;
    isAdmin: boolean;
    authConfig: PublicConfig | null;
    login: (email: string, password: string) => Promise<AuthUser>;
    register: (email: string, password: string, name: string, inviteCode?: string) => Promise<AuthUser>;
    logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType>({
    currentUser: null,
    userProfile: null,
    setUserProfile: () => { },
    loading: true,
    refreshProfile: async () => { },
    isAdmin: false,
    authConfig: null,
    login: async () => { throw new Error('AuthProvider not mounted'); },
    register: async () => { throw new Error('AuthProvider not mounted'); },
    logout: async () => { },
});

// eslint-disable-next-line react-refresh/only-export-components -- context hook is intentionally co-located with its provider
export const useAuth = () => useContext(AuthContext);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
    // Config is provided by ConfigProvider (mounted above AuthProvider in App.tsx).
    const { config, configLoading } = useConfig();
    const [currentUser, setCurrentUser] = useState<AuthUser | null>(null);
    const [userProfile, setUserProfileState] = useState<UserProfile | null>(null);
    const [loading, setLoading] = useState(true);
    const [authConfig, setAuthConfig] = useState<PublicConfig | null>(null);
    // Mirror of currentUser kept in sync synchronously so in-flight guards
    // (profile fetches) see the latest identity without waiting for React state.
    const currentUserRef = useRef<AuthUser | null>(null);
    // Auth bootstrap runs exactly once, after the initial config fetch settles.
    const hasBootstrappedRef = useRef(false);

    const updateCurrentUser = useCallback((user: AuthUser | null) => {
        currentUserRef.current = user;
        setCurrentUser(user);
    }, []);

    const isAdmin = useMemo(() => {
        return userProfile?.role === 'admin' || currentUser?.role === 'admin';
    }, [userProfile, currentUser]);

    const setUserProfile: React.Dispatch<React.SetStateAction<UserProfile | null>> = useCallback((updater) => {
        setUserProfileState((prev) => {
            const next = typeof updater === 'function' ? updater(prev) : updater;
            const uid = currentUserRef.current?.id;
            if (uid) {
                writeCachedProfile(uid, next);
            }
            return next;
        });
    }, []);

    const fetchProfile = useCallback(async (uid?: string) => {
        const targetUid = uid ?? currentUserRef.current?.id;
        if (!targetUid) return;
        try {
            const profile = await getUserProfile();
            // Guard against sign-out or account switch while the request was in flight
            if (currentUserRef.current?.id !== targetUid) return;
            setUserProfileState(profile);
            writeCachedProfile(targetUid, profile);
        } catch (error) {
            console.error("Failed to fetch user profile", error);
            if (currentUserRef.current?.id !== targetUid) return;
            // Keep cached profile if present when background refresh fails
            setUserProfileState((prev) => prev ?? null);
        }
    }, []);

    /** Set the authenticated user and hydrate its profile (with session cache). */
    const loadUser = useCallback(async (user: AuthUser) => {
        updateCurrentUser(user);
        const cached = readCachedProfile(user.id);
        if (cached) {
            setUserProfileState(cached);
            // Refresh profile + usage stats in the background
            void fetchProfile(user.id);
        } else {
            await fetchProfile(user.id);
        }
    }, [updateCurrentUser, fetchProfile]);

    useEffect(() => {
        // End the session when a token refresh fails after a 401 (expired/revoked
        // refresh cookie). No-op in single-user mode (no session to end).
        return onAuthExpired(() => {
            if (authConfig?.authMode === 'none') return;
            updateCurrentUser(null);
            setUserProfileState(null);
            clearCachedProfiles();
        });
    }, [authConfig, updateCurrentUser]);

    // Keep authConfig in sync with the shared config so existing useAuth()
    // consumers keep working seamlessly.
    useEffect(() => {
        if (config) {
            setAuthConfig(config);
        }
    }, [config]);

    useEffect(() => {
        // Wait for the initial config fetch before running auth bootstrap.
        if (configLoading || hasBootstrappedRef.current) return;
        hasBootstrappedRef.current = true;
        // Only true on unmount — never on effect re-runs, so a config refresh
        // cannot cancel an in-flight bootstrap.
        let unmounted = false;

        const bootstrap = async () => {
            try {
                if (config?.authMode === 'none') {
                    // Single-user mode: resolve the implicit local user, no login screen.
                    const me = await getMe();
                    if (!unmounted) await loadUser(me);
                } else {
                    // Local auth mode: try to restore the session via the refresh cookie.
                    const token = await refreshAccessToken();
                    if (token) {
                        const me = await getMe();
                        if (!unmounted) await loadUser(me);
                    } else if (!unmounted) {
                        updateCurrentUser(null);
                        setUserProfileState(null);
                        clearCachedProfiles();
                    }
                }
            } catch (error) {
                console.error('Auth bootstrap failed', error);
                if (!unmounted) {
                    updateCurrentUser(null);
                    setUserProfileState(null);
                    clearCachedProfiles();
                }
            } finally {
                if (!unmounted) setLoading(false);
            }
        };

        void bootstrap();
        return () => {
            unmounted = true;
        };
        // Bootstrap runs once, gated on the initial config load.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [configLoading]);

    const refreshProfile = useCallback(async () => {
        await fetchProfile();
    }, [fetchProfile]);

    const login = useCallback(async (email: string, password: string) => {
        const user = await loginRequest(email, password);
        await loadUser(user);
        return user;
    }, [loadUser]);

    const register = useCallback(async (email: string, password: string, name: string, inviteCode?: string) => {
        const user = await registerRequest(email, password, name, inviteCode);
        await loadUser(user);
        return user;
    }, [loadUser]);

    const logout = useCallback(async () => {
        try {
            await logoutRequest();
        } catch (error) {
            console.error('Logout failed', error);
        }
        updateCurrentUser(null);
        setUserProfileState(null);
        clearCachedProfiles();
    }, [updateCurrentUser]);

    const value = useMemo(() => ({
        currentUser,
        userProfile,
        setUserProfile,
        loading,
        refreshProfile,
        isAdmin,
        authConfig,
        login,
        register,
        logout
    }), [currentUser, userProfile, setUserProfile, loading, refreshProfile, isAdmin, authConfig, login, register, logout]);

    return (
        <AuthContext.Provider value={value}>
            {children}
        </AuthContext.Provider>
    );
};
