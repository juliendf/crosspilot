import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useConfig } from '../context/ConfigContext';
import { UserProfile } from '../types';
import Navbar from './Navbar';
import ConfirmationModal from './ConfirmationModal';
import EditUserModal from './EditUserModal';
import AnalyticsTab from './AnalyticsTab';
import AdminAiSettings from './AdminAiSettings';
import { Users, Edit2, Trash2, MessageSquare, Bug, Lightbulb, Settings, AlertCircle, Laptop, Smartphone, Monitor, TrendingUp, KeyRound, Copy, Check, X, Bot } from 'lucide-react';
import apiClient from '../services/apiClient';
import { Feedback, getAllFeedback, deleteFeedback } from '../services/feedbackService';

const AdminDashboard: React.FC = () => {
    const navigate = useNavigate();
    const { isAdmin } = useAuth();
    const { config } = useConfig();
    const [activeTab, setActiveTab] = useState<'users' | 'feedback' | 'analytics' | 'ai'>('users');
    
    // Users State
    const [users, setUsers] = useState<UserProfile[]>([]);
    const [loadingUsers, setLoadingUsers] = useState(true);
    const [userToEdit, setUserToEdit] = useState<UserProfile | null>(null);
    const [deletingUser, setDeletingUser] = useState<string | null>(null);
    const [userToDelete, setUserToDelete] = useState<{ id: string; name: string } | null>(null);
    const [resettingUserId, setResettingUserId] = useState<string | null>(null);
    const [userToReset, setUserToReset] = useState<UserProfile | null>(null);
    const [temporaryPassword, setTemporaryPassword] = useState<{ name: string; password: string } | null>(null);
    const [passwordCopied, setPasswordCopied] = useState(false);

    // Feedback State
    const [feedback, setFeedback] = useState<Feedback[]>([]);
    const [loadingFeedback, setLoadingFeedback] = useState(false);
    const [feedbackLoaded, setFeedbackLoaded] = useState(false);
    const [feedbackToDelete, setFeedbackToDelete] = useState<{ id: string } | null>(null);
    const [deletingFeedback, setDeletingFeedback] = useState<string | null>(null);
    const [feedbackFilter, setFeedbackFilter] = useState<string>('All');

    useEffect(() => {
        if (isAdmin) {
            fetchUsers();
        }
    }, [isAdmin]);

    const showFeedback = config?.showLandingPage === true;

    useEffect(() => {
        if (isAdmin && showFeedback && activeTab === 'feedback' && !feedbackLoaded) {
            fetchFeedback();
        }
    }, [isAdmin, showFeedback, activeTab, feedbackLoaded]);

    const handleLogout = async () => {
        navigate('/?logout=true');
    };

    const fetchUsers = async () => {
        setLoadingUsers(true);
        try {
            const response = await apiClient.get('/api/admin/users');
            setUsers(response.data);
        } catch (error) {
            console.error("Failed to fetch users", error);
        } finally {
            setLoadingUsers(false);
        }
    };

    const fetchFeedback = async () => {
        setLoadingFeedback(true);
        try {
            const data = await getAllFeedback();
            setFeedback(data);
            setFeedbackLoaded(true);
        } catch (error) {
            console.error("Failed to fetch feedback", error);
        } finally {
            setLoadingFeedback(false);
        }
    };

    const handleSaveUser = async (userId: string, data: Partial<UserProfile>) => {
        try {
            const response = await apiClient.put<UserProfile>(`/api/admin/users/${userId}`, data);
            setUsers(prev => prev.map(u => u.id === userId ? { ...u, ...response.data } : u));
            setUserToEdit(null);
        } catch (error) {
            console.error("Failed to save user", error);
        }
    };

    const initiateDelete = (user: UserProfile) => {
        setUserToDelete({ id: user.id!, name: user.name });
    };

    const initiateResetPassword = (user: UserProfile) => {
        if (!user.id) return;
        setUserToReset(user);
    };

    const executeResetPassword = async () => {
        const userId = userToReset?.id;
        if (!userId) return;
        const target = userToReset;
        setResettingUserId(userId);
        setPasswordCopied(false);
        try {
            const response = await apiClient.post<{ temporaryPassword: string }>(`/api/admin/users/${userId}/reset-password`);
            setUserToReset(null);
            setTemporaryPassword({ name: target.name, password: response.data.temporaryPassword });
        } catch (error) {
            console.error("Failed to reset password", error);
            alert(`Error: ${error}`);
        } finally {
            setResettingUserId(null);
        }
    };

    const copyTemporaryPassword = async () => {
        if (!temporaryPassword) return;
        try {
            await navigator.clipboard.writeText(temporaryPassword.password);
            setPasswordCopied(true);
            setTimeout(() => setPasswordCopied(false), 2000);
        } catch (error) {
            console.error("Failed to copy password", error);
        }
    };

    const executeDelete = async () => {
        if (!userToDelete) return;

        const userId = userToDelete.id;
        setDeletingUser(userId);

        try {
            await apiClient.delete(`/api/admin/users/${userId}`);
            setUsers(prev => prev.filter(u => u.id !== userId));
        } catch (error) {
            console.error("Failed to delete user", error);
            alert(`Error: ${error}`);
        } finally {
            setDeletingUser(null);
            setUserToDelete(null);
        }
    };

    const initiateDeleteFeedback = (id: string) => {
        setFeedbackToDelete({ id });
    };

    const executeDeleteFeedback = async () => {
        if (!feedbackToDelete) return;

        const id = feedbackToDelete.id;
        setDeletingFeedback(id);

        try {
            await deleteFeedback(id);
            setFeedback(prev => prev.filter(f => f.id !== id));
        } catch (error) {
            console.error("Failed to delete feedback", error);
            alert(`Error: ${error}`);
        } finally {
            setDeletingFeedback(null);
            setFeedbackToDelete(null);
        }
    };

    const getCategoryIcon = (category: string) => {
        switch (category) {
            case 'Bug Report': return <Bug size={16} className="text-red-400" />;
            case 'New Feature Request': return <Lightbulb size={16} className="text-yellow-400" />;
            case 'Change Existing Feature': return <Settings size={16} className="text-blue-400" />;
            case 'Technical Limitation': return <AlertCircle size={16} className="text-orange-400" />;
            default: return <MessageSquare size={16} className="text-zinc-400" />;
        }
    };

    const getDeviceIcon = (type?: string) => {
        switch (type) {
            case 'mobile': return <Smartphone size={14} />;
            case 'tablet': return <Monitor size={14} />; // Using Monitor as tablet icon replacement
            case 'desktop': return <Laptop size={14} />;
            default: return <Laptop size={14} />;
        }
    };

    const filteredFeedback = feedbackFilter === 'All' 
        ? feedback 
        : feedback.filter(item => item.category === feedbackFilter);

    if (!isAdmin) {
        return <div className="min-h-screen bg-black text-white flex items-center justify-center">Access Denied</div>;
    }

    return (
        <div className="min-h-screen bg-black text-white font-sans pt-20">
            <Navbar onLogout={handleLogout} />
            <div className="max-w-7xl mx-auto px-4 md:px-6 py-8">
                
                {/* Header & Tabs */}
                <div className="flex flex-col md:flex-row md:items-center justify-between mb-8 gap-4">
                    <h1 className="text-3xl font-bold text-cp-yellow">Admin Dashboard</h1>
                    <div className="flex bg-zinc-900 rounded-lg p-1 border border-zinc-800">
                        <button
                            onClick={() => setActiveTab('users')}
                            className={`px-4 py-2 rounded-md text-sm font-bold transition-all ${
                                activeTab === 'users' ? 'bg-zinc-800 text-white shadow-lg' : 'text-zinc-400 hover:text-white'
                            }`}
                        >
                            Users ({users.length})
                        </button>
                        {showFeedback && (
                            <button
                                onClick={() => setActiveTab('feedback')}
                                className={`px-4 py-2 rounded-md text-sm font-bold transition-all ${
                                    activeTab === 'feedback' ? 'bg-zinc-800 text-white shadow-lg' : 'text-zinc-400 hover:text-white'
                                }`}
                            >
                                Feedback ({feedback.length})
                            </button>
                        )}
                        <button
                            onClick={() => setActiveTab('analytics')}
                            className={`px-4 py-2 rounded-md text-sm font-bold transition-all flex items-center gap-1.5 ${
                                activeTab === 'analytics' ? 'bg-zinc-800 text-white shadow-lg' : 'text-zinc-400 hover:text-white'
                            }`}
                        >
                            <TrendingUp size={14} />
                            Analytics
                        </button>
                        {config?.allowUiAiConfig === true && (
                            <button
                                onClick={() => setActiveTab('ai')}
                                className={`px-4 py-2 rounded-md text-sm font-bold transition-all flex items-center gap-1.5 ${
                                    activeTab === 'ai' ? 'bg-zinc-800 text-white shadow-lg' : 'text-zinc-400 hover:text-white'
                                }`}
                            >
                                <Bot size={14} />
                                AI Provider
                            </button>
                        )}
                    </div>
                </div>

                {/* Users Tab */}
                {activeTab === 'users' && (
                    <div className="bg-zinc-900 border border-zinc-800 rounded-xl overflow-hidden">
                        <div className="p-6 border-b border-zinc-800">
                            <h2 className="text-xl font-bold flex items-center gap-2">
                                <Users size={20} className="text-cp-yellow" />
                                Registered Athletes
                            </h2>
                        </div>

                        {loadingUsers ? (
                            <div className="p-8 text-center text-zinc-500">Loading...</div>
                        ) : (
                            <div className="overflow-x-auto">
                                <table className="w-full text-left text-sm text-zinc-400">
                                    <thead className="bg-zinc-950 text-zinc-200 uppercase font-medium border-b border-zinc-800">
                                        <tr>
                                            <th className="px-6 py-4">User</th>
                                            <th className="px-6 py-4">Role</th>
                                            <th className="px-6 py-4">Membership</th>
                                        <th className="px-6 py-4">Engagement</th>
                                        <th className="px-6 py-4 text-right">Actions</th>
                                        </tr>
                                    </thead>
                                    <tbody className="divide-y divide-zinc-800">
                                        {users.map(user => (
                                            <tr key={user.id} className="hover:bg-zinc-800/50 transition-colors">
                                                <td className="px-6 py-4">
                                                    <div className="font-medium text-white text-base">{user.name}</div>
                                                    <div className="text-zinc-500 text-xs">{user.email}</div>
                                                </td>
                                                <td className="px-6 py-4">
                                                    <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-bold uppercase ${user.role === 'admin' ? 'bg-purple-500/10 text-purple-400' : 'bg-zinc-800 text-zinc-400'}`}>
                                                        {user.role || 'User'}
                                                    </span>
                                                </td>
                                                <td className="px-6 py-4">
                                                    <div className="flex flex-col gap-1">
                                                        <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-bold uppercase w-fit ${
                                                            user.tier === 'elite' ? 'bg-cp-yellow/10 text-cp-yellow' :
                                                            user.tier === 'premium' ? 'bg-blue-500/10 text-blue-400' :
                                                            'bg-zinc-700/30 text-zinc-400'
                                                        }`}>
                                                            {user.tier || 'Free'}
                                                        </span>
                                                        <span className="text-xs text-zinc-500">{user.fitness_level}</span>
                                                    </div>
                                                </td>
                                                <td className="px-6 py-4">
                                                    <div className="grid grid-cols-2 gap-3 text-sm">
                                                        <div className="flex flex-col bg-zinc-950 border border-zinc-800 rounded-xl p-3">
                                                            <span className="text-[10px] uppercase tracking-wider text-zinc-500">Workouts (lifetime)</span>
                                                            <span className="text-lg font-bold text-cp-yellow">{user.engagement_metrics?.totalWorkoutsGenerated || 0}</span>
                                                        </div>
                                                        <div className="flex flex-col bg-zinc-950 border border-zinc-800 rounded-xl p-3">
                                                            <span className="text-[10px] uppercase tracking-wider text-zinc-500">Logins (lifetime)</span>
                                                            <span className="text-lg font-bold text-amber-300">{user.engagement_metrics?.loginCount || 0}</span>
                                                        </div>
                                                        <div className="flex flex-col bg-zinc-950 border border-zinc-800 rounded-xl p-3">
                                                            <span className="text-xs uppercase tracking-wider text-zinc-500">Active Days (30d)</span>
                                                            <span className="text-lg font-bold text-lime-400">{user.engagement_metrics?.activeDaysLast30 || 0}</span>
                                                        </div>
                                                        <div className="flex flex-col bg-zinc-950 border border-zinc-800 rounded-xl p-3">
                                                            <span className="text-xs uppercase tracking-wider text-zinc-500">Last Login</span>
                                                            <span className="text-sm text-zinc-300">
                                                                {user.engagement_metrics?.lastLoginAt ? new Date(user.engagement_metrics.lastLoginAt).toLocaleString() : '—'}
                                                            </span>
                                                        </div>
                                                    </div>
                                                </td>
                                                <td className="px-6 py-4 text-right">
                                                    <div className="flex items-center justify-end gap-2">
                                                        <button
                                                            onClick={() => initiateResetPassword(user)}
                                                            disabled={resettingUserId === user.id}
                                                            className="p-2 text-zinc-400 hover:text-cp-yellow hover:bg-cp-yellow/10 rounded-lg transition-colors disabled:opacity-50"
                                                            title="Reset Password (generates a one-time temporary password)"
                                                        >
                                                            <KeyRound size={16} />
                                                        </button>
                                                        <button onClick={() => setUserToEdit(user)} className="p-2 text-zinc-400 hover:text-white hover:bg-zinc-800 rounded-lg transition-colors">
                                                            <Edit2 size={16} />
                                                        </button>
                                                        <button onClick={() => initiateDelete(user)} className="p-2 text-zinc-400 hover:text-red-500 hover:bg-red-500/10 rounded-lg transition-colors">
                                                            <Trash2 size={16} />
                                                        </button>
                                                    </div>
                                                </td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        )}
                    </div>
                )}

                {/* Feedback Tab */}
                {showFeedback && activeTab === 'feedback' && (
                    <div className="grid gap-4">
                        <div className="flex gap-2 overflow-x-auto pb-2">
                            {['All', 'Bug Report', 'New Feature Request', 'Change Existing Feature', 'Technical Limitation', 'Other'].map((cat) => (
                                <button
                                    key={cat}
                                    onClick={() => setFeedbackFilter(cat)}
                                    className={`px-3 py-1 rounded-full text-xs font-bold whitespace-nowrap transition-colors border ${
                                        feedbackFilter === cat 
                                            ? 'bg-cp-yellow text-black border-cp-yellow' 
                                            : 'bg-zinc-900 text-zinc-400 border-zinc-800 hover:border-zinc-700'
                                    }`}
                                >
                                    {cat}
                                </button>
                            ))}
                        </div>

                        {loadingFeedback ? (
                             <div className="p-12 text-center text-zinc-500">Loading feedback...</div>
                        ) : filteredFeedback.length === 0 ? (
                            <div className="p-12 text-center text-zinc-500 bg-zinc-900 rounded-xl border border-zinc-800">No feedback found.</div>
                        ) : (
                            filteredFeedback.map((item) => (
                                <div key={item.id} className="bg-zinc-900 border border-zinc-800 rounded-xl p-6 hover:border-zinc-700 transition-colors relative group">
                                    <div className="absolute top-4 right-4 opacity-0 group-hover:opacity-100 transition-opacity">
                                        <button 
                                            onClick={() => initiateDeleteFeedback(item.id)}
                                            className="p-2 text-zinc-500 hover:text-red-500 hover:bg-red-500/10 rounded-lg transition-colors"
                                            title="Delete Feedback"
                                        >
                                            <Trash2 size={16} />
                                        </button>
                                    </div>

                                    <div className="flex flex-col md:flex-row gap-6">
                                        {/* Main Content */}
                                        <div className="flex-1">
                                            <div className="flex items-center gap-3 mb-3">
                                                <span className="flex items-center gap-2 px-3 py-1 bg-zinc-950 border border-zinc-800 rounded-lg text-xs font-bold uppercase tracking-wider text-zinc-300">
                                                    {getCategoryIcon(item.category)}
                                                    {item.category}
                                                </span>
                                                <div className="flex gap-1">
                                                    {[...Array(5)].map((_, i) => (
                                                        <span key={i} className={`text-sm ${i < item.rating ? 'text-yellow-500' : 'text-zinc-800'}`}>★</span>
                                                    ))}
                                                </div>
                                                <span className="text-xs text-zinc-500 ml-auto">
                                                    {new Date(item.created_at).toLocaleDateString()} {new Date(item.created_at).toLocaleTimeString([], {hour: '2-digit', minute:'2-digit'})}
                                                </span>
                                            </div>
                                            
                                            <p className="text-zinc-200 text-sm leading-relaxed whitespace-pre-wrap mb-4 bg-zinc-950/50 p-4 rounded-lg border border-zinc-800/50">
                                                "{item.message}"
                                            </p>
                                        </div>

                                        {/* Context Sidebar */}
                                        <div className="w-full md:w-72 shrink-0 flex flex-col gap-4 border-t md:border-t-0 md:border-l border-zinc-800 pt-4 md:pt-0 md:pl-6">
                                            {/* User Profile Context */}
                                            <div>
                                                <h4 className="text-xs font-bold text-zinc-500 uppercase tracking-wider mb-2">User Profile</h4>
                                                <div className="space-y-1 text-xs text-zinc-300">
                                                    <div className="flex justify-between">
                                                        <span className="text-zinc-500">Level:</span>
                                                        <span>{item.user_context?.fitness_level || 'N/A'}</span>
                                                    </div>
                                                    <div className="flex justify-between">
                                                        <span className="text-zinc-500">Goal:</span>
                                                        <span>{item.user_context?.primary_goal || 'N/A'}</span>
                                                    </div>
                                                    <div className="flex justify-between">
                                                        <span className="text-zinc-500">Age:</span>
                                                        <span>{item.user_context?.age || '?'}</span>
                                                    </div>
                                                    <div className="flex justify-between">
                                                        <span className="text-zinc-500">Exp:</span>
                                                        <span>{item.user_context?.hyrox_experience || 'None'}</span>
                                                    </div>
                                                </div>
                                            </div>

                                            {/* Technical Context */}
                                            <div>
                                                <h4 className="text-xs font-bold text-zinc-500 uppercase tracking-wider mb-2">Technical</h4>
                                                <div className="space-y-1 text-xs text-zinc-300">
                                                    <div className="flex items-center gap-2">
                                                        {getDeviceIcon(item.metadata?.device_type)}
                                                        <span className="capitalize">{item.metadata?.device_type}</span>
                                                    </div>
                                                    <div className="text-zinc-500 truncate" title={item.metadata?.browser}>
                                                        {item.metadata?.browser} on {item.metadata?.os}
                                                    </div>
                                                    <div className="text-zinc-600 font-mono text-[10px]">
                                                        {item.metadata?.viewport}
                                                    </div>
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                </div>
                            ))
                        )}
                    </div>
                )}

                {/* Analytics Tab */}
                {activeTab === 'analytics' && (
                    <AnalyticsTab />
                )}

                {/* AI Provider Tab (only shown when ALLOW_UI_AI_CONFIG is enabled) */}
                {activeTab === 'ai' && config?.allowUiAiConfig === true && (
                    <AdminAiSettings />
                )}
            </div>

            {/* Modals */}
            <EditUserModal
                isOpen={!!userToEdit}
                onClose={() => setUserToEdit(null)}
                user={userToEdit}
                onSave={handleSaveUser}
            />

            <ConfirmationModal
                isOpen={!!userToDelete}
                onClose={() => setUserToDelete(null)}
                onConfirm={executeDelete}
                title="Delete User"
                message={
                    <div className="space-y-2">
                        <p>Are you sure you want to delete user <span className="font-bold text-white">{userToDelete?.name}</span>?</p>
                        <div className="bg-red-500/10 border border-red-500/20 rounded p-3 text-sm text-red-200">
                            <p className="font-bold mb-1">This action cannot be undone.</p>
                            <ul className="list-disc list-inside space-y-1 opacity-80">
                                <li>User profile will be deleted</li>
                                <li>All workout history will be lost</li>
                                <li>Authentication data will be removed</li>
                            </ul>
                        </div>
                    </div>
                }
                confirmText="Delete User"
                isDangerous={true}
                isLoading={!!deletingUser}
            />

            <ConfirmationModal
                isOpen={!!feedbackToDelete}
                onClose={() => setFeedbackToDelete(null)}
                onConfirm={executeDeleteFeedback}
                title="Delete Feedback"
                message="Are you sure you want to delete this feedback entry? This action cannot be undone."
                confirmText="Delete Feedback"
                isDangerous={true}
                isLoading={!!deletingFeedback}
            />

            {/* Reset Password Confirmation */}
            <ConfirmationModal
                isOpen={!!userToReset}
                onClose={() => setUserToReset(null)}
                onConfirm={executeResetPassword}
                title="Reset Password"
                message={
                    <div className="space-y-2">
                        <p>Generate a one-time temporary password for <span className="font-bold text-white">{userToReset?.name}</span>?</p>
                        <div className="bg-yellow-500/10 border border-yellow-500/20 rounded p-3 text-sm text-yellow-200">
                            <ul className="list-disc list-inside space-y-1 opacity-80">
                                <li>All of the user's active sessions will be revoked</li>
                                <li>The temporary password will be shown only once — share it securely</li>
                                <li>The user should change it after signing in</li>
                            </ul>
                        </div>
                    </div>
                }
                confirmText="Reset Password"
                isDangerous={true}
                isLoading={resettingUserId === userToReset?.id}
            />

            {/* Temporary Password Modal */}
            {temporaryPassword && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
                    <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 w-full max-w-md">
                        <div className="flex items-start justify-between mb-4">
                            <div>
                                <h3 className="text-lg font-bold text-white flex items-center gap-2">
                                    <KeyRound size={18} className="text-cp-yellow" />
                                    Temporary Password
                                </h3>
                                <p className="text-sm text-zinc-400 mt-1">
                                    One-time password for <span className="text-white font-medium">{temporaryPassword.name}</span>.
                                </p>
                            </div>
                            <button
                                onClick={() => setTemporaryPassword(null)}
                                className="p-1 text-zinc-500 hover:text-white transition-colors"
                                title="Close"
                            >
                                <X size={18} />
                            </button>
                        </div>

                        <div className="bg-zinc-950 border border-zinc-800 rounded-lg p-4 flex items-center justify-between gap-3">
                            <code className="font-mono text-lg text-cp-yellow break-all">{temporaryPassword.password}</code>
                            <button
                                onClick={copyTemporaryPassword}
                                className="shrink-0 flex items-center gap-1.5 px-3 py-2 bg-zinc-800 hover:bg-zinc-700 rounded-lg text-sm font-medium transition-colors"
                            >
                                {passwordCopied ? <Check size={14} className="text-green-400" /> : <Copy size={14} />}
                                {passwordCopied ? 'Copied' : 'Copy'}
                            </button>
                        </div>

                        <p className="text-xs text-zinc-500 mt-4">
                            This password is shown only once. Share it securely — the user will be asked to change it on next login. All existing sessions were revoked.
                        </p>
                    </div>
                </div>
            )}
        </div>
    );
};

export default AdminDashboard;
