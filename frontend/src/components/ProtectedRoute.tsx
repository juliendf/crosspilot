import React from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useConfig } from '../context/ConfigContext';
import BetaCodeEntry from './BetaCodeEntry';

const ProtectedRoute: React.FC<{ children: React.ReactNode; adminOnly?: boolean }> = ({ children, adminOnly = false }) => {
    const { currentUser, loading, isAdmin, userProfile } = useAuth();
    const { config, configLoading } = useConfig();

    // Wait for both auth and config so requireInviteCode is always resolved
    // before choosing between children and the beta gate.
    if (loading || configLoading) {
        return <div className="min-h-screen bg-black flex items-center justify-center text-white">Loading...</div>;
    }

    if (!currentUser) {
        return <Navigate to="/login" />;
    }

    // Beta gate only applies when the deployment enables invite codes.
    if (config?.requireInviteCode && !userProfile?.beta_approved) {
        return <BetaCodeEntry />;
    }

    if (adminOnly && !isAdmin) {
        return <Navigate to="/app" />;
    }

    return <>{children}</>;
};

export default ProtectedRoute;
