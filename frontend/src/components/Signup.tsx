import React, { useState } from 'react';
import axios from 'axios';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import Button from './Button';

const Signup: React.FC = () => {
    const { register, authConfig } = useAuth();
    const navigate = useNavigate();
    const [name, setName] = useState('');
    const [email, setEmail] = useState('');
    const [password, setPassword] = useState('');
    const [confirmPassword, setConfirmPassword] = useState('');
    const [inviteCode, setInviteCode] = useState('');
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        if (password !== confirmPassword) {
            return setError('Passwords do not match');
        }
        if (password.length < 8) {
            return setError('Password must be at least 8 characters');
        }
        setError('');
        setLoading(true);
        try {
            await register(email, password, name, inviteCode || undefined);
            navigate('/app', { replace: true });
        } catch (err: unknown) {
            const detail = axios.isAxiosError(err)
                ? (err.response?.data?.detail as string | { message?: string } | undefined)
                : undefined;
            const message = typeof detail === 'string' ? detail : detail?.message;
            setError(message ?? 'Failed to create account.');
        } finally {
            setLoading(false);
        }
    };

    // Config not loaded yet: assume registration is allowed (server still enforces it).
    const registrationDisabled = Boolean(authConfig && !authConfig.allowRegistration);
    const requireInviteCode = Boolean(authConfig?.requireInviteCode);

    return (
        <div className="min-h-screen flex items-center justify-center bg-cp-dark text-cp-text p-4">
            <div className="bg-cp-card p-6 sm:p-8 rounded-lg shadow-lg w-full max-w-md border border-cp-yellow/20">
                <h2 className="text-3xl font-bold mb-6 text-center text-cp-yellow">Sign Up</h2>
                {error && <div className="bg-red-500/20 text-red-400 p-3 rounded mb-4">{error}</div>}

                {registrationDisabled ? (
                    <div className="text-center text-sm text-gray-400 space-y-4">
                        <p>Registration is disabled by the administrator.</p>
                        <div>
                            Already have an account? <Link to="/login" className="text-cp-yellow hover:underline">Log In</Link>
                        </div>
                    </div>
                ) : (
                    <>
                        <form onSubmit={handleSubmit} className="space-y-4">
                            <div>
                                <label className="block text-sm font-medium mb-1">Name</label>
                                <input
                                    type="text"
                                    value={name}
                                    onChange={(e) => setName(e.target.value)}
                                    autoComplete="name"
                                    required
                                    className="w-full p-3 rounded bg-cp-dark border border-gray-700 focus:border-cp-yellow focus:outline-none text-white"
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
                                    className="w-full p-3 rounded bg-cp-dark border border-gray-700 focus:border-cp-yellow focus:outline-none text-white"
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
                                    className="w-full p-3 rounded bg-cp-dark border border-gray-700 focus:border-cp-yellow focus:outline-none text-white"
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
                                    className="w-full p-3 rounded bg-cp-dark border border-gray-700 focus:border-cp-yellow focus:outline-none text-white"
                                />
                            </div>
                            {requireInviteCode && (
                                <div>
                                    <label className="block text-sm font-medium mb-1">Invite Code</label>
                                    <input
                                        type="text"
                                        value={inviteCode}
                                        onChange={(e) => setInviteCode(e.target.value)}
                                        required
                                        className="w-full p-3 rounded bg-cp-dark border border-gray-700 focus:border-cp-yellow focus:outline-none text-white"
                                        placeholder="Required to create an account"
                                    />
                                </div>
                            )}
                            <Button type="submit" disabled={loading} className="w-full justify-center">
                                {loading ? 'Creating Account...' : 'Sign Up'}
                            </Button>
                        </form>
                        <div className="mt-4 text-center text-sm text-gray-400">
                            Already have an account? <Link to="/login" className="text-cp-yellow hover:underline">Log In</Link>
                        </div>
                    </>
                )}
            </div>
        </div>
    );
};

export default Signup;
