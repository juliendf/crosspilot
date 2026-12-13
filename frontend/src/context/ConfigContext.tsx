import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { PublicConfig } from '../types';
import { fetchPublicConfig } from '../services/authService';

interface ConfigContextType {
    /** Public, non-sensitive app config from GET /api/config (null until fetched or on failure). */
    config: PublicConfig | null;
    /** True while the initial config fetch is in flight. */
    configLoading: boolean;
    /** Force a re-fetch of the public config (e.g. after registration or admin changes). */
    refreshConfig: () => Promise<void>;
}

const ConfigContext = createContext<ConfigContextType>({
    config: null,
    configLoading: true,
    refreshConfig: async () => { },
});

// eslint-disable-next-line react-refresh/only-export-components -- context hook is intentionally co-located with its provider
export const useConfig = () => useContext(ConfigContext);

/**
 * Fetches the public application configuration once at startup, before
 * AuthProvider runs its bootstrap, so auth and route gating can react to
 * runtime flags (authMode, enableRateLimits, showLandingPage, ...).
 */
export const ConfigProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
    const [config, setConfig] = useState<PublicConfig | null>(null);
    const [configLoading, setConfigLoading] = useState(true);

    const load = useCallback(async (force: boolean) => {
        setConfigLoading(true);
        try {
            const next = await fetchPublicConfig(force);
            setConfig(next);
        } catch (error) {
            console.error('Failed to load public config', error);
        } finally {
            setConfigLoading(false);
        }
    }, []);

    useEffect(() => {
        void load(false);
    }, [load]);

    const refreshConfig = useCallback(async () => {
        await load(true);
    }, [load]);

    const value = useMemo(
        () => ({ config, configLoading, refreshConfig }),
        [config, configLoading, refreshConfig]
    );

    return <ConfigContext.Provider value={value}>{children}</ConfigContext.Provider>;
};
