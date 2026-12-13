import { useState, useEffect, useRef } from 'react';
import axios from 'axios';
import { useNavigate } from 'react-router-dom';
import { Save, User, Activity, Info, Target, AlertTriangle, Trophy, KeyRound } from 'lucide-react';
import { UserProfile } from '../types';
import { useAuth } from '../context/AuthContext';
import { useConfig } from '../context/ConfigContext';
import { getUserProfile, updateUserProfile } from '../services/userService';
import { changePassword } from '../services/authService';
import Button from './Button';
import Navbar from './Navbar';

const FITNESS_LEVELS = ['Beginner', 'Intermediate', 'Advanced', 'Pro'];
const GENDERS = ['Male', 'Female', 'Other', 'Prefer not to say'];

const PRIMARY_GOALS = [
    'Weight Loss', 'Muscle Gain', 'Endurance', 'Race Prep', 'General Fitness', 'Injury Recovery'
];

const HYROX_EXPERIENCE = [
    'Never competed', '1-2 races', '3-5 races', '5+ races', 'Elite'
];

const RUNNING_BACKGROUND = [
    'Beginner', 'Recreational', 'Competitive', 'Elite'
];

const STRENGTH_BACKGROUND = [
    'Beginner', 'Intermediate', 'Advanced'
];

const STATIONS = [
    'SkiErg', 'Sled Push', 'Sled Pull', 'Burpee Broad Jump', 'Rowing', 'Farmers Carry', 'Sandbag Lunges', 'Wall Balls', 'None'
];

const MOVEMENT_RESTRICTIONS_OPTIONS = [
    'No Running', 'No Jumping', 'No Overhead Work', 'Limited Squatting', 'No Heavy Lifting', 'Low Impact Only'
];

const SESSION_DURATIONS = [30, 45, 60, 90];

const UNIT_OPTIONS = [
    { value: 'metric' as const, label: 'Metric (kg, m, km)' },
    { value: 'imperial' as const, label: 'Imperial (lb, ft, mi)' },
];

