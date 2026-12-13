import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { useNavigate } from 'react-router-dom';
import { Bot, CheckCircle2, Cpu, Loader2 } from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useConfig } from '../context/ConfigContext';
import Button from './Button';
import AdminAiSettings from './AdminAiSettings';

/** Extracts the backend `detail` message from an Axios error, if any. */
const extractDetail = (error: unknown): string | undefined => {
    if (!axios.isAxiosError(error)) return undefined;
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string') return detail;
    if (detail && typeof detail === 'object' && 'message' in detail) {
        return String((detail as { message?: unknown }).message);
    }
    return error.message;
};

const inputClass = 'w-full p-3 rounded bg-cp-dark border border-gray-700 focus:border-cp-yellow focus:outline-none text-white';

/**
 * First-run setup wizard (authMode=local with zero users).
 * Step 1 creates the admin account, Step 2 optionally configures the AI
 * provider. Redirects to /app only from Step 1 — never once Step 2 is
 * mounted, because `needsSetup` already flipped to false after registration.
 */
const SetupWizard: React.FC = () => {
    const { config, configLoading, refreshConfig } = useConfig();
    const { register } = useAuth();
    const navigate = useNavigate();
    const [step, setStep] = useState<1 | 2>(1);

    // Step 1 state
    const [name, setName] = useState('');
    const [email, setEmail] = useState('');
    const [password, setPassword] = useState('');
    const [confirmPassword, setConfirmPassword] = useState('');
    const [error, setError] = useState('');
    const [creating, setCreating] = useState(false);

    /**
     * CRITICAL: only redirect to /app while step === 1. After Step 1 registers
     * the admin account, `refreshConfig()` flips `needsSetup` to false — an
     * unconditional redirect here would skip Step 2 entirely.
     */
    useEffect(() => {
        if (step !== 1 || configLoading || !config) return;
        if (!config.needsSetup || config.authMode === 'none') {
            navigate('/app', { replace: true });
        }
    }, [step, configLoading, config, navigate]);

    const handleCreateAdmin = async (e: React.FormEvent) => {
        e.preventDefault();
        if (password !== confirmPassword) {
            return setError('Passwords do not match');
        }
        if (password.length < 8) {
            return setError('Password must be at least 8 characters');
        }
        setError('');
        setCreating(true);
        try {
            // The first registered user is automatically assigned role="admin".
            await register(email, password, name);
            // Advance to Step 2 BEFORE refreshing config: refreshConfig() flips
            // `needsSetup` to false, and the Step 1 redirect guard would bounce
            // to /app and skip Step 2 entirely.
            if (config?.allowUiAiConfig) {
                setStep(2);
                void refreshConfig();
            } else {
                await refreshConfig();
                navigate('/app', { replace: true });
            }
        } catch (err: unknown) {
            setError(extractDetail(err) ?? 'Failed to create the admin account.');
        } finally {
            setCreating(false);
        }
    };

    const goToApp = () => navigate('/app', { replace: true });

    // Only the initial Step 1 load blocks the UI; a background refreshConfig()
    // during Step 2 must not unmount the AI configuration form.
    if (step === 1 && (configLoading || !config)) {
        return (
            <div className="min-h-screen bg-cp-dark flex items-center justify-center">
                <div className="w-8 h-8 border-2 border-cp-yellow border-t-transparent rounded-full animate-spin" />
            </div>
        );
    }

    return (
        <div className="min-h-screen flex items-center justify-center bg-cp-dark text-cp-text p-4">
            <div className="bg-cp-card p-6 sm:p-8 rounded-lg shadow-lg w-full max-w-xl border border-cp-yellow/20">
                {/* Progress indicator */}
                <div className="flex items-center justify-center gap-3 mb-6">
                    <span className={`flex items-center gap-1.5 text-sm font-bold ${step === 1 ? 'text-cp-yellow' : 'text-green-400'}`}>
                        {step === 1 ? <Cpu size={16} /> : <CheckCircle2 size={16} />}
                        1. Admin Account
                    </span>
                    <span className="h-px w-8 bg-zinc-700" />
                    <span className={`flex items-center gap-1.5 text-sm font-bold ${step === 2 ? 'text-cp-yellow' : 'text-zinc-600'}`}>
                        <Bot size={16} />
                        2. AI Provider
                    </span>
                </div>

                {step === 1 ? (
                    <>
                        <h2 className="text-3xl font-bold mb-2 text-center text-cp-yellow">Welcome to CrossPilot</h2>
                        <p className="text-sm text-zinc-400 text-center mb-6">
                            Create the administrator account to finish setting up your instance.
                        </p>
                        {error && <div className="bg-red-500/20 text-red-400 p-3 rounded mb-4">{error}</div>}
                        <form onSubmit={handleCreateAdmin} className="space-y-4">
                            <div>
                                <label className="block text-sm font-medium mb-1">Display Name</label>
                                <input
                                    type="text"
                                    value={name}
                                    onChange={(e) => setName(e.target.value)}
                                    autoComplete="name"
                                    required
                                    className={inputClass}
                                />
                            </div>
                            <div>
                                <label className="block text-sm font-medium mb-1">Email</label>
                                <input
                                    type="email"
                                    value={email}
                                    onChange={(e) => setEmail(e.target.value)}
                                    autoComplete="email"
                                    required
                                    className={inputClass}
                                />
                            </div>
                            <div>
                                <label className="block text-sm font-medium mb-1">Password</label>
                                <input
                                    type="password"
                                    value={password}
                                    onChange={(e) => setPassword(e.target.value)}
                                    autoComplete="new-password"
                                    required
                                    minLength={8}
                                    className={inputClass}
                                />
                            </div>
                            <div>
                                <label className="block text-sm font-medium mb-1">Confirm Password</label>
                                <input
                                    type="password"
                                    value={confirmPassword}
                                    onChange={(e) => setConfirmPassword(e.target.value)}
                                    autoComplete="new-password"
                                    required
                                    minLength={8}
                                    className={inputClass}
                                />
                            </div>
                            <Button type="submit" disabled={creating} className="w-full justify-center">
                                {creating ? <Loader2 size={16} className="animate-spin" /> : null}
                                {creating ? 'Creating Account...' : 'Create Admin Account'}
                            </Button>
                        </form>
                    </>
                ) : (
                    <>
                        <h2 className="text-2xl font-bold mb-2 text-center text-cp-yellow">Configure Your AI Provider</h2>
                        <p className="text-sm text-zinc-400 text-center mb-6">
                            Optional — configure Gemini or any OpenAI-compatible endpoint. You can change this later in the admin dashboard.
                        </p>
                        <AdminAiSettings embedded onAfterSave={goToApp} onSkip={goToApp} />
                    </>
                )}
            </div>
        </div>
    );
};

export default SetupWizard;
