import React, { useState } from 'react';
import axios from 'axios';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import Button from './Button';

const Login: React.FC = () => {
    const { login, authConfig } = useAuth();
    const navigate = useNavigate();
    const [email, setEmail] = useState('');
    const [password, setPassword] = useState('');
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setError('');
        setLoading(true);
        try {
            await login(email, password);
            navigate('/app', { replace: true });
        } catch (err: unknown) {
            const detail = axios.isAxiosError(err)
                ? (err.response?.data?.detail as string | { message?: string } | undefined)
                : undefined;
            const message = typeof detail === 'string' ? detail : detail?.message;
            setError(message ?? 'Failed to log in. Please check your credentials.');
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="min-h-screen flex items-center justify-center bg-cp-dark text-cp-text p-4">
            <div className="bg-cp-card p-6 sm:p-8 rounded-lg shadow-lg w-full max-w-md border border-cp-yellow/20">
                <h2 className="text-3xl font-bold mb-6 text-center text-cp-yellow">Login</h2>
                {error && <div className="bg-red-500/20 text-red-400 p-3 rounded mb-4">{error}</div>}

                <form onSubmit={handleSubmit} className="space-y-4">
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
                            autoComplete="current-password"
                            required
                            className="w-full p-3 rounded bg-cp-dark border border-gray-700 focus:border-cp-yellow focus:outline-none text-white"
                        />
                    </div>
                    <Button type="submit" disabled={loading} className="w-full justify-center">
                        {loading ? 'Logging in...' : 'Log In'}
                    </Button>
                </form>
                {(!authConfig || authConfig.allowRegistration) && (
                    <div className="mt-4 text-center text-sm text-gray-400">
                        Need an account? <Link to="/signup" className="text-cp-yellow hover:underline">Sign Up</Link>
                    </div>
                )}
            </div>
        </div>
    );
};

export default Login;
