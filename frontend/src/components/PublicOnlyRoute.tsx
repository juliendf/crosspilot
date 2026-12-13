import React from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useConfig } from '../context/ConfigContext';

const PublicOnlyRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
    const { currentUser, loading } = useAuth();
    const { config, configLoading } = useConfig();

    // Single-user mode has no login screen — /login and /signup redirect to /app.
    if (!configLoading && config?.authMode === 'none') {
        return <Navigate to="/app" replace />;
    }

    // First-run setup: no user exists yet (authMode=local) — go to the wizard.
    if (!configLoading && config?.needsSetup && config.authMode === 'local') {
        return <Navigate to="/setup" replace />;
    }

    if (loading || configLoading) {
        return <div className="min-h-screen bg-black flex items-center justify-center text-white">Loading...</div>;
    }

    if (currentUser) {
        return <Navigate to="/app" replace />;
    }

    return <>{children}</>;
};

export default PublicOnlyRoute;
