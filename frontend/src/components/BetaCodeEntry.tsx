import React, { useState } from 'react';
import axios from 'axios';
import { useAuth } from '../context/AuthContext';
import { validateBetaCode } from '../services/userService';

const BetaCodeEntry: React.FC = () => {
    const [code, setCode] = useState('');
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);
    const [success, setSuccess] = useState(false);
    const { refreshProfile } = useAuth();

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setError('');
        setLoading(true);

        try {
            await validateBetaCode(code);
            setSuccess(true);
            await refreshProfile(); // Refresh to get updated beta_approved
        } catch (err: unknown) {
            const detail = axios.isAxiosError(err)
                ? (err.response?.data?.detail as string | undefined)
                : undefined;
            setError(detail ?? 'Invalid code');
        } finally {
            setLoading(false);
        }
    };

    if (success) {
        return (
            <div className="min-h-screen bg-black flex items-center justify-center p-4">
                <div className="bg-zinc-900 rounded-lg p-8 max-w-md w-full border border-yellow-500/20 text-center">
                    <h2 className="text-2xl font-bold text-yellow-500 mb-4">Access Approved! 🎉</h2>
                    <p className="text-gray-300 mb-6">Welcome to CrossPilot Beta. Redirecting...</p>
                    <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-yellow-500 mx-auto"></div>
                </div>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-black flex items-center justify-center p-4">
            <div className="bg-zinc-900 rounded-lg p-8 max-w-md w-full border border-yellow-500/20">
                <h2 className="text-2xl font-bold text-yellow-500 mb-4 text-center">Beta Access Required</h2>
                <p className="text-gray-300 mb-6 text-center">
                    This app is in beta. Enter your access code to continue.
                </p>
                <form onSubmit={handleSubmit} className="space-y-4">
                    <input
                        type="text"
                        value={code}
                        onChange={(e) => setCode(e.target.value)}
                        placeholder="Enter beta code"
                        className="w-full px-4 py-3 bg-zinc-800 border border-zinc-700 rounded-lg text-white placeholder-gray-500 focus:outline-none focus:border-yellow-500"
                        required
                    />
                    {error && <p className="text-red-400 text-sm">{error}</p>}
                    <button
                        type="submit"
                        disabled={loading}
                        className="w-full bg-yellow-500 text-black py-3 rounded-lg font-semibold hover:bg-yellow-400 disabled:opacity-50"
                    >
                        {loading ? 'Validating...' : 'Submit Code'}
                    </button>
                </form>
            </div>
        </div>
    );
};

export default BetaCodeEntry;