function Profile() {
    const navigate = useNavigate();
    const { userProfile, setUserProfile, authConfig } = useAuth();
    const { config } = useConfig();
    const [currentPassword, setCurrentPassword] = useState('');
    const [newPassword, setNewPassword] = useState('');
    const [confirmNewPassword, setConfirmNewPassword] = useState('');
    const [changingPassword, setChangingPassword] = useState(false);
    const [passwordError, setPasswordError] = useState<string | null>(null);
    const [passwordSuccess, setPasswordSuccess] = useState(false);
    const [profile, setProfile] = useState<Partial<UserProfile>>(() => userProfile ?? {
        name: '',
        age: undefined,
        gender: undefined,
        fitness_level: 'Intermediate',
        additional_info: '',
        preferred_units: 'metric',
        primary_goal: undefined,
        target_race_date: '',
        training_days_per_week: undefined,
        preferred_session_duration: 60,
        current_injuries: '',
        movement_restrictions: [],
        medical_conditions: '',
        hyrox_experience: undefined,
        running_background: undefined,
        strength_background: undefined,
        weakest_station: undefined,
    });
    const [loading, setLoading] = useState(!userProfile);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [success, setSuccess] = useState(false);
    const hasHydratedRef = useRef(Boolean(userProfile));

    useEffect(() => {
        // Hydrate form state once so background AuthContext refreshes never overwrite unsaved edits.
        if (hasHydratedRef.current) {
            return;
        }
        if (userProfile) {
            hasHydratedRef.current = true;
            setProfile(userProfile);
            setLoading(false);
            return;
        }
        let cancelled = false;
        getUserProfile()
            .then(data => {
                if (!cancelled && !hasHydratedRef.current) {
                    hasHydratedRef.current = true;
                    setProfile(data);
                    setUserProfile(data);
                }
            })
            .catch(err => {
                console.error(err);
            })
            .finally(() => {
                if (!cancelled) setLoading(false);
            });
        return () => {
            cancelled = true;
        };
    }, [userProfile, setUserProfile]);

    const handleSave = async () => {
        setSaving(true);
        setError(null);
        setSuccess(false);

        try {
            if (!profile.name) {
                setError('Name is required');
                setSaving(false);
                return;
            }

            const updatedProfile = await updateUserProfile(profile);
            setProfile(updatedProfile);
            setUserProfile(updatedProfile);
            setSuccess(true);
            setTimeout(() => navigate('/'), 1500);
        } catch (err: unknown) {
            console.error(err);
            const detail = axios.isAxiosError(err)
                ? (err.response?.data?.detail as { message?: string } | string | undefined)
                : undefined;
            const errorMessage = (typeof detail === 'string' ? detail : detail?.message)
                ?? (err instanceof Error ? err.message : undefined)
                ?? 'Failed to save profile. Please try again.';
            setError(errorMessage);
        } finally {
            setSaving(false);
        }
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        await handleSave();
    };

    const handleLogout = async () => {
        navigate('/?logout=true');
    };

    const handleChangePassword = async (e: React.FormEvent) => {
        e.preventDefault();
        setPasswordError(null);
        setPasswordSuccess(false);
        if (newPassword !== confirmNewPassword) {
            setPasswordError('New passwords do not match');
            return;
        }
        if (newPassword.length < 8) {
            setPasswordError('New password must be at least 8 characters');
            return;
        }
        setChangingPassword(true);
        try {
            await changePassword(currentPassword, newPassword);
            setPasswordSuccess(true);
            setCurrentPassword('');
            setNewPassword('');
            setConfirmNewPassword('');
        } catch (err: unknown) {
            const detail = axios.isAxiosError(err)
                ? (err.response?.data?.detail as string | { message?: string } | undefined)
                : undefined;
            const message = typeof detail === 'string' ? detail : detail?.message;
            setPasswordError(message ?? 'Failed to change password.');
        } finally {
            setChangingPassword(false);
        }
    };

    const toggleRestriction = (restriction: string) => {
        const current = profile.movement_restrictions || [];
        const updated = current.includes(restriction)
            ? current.filter(r => r !== restriction)
            : [...current, restriction];
        setProfile({ ...profile, movement_restrictions: updated });
    };

    if (loading) {
        return (
            <div className="min-h-screen bg-black flex items-center justify-center">
                <div className="animate-pulse text-zinc-500">Loading profile...</div>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-black text-white font-sans selection:bg-cp-yellow selection:text-black pt-20 pb-24 md:pb-8">
            <Navbar onLogout={handleLogout} />
            <div className="max-w-7xl mx-auto px-4 md:px-6 pb-20">
                <div className="flex items-center mb-12">
                    <h1 className="text-3xl md:text-5xl font-black tracking-tighter text-white uppercase italic">
                        User <span className="text-transparent bg-clip-text bg-gradient-to-r from-cp-yellow to-yellow-600">Profile</span>
                    </h1>
                </div>

                <form onSubmit={handleSubmit} className="space-y-6">
                    {/* Usage Stats Section (hidden when rate limits are disabled) */}
                    {config?.enableRateLimits && profile.usage && (
                        <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6">
                            <div className="flex flex-col sm:flex-row sm:items-center justify-between mb-4 sm:mb-2 gap-2">
                                <div className="flex items-center gap-3 text-cp-yellow">
                                    <Activity size={20} />
                                    <h2 className="text-lg font-bold">Weekly Usage</h2>
                                </div>
                                <div className="flex items-center gap-3">
                                    <span className={`px-2 py-1 rounded text-xs font-bold uppercase ${profile.tier === 'elite' ? 'bg-purple-500 text-white' :
                                        profile.tier === 'premium' ? 'bg-blue-500 text-white' :
                                            'bg-zinc-700 text-zinc-300'
                                        }`}>
                                        {profile.tier || 'Free'}
                                    </span>
                                    <span className="text-white font-mono font-bold">
                                        {profile.usage.count} <span className="text-zinc-500">/ {profile.usage.limit === -1 ? '∞' : profile.usage.limit}</span>
                                    </span>
                                </div>
                            </div>

                            {profile.usage.limit !== -1 && (
                                <div className="w-full bg-zinc-800 rounded-full h-2.5 mb-2">
                                    <div
                                        className={`h-2.5 rounded-full transition-all duration-500 ${profile.usage.count >= profile.usage.limit ? 'bg-red-500' : 'bg-cp-yellow'
                                            }`}
                                        style={{ width: `${Math.min((profile.usage.count / profile.usage.limit) * 100, 100)}%` }}
                                    ></div>
                                </div>
                            )}

                            <p className="text-xs text-zinc-500">
                                Resets on Monday. {
                                    profile.usage.limit === -1
                                        ? "You have unlimited access."
                                        : `${Math.max(0, profile.usage.limit - profile.usage.count)} sessions remaining this week.`
                                }
                            </p>
                        </div>
                    )}

                    {/* Personal Info Section */}
                    <div className="bg-zinc-900 border border-zinc-800 rounded-xl p-6 space-y-6">
                        <div className="flex items-center gap-3 text-cp-yellow mb-2">
                            <User size={20} />
                            <h2 className="text-lg font-bold">Personal Details</h2>
                        </div>

                        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Name</label>
                                <input
                                    type="text"
                                    value={profile.name || ''}
                                    onChange={e => setProfile({ ...profile, name: e.target.value })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none"
                                    placeholder="Your Name"
                                    required
                                />
                            </div>

                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Age</label>
                                <input
                                    type="number"
                                    value={profile.age || ''}
                                    onChange={e => setProfile({ ...profile, age: parseInt(e.target.value) || undefined })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none"
                                    placeholder="Years"
                                    min="1"
                                    max="120"
                                />
                            </div>

                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Gender</label>
                                <select
                                    value={profile.gender || ''}
                                    onChange={e => setProfile({ ...profile, gender: e.target.value as UserProfile['gender'] })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none appearance-none"
                                >
                                    <option value="" disabled>Select Gender</option>
                                    {GENDERS.map(g => (
                                        <option key={g} value={g}>{g}</option>
                                    ))}
                                </select>
                            </div>
                            <div className="space-y-2 md:col-span-2">
                                <label className="text-sm font-medium text-zinc-400">Units</label>
                                <div className="grid grid-cols-2 gap-3">
                                    {UNIT_OPTIONS.map(unit => (
                                        <button
                                            key={unit.value}
                                            type="button"
                                            onClick={() => setProfile({ ...profile, preferred_units: unit.value })}
                                            className={`px-4 py-3 rounded-lg text-sm font-medium transition-all ${(profile.preferred_units ?? 'metric') === unit.value
                                                ? 'bg-cp-yellow text-black shadow-lg shadow-yellow-500/20'
                                                : 'bg-zinc-950 text-zinc-400 hover:bg-zinc-800'
                                                }`}
                                        >
                                            {unit.label}
                                        </button>
                                    ))}
                                </div>
                            </div>
                        </div>
                    </div>

                    {/* Training Goals & Context */}
                    <div className="bg-zinc-900 border border-zinc-800 rounded-xl p-6 space-y-6">
                        <div className="flex items-center gap-3 text-cp-yellow mb-2">
                            <Target size={20} />
                            <h2 className="text-lg font-bold">Training Goals & Context</h2>
                        </div>

                        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Primary Goal</label>
                                <select
                                    value={profile.primary_goal || ''}
                                    onChange={e => setProfile({ ...profile, primary_goal: e.target.value as UserProfile['primary_goal'] })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none appearance-none"
                                >
                                    <option value="" disabled>Select Goal</option>
                                    {PRIMARY_GOALS.map(g => (
                                        <option key={g} value={g}>{g}</option>
                                    ))}
                                </select>
                            </div>

                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Target Race Date (Optional)</label>
                                <input
                                    type="date"
                                    value={profile.target_race_date || ''}
                                    onChange={e => setProfile({ ...profile, target_race_date: e.target.value })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none"
                                />
                            </div>

                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Training Days Per Week</label>
                                <input
                                    type="number"
                                    value={profile.training_days_per_week || ''}
                                    onChange={e => setProfile({ ...profile, training_days_per_week: parseInt(e.target.value) || undefined })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none"
                                    placeholder="e.g. 4"
                                    min="1"
                                    max="7"
                                />
                            </div>

                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Preferred Session Duration</label>
                                <select
                                    value={profile.preferred_session_duration || ''}
                                    onChange={e => setProfile({ ...profile, preferred_session_duration: parseInt(e.target.value) })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none appearance-none"
                                >
                                    <option value="" disabled>Select Duration</option>
                                    {SESSION_DURATIONS.map(d => (
                                        <option key={d} value={d}>{d} minutes</option>
                                    ))}
                                </select>
                            </div>
                        </div>
                    </div>

                    {/* Experience & Strengths */}
                    <div className="bg-zinc-900 border border-zinc-800 rounded-xl p-6 space-y-6">
                        <div className="flex items-center gap-3 text-cp-yellow mb-2">
                            <Trophy size={20} />
                            <h2 className="text-lg font-bold">Experience & Strengths</h2>
                        </div>

                        <div className="space-y-2">
                            <label className="text-sm font-medium text-zinc-400">Fitness Level</label>
                            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                                {FITNESS_LEVELS.map(level => (
                                    <button
                                        key={level}
                                        type="button"
                                        onClick={() => setProfile({ ...profile, fitness_level: level as UserProfile['fitness_level'] })}
                                        className={`px-4 py-3 rounded-lg text-sm font-medium transition-all ${profile.fitness_level === level
                                            ? 'bg-cp-yellow text-black shadow-lg shadow-yellow-500/20'
                                            : 'bg-zinc-950 text-zinc-400 hover:bg-zinc-800'
                                            }`}
                                    >
                                        {level}
                                    </button>
                                ))}
                            </div>
                        </div>

                        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Hyrox Experience</label>
                                <select
                                    value={profile.hyrox_experience || ''}
                                    onChange={e => setProfile({ ...profile, hyrox_experience: e.target.value as UserProfile['hyrox_experience'] })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none appearance-none"
                                >
                                    <option value="" disabled>Select Experience</option>
                                    {HYROX_EXPERIENCE.map(e => (
                                        <option key={e} value={e}>{e}</option>
                                    ))}
                                </select>
                            </div>

                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Running Background</label>
                                <select
                                    value={profile.running_background || ''}
                                    onChange={e => setProfile({ ...profile, running_background: e.target.value as UserProfile['running_background'] })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none appearance-none"
                                >
                                    <option value="" disabled>Select Background</option>
                                    {RUNNING_BACKGROUND.map(b => (
                                        <option key={b} value={b}>{b}</option>
                                    ))}
                                </select>
                            </div>

                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Strength Background</label>
                                <select
                                    value={profile.strength_background || ''}
                                    onChange={e => setProfile({ ...profile, strength_background: e.target.value as UserProfile['strength_background'] })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none appearance-none"
                                >
                                    <option value="" disabled>Select Background</option>
                                    {STRENGTH_BACKGROUND.map(b => (
                                        <option key={b} value={b}>{b}</option>
                                    ))}
                                </select>
                            </div>
                        </div>

                        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Weakest Station</label>
                                <select
                                    value={profile.weakest_station || ''}
                                    onChange={e => setProfile({ ...profile, weakest_station: e.target.value as UserProfile['weakest_station'] })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none appearance-none"
                                >
                                    <option value="" disabled>Select Station</option>
                                    {STATIONS.map(s => (
                                        <option key={s} value={s}>{s}</option>
                                    ))}
                                </select>
                            </div>

                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Strongest Station</label>
                                <select
                                    value={profile.strongest_station || ''}
                                    onChange={e => setProfile({ ...profile, strongest_station: e.target.value as UserProfile['strongest_station'] })}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none appearance-none"
                                >
                                    <option value="" disabled>Select Station</option>
                                    {STATIONS.map(s => (
                                        <option key={s} value={s}>{s}</option>
                                    ))}
                                </select>
                            </div>
                        </div>
                    </div>

                    {/* Physical Limitations & Injuries */}
                    <div className="bg-zinc-900 border border-zinc-800 rounded-xl p-6 space-y-6">
                        <div className="flex items-center gap-3 text-cp-yellow mb-2">
                            <AlertTriangle size={20} />
                            <h2 className="text-lg font-bold">Physical Limitations & Injuries</h2>
                        </div>

                        <div className="space-y-2">
                            <label className="text-sm font-medium text-zinc-400">Current Injuries</label>
                            <input
                                type="text"
                                value={profile.current_injuries || ''}
                                onChange={e => setProfile({ ...profile, current_injuries: e.target.value })}
                                className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none"
                                placeholder="e.g. Right knee tendonitis"
                            />
                        </div>

                        <div className="space-y-2">
                            <label className="text-sm font-medium text-zinc-400">Medical Conditions</label>
                            <input
                                type="text"
                                value={profile.medical_conditions || ''}
                                onChange={e => setProfile({ ...profile, medical_conditions: e.target.value })}
                                className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none"
                                placeholder="e.g. Asthma"
                            />
                        </div>

                        <div className="space-y-2">
                            <label className="text-sm font-medium text-zinc-400">Movement Restrictions</label>
                            <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                                {MOVEMENT_RESTRICTIONS_OPTIONS.map(option => (
                                    <button
                                        key={option}
                                        type="button"
                                        onClick={() => toggleRestriction(option)}
                                        className={`px-3 py-2 rounded-lg text-xs font-medium transition-all border ${profile.movement_restrictions?.includes(option)
                                            ? 'bg-red-500/20 border-red-500 text-red-500'
                                            : 'bg-zinc-950 border-zinc-800 text-zinc-400 hover:border-zinc-600'
                                            }`}
                                    >
                                        {option}
                                    </button>
                                ))}
                            </div>
                        </div>

                        <div className="space-y-2">
                            <label className="text-sm font-medium text-zinc-400 flex items-center gap-2">
                                Additional Notes
                                <Info size={14} className="text-zinc-500" />
                            </label>
                            <textarea
                                value={profile.additional_info || ''}
                                onChange={e => setProfile({ ...profile, additional_info: e.target.value })}
                                className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none min-h-[100px]"
                                placeholder="Any other details..."
                                maxLength={400}
                            />
                        </div>
                    </div>

                    {error && (
                        <div className="p-4 bg-red-500/10 border border-red-500/20 text-red-500 rounded-lg text-sm text-center">
                            {error}
                        </div>
                    )}

                    {success && (
                        <div className="p-4 bg-green-500/10 border border-green-500/20 text-green-500 rounded-lg text-sm text-center">
                            Profile saved successfully!
                        </div>
                    )}

                    <Button
                        type="submit"
                        className="w-full py-4 text-lg font-bold"
                        disabled={saving}
                    >
                        {saving ? (
                            <span className="flex items-center justify-center gap-2">
                                <div className="w-5 h-5 border-2 border-black border-t-transparent rounded-full animate-spin" />
                                "Saving..."
                            </span>
                        ) : (
                            <span className="flex items-center justify-center gap-2">
                                <Save size={20} />
                                Save Profile
                            </span>
                        )}
                    </Button>
                </form>

                {/* Change Password (hidden in AUTH_MODE=none) */}
                {authConfig?.authMode !== 'none' && (
                    <form onSubmit={handleChangePassword} className="mt-6 bg-zinc-900 border border-zinc-800 rounded-xl p-6 space-y-6">
                        <div className="flex items-center gap-3 text-cp-yellow mb-2">
                            <KeyRound size={20} />
                            <h2 className="text-lg font-bold">Change Password</h2>
                        </div>

                        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Current Password</label>
                                <input
                                    type="password"
                                    value={currentPassword}
                                    onChange={e => setCurrentPassword(e.target.value)}
                                    autoComplete="current-password"
                                    required
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none"
                                />
                            </div>
                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">New Password</label>
                                <input
                                    type="password"
                                    value={newPassword}
                                    onChange={e => setNewPassword(e.target.value)}
                                    autoComplete="new-password"
                                    required
                                    minLength={8}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none"
                                />
                            </div>
                            <div className="space-y-2">
                                <label className="text-sm font-medium text-zinc-400">Confirm New Password</label>
                                <input
                                    type="password"
                                    value={confirmNewPassword}
                                    onChange={e => setConfirmNewPassword(e.target.value)}
                                    autoComplete="new-password"
                                    required
                                    minLength={8}
                                    className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none"
                                />
                            </div>
                        </div>

                        {passwordError && (
                            <div className="p-4 bg-red-500/10 border border-red-500/20 text-red-500 rounded-lg text-sm text-center">
                                {passwordError}
                            </div>
                        )}

                        {passwordSuccess && (
                            <div className="p-4 bg-green-500/10 border border-green-500/20 text-green-500 rounded-lg text-sm text-center">
                                Password changed successfully!
                            </div>
                        )}

                        <Button
                            type="submit"
                            className="w-full sm:w-auto sm:px-8 font-bold"
                            disabled={changingPassword}
                        >
                            {changingPassword ? 'Changing...' : 'Change Password'}
                        </Button>
                    </form>
                )}
            </div >
        </div >
    );
}

export default Profile;
