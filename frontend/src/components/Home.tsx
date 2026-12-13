import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import Navbar from './Navbar';
import FeedbackModal from './FeedbackModal';

import { useAuth } from '../context/AuthContext';
import { useConfig } from '../context/ConfigContext';
import { getUserHistory, getDailyWod } from '../services/workoutService';
import { GeneratedWorkout } from '../types';
import { Sparkles, Trophy, Dumbbell, ArrowRight, AlertCircle, Calendar, Clock, ChevronRight, Flame } from 'lucide-react';

const QUOTES = [
    "The only bad workout is the one that didn't happen.",
    "Training is 50% physical, 50% mental, 100% heart.",
    "Comfort is the enemy of progress.",
    "Train hard, race easy.",
    "Your body can stand almost anything. It's your mind that you have to convince."
];

const Home = () => {
    const navigate = useNavigate();
    const { userProfile: profile } = useAuth();
    const { config } = useConfig();
    const showFeedback = config?.showLandingPage === true;

    const [recentWorkout, setRecentWorkout] = useState<GeneratedWorkout | null>(null);
    const [dailyWod, setDailyWod] = useState<GeneratedWorkout | null>(null);
    const [loadingWidgets, setLoadingWidgets] = useState(true);
    const [quote] = useState(QUOTES[Math.floor(Math.random() * QUOTES.length)]);
    const [isFeedbackOpen, setIsFeedbackOpen] = useState(false);

    useEffect(() => {
        const fetchData = async () => {
            try {
                const [historyData, dailyWodData] = await Promise.all([
                    getUserHistory(1).catch(() => []),
                    getDailyWod().catch(() => null)
                ]);

                setDailyWod(dailyWodData);
                if (historyData && historyData.length > 0) {
                    setRecentWorkout(historyData[0]);
                }
            } catch (error) {
                console.error("Failed to load dashboard data", error);
            } finally {
                setLoadingWidgets(false);
            }
        };

        fetchData();
    }, []);

    const handleLogout = async () => {
        navigate('/?logout=true');
    };

    const isProfileIncomplete = Boolean(profile && (!profile.name || !profile.age));

    return (
        <div className="min-h-screen bg-black text-white font-sans selection:bg-cp-yellow selection:text-black pt-20 pb-24 md:pb-8">
            <Navbar onLogout={handleLogout} />

            <main className="max-w-7xl mx-auto px-4 md:px-6">

                {/* Welcome Header */}
                <header className="mb-12 flex flex-col md:flex-row md:items-end justify-between gap-6">
                    <div>
                        <h1 className="text-3xl md:text-5xl font-black tracking-tighter mb-2 text-white uppercase italic">
                            Welcome Back, <span className="text-transparent bg-clip-text bg-gradient-to-r from-cp-yellow to-yellow-600">{profile?.name?.split(' ')[0] || 'Athlete'}</span>
                        </h1>
                        <p className="text-zinc-400 text-lg italic">"{quote}"</p>
                    </div>
                    {showFeedback && (
                        <button
                            onClick={() => setIsFeedbackOpen(true)}
                            className="inline-flex items-center gap-2 px-4 py-2 bg-zinc-900 border border-zinc-800 rounded-full text-zinc-400 hover:text-white hover:border-cp-yellow transition-all text-sm font-bold"
                        >
                            <AlertCircle size={16} className="text-cp-yellow" />
                            Send Feedback
                        </button>
                    )}
                </header>

                {/* Daily WOD */}
                {dailyWod && (
                    <div
                        onClick={() => navigate('/app/custom', { state: { workout: dailyWod } })}
                        className="mb-12 bg-zinc-900 border border-cp-yellow/50 rounded-3xl p-8 relative overflow-hidden group cursor-pointer transition-transform hover:-translate-y-1"
                    >
                        <div className="absolute top-0 right-0 w-64 h-64 bg-cp-yellow/5 rounded-full blur-3xl -mr-16 -mt-16 pointer-events-none"></div>
                        <div className="relative z-10">
                            <div className="flex items-center gap-2 text-cp-yellow font-bold uppercase tracking-widest text-sm mb-2">
                                <Flame size={16} />
                                Daily Workout
                            </div>
                            <h2 className="text-3xl md:text-5xl font-black text-white mb-4 uppercase italic tracking-tighter">
                                {dailyWod.title}
                            </h2>
                            <div className="flex gap-4 text-zinc-400 mb-6 font-mono text-sm">
                                <span className="flex items-center gap-2 bg-black/30 px-3 py-1 rounded-full border border-white/10">
                                    <Clock size={16} /> {dailyWod.timerConfig.durationMinutes || 60} min
                                </span>
                                <span className="flex items-center gap-2 bg-black/30 px-3 py-1 rounded-full border border-white/10">
                                    <Dumbbell size={16} /> {dailyWod.timerConfig.type}
                                </span>
                            </div>
                            <button className="px-8 py-3 bg-cp-yellow text-black font-black uppercase tracking-wider rounded-lg hover:bg-yellow-400 transition-colors shadow-lg shadow-yellow-500/20 flex items-center gap-2">
                                Start WOD <ArrowRight size={20} />
                            </button>
                        </div>
                    </div>
                )}

                {/* Usage Stats & Profile Warning */}
                <div className={`grid gap-6 mb-12 ${isProfileIncomplete ? 'md:grid-cols-2' : ''}`}>
                    {/* Usage Stats */}
                    {profile?.usage && (
                        <div className="bg-zinc-900/50 border border-zinc-800 rounded-2xl p-6">
                            <div className="flex items-center justify-between mb-4">
                                <h3 className="text-lg font-bold text-white flex items-center gap-2">
                                    <Sparkles size={18} className="text-cp-yellow" />
                                    Weekly Usage
                                </h3>
                                <span className="text-zinc-400 font-mono text-sm">
                                    {profile.usage.limit === -1 ? 'Unlimited' : `${profile.usage.count} / ${profile.usage.limit}`}
                                </span>
                            </div>

                            {profile.usage.limit !== -1 && (
                                <div className="w-full bg-zinc-800 rounded-full h-2 mb-3">
                                    <div
                                        className={`h-2 rounded-full transition-all duration-500 ${profile.usage.count >= profile.usage.limit ? 'bg-red-500' : 'bg-cp-yellow'}`}
                                        style={{ width: `${Math.min((profile.usage.count / profile.usage.limit) * 100, 100)}%` }}
                                    ></div>
                                </div>
                            )}

                            <p className="text-xs text-zinc-500">
                                {profile.usage.limit === -1
                                    ? "You have unlimited access."
                                    : `${Math.max(0, profile.usage.limit - profile.usage.count)} generations remaining.`}
                            </p>
                        </div>
                    )}

                    {/* Profile Warning */}
                    {isProfileIncomplete && (
                        <div className="bg-zinc-900/50 border border-cp-yellow/30 rounded-2xl p-6 flex flex-col justify-between">
                            <div className="flex items-start gap-4 mb-4">
                                <div className="p-2 bg-cp-yellow/10 rounded-lg text-cp-yellow shrink-0">
                                    <AlertCircle size={20} />
                                </div>
                                <div>
                                    <h3 className="text-lg font-bold text-white mb-1">Complete Profile</h3>
                                    <p className="text-zinc-400 text-sm">
                                        Add details for better AI results.
                                    </p>
                                </div>
                            </div>
                            <button
                                onClick={() => navigate('/app/profile')}
                                className="w-full py-2 bg-cp-yellow text-black font-bold uppercase tracking-wider rounded-lg hover:bg-yellow-400 transition-colors text-sm"
                            >
                                Update Profile
                            </button>
                        </div>
                    )}
                </div>

                {/* Quick Actions Grid */}
                <section className="grid md:grid-cols-3 gap-6 mb-12">
                    {/* Benchmarks */}
                    <button
                        onClick={() => navigate('/app/benchmarks')}
                        className="group relative overflow-hidden bg-zinc-900 border border-zinc-800 hover:border-cp-yellow/50 rounded-3xl p-8 text-left transition-all hover:-translate-y-1"
                    >
                        <div className="absolute top-0 right-0 p-8 opacity-10 group-hover:opacity-20 transition-opacity">
                            <Trophy size={120} />
                        </div>
                        <div className="relative z-10 h-full flex flex-col justify-between">
                            <div className="mb-8">
                                <div className="w-14 h-14 bg-zinc-800 rounded-2xl flex items-center justify-center text-white mb-6 group-hover:bg-cp-yellow group-hover:text-black transition-colors">
                                    <Trophy size={28} />
                                </div>
                                <h3 className="text-2xl font-black uppercase italic mb-2">Benchmarks</h3>
                                <p className="text-zinc-400 text-sm">Test your limits with official endurance race simulations and qualifiers.</p>
                            </div>
                            <div className="flex items-center text-cp-yellow font-bold uppercase tracking-wider text-sm">
                                View Workouts <ArrowRight size={16} className="ml-2 group-hover:translate-x-1 transition-transform" />
                            </div>
                        </div>
                    </button>

                    {/* Skills */}
                    <button
                        onClick={() => navigate('/app/skills')}
                        className="group relative overflow-hidden bg-zinc-900 border border-zinc-800 hover:border-cp-yellow/50 rounded-3xl p-8 text-left transition-all hover:-translate-y-1"
                    >
                        <div className="absolute top-0 right-0 p-8 opacity-10 group-hover:opacity-20 transition-opacity">
                            <Dumbbell size={120} />
                        </div>
                        <div className="relative z-10 h-full flex flex-col justify-between">
                            <div className="mb-8">
                                <div className="w-14 h-14 bg-zinc-800 rounded-2xl flex items-center justify-center text-white mb-6 group-hover:bg-cp-yellow group-hover:text-black transition-colors">
                                    <Dumbbell size={28} />
                                </div>
                                <h3 className="text-2xl font-black uppercase italic mb-2">Skills & Mobility</h3>
                                <p className="text-zinc-400 text-sm">Master specific movements or recover with guided mobility flows.</p>
                            </div>
                            <div className="flex items-center text-cp-yellow font-bold uppercase tracking-wider text-sm">
                                Start Training <ArrowRight size={16} className="ml-2 group-hover:translate-x-1 transition-transform" />
                            </div>
                        </div>
                    </button>

                    {/* Custom Workout */}
                    <button
                        onClick={() => navigate('/app/custom')}
                        className="group relative overflow-hidden bg-zinc-900 border border-zinc-800 hover:border-cp-yellow/50 rounded-3xl p-8 text-left transition-all hover:-translate-y-1"
                    >
                        <div className="absolute top-0 right-0 p-8 opacity-10 group-hover:opacity-20 transition-opacity">
                            <Sparkles size={120} />
                        </div>
                        <div className="relative z-10 h-full flex flex-col justify-between">
                            <div className="mb-8">
                                <div className="w-14 h-14 bg-zinc-800 rounded-2xl flex items-center justify-center text-white mb-6 group-hover:bg-cp-yellow group-hover:text-black transition-colors">
                                    <Sparkles size={28} />
                                </div>
                                <h3 className="text-2xl font-black uppercase italic mb-2">Custom Workout</h3>
                                <p className="text-zinc-400 text-sm">Generate a unique session tailored to your goals and equipment.</p>
                            </div>
                            <div className="flex items-center text-cp-yellow font-bold uppercase tracking-wider text-sm">
                                Create Now <ArrowRight size={16} className="ml-2 group-hover:translate-x-1 transition-transform" />
                            </div>
                        </div>
                    </button>

                </section>

                {/* Recent Activity */}
                <section>
                    <div className="flex items-center justify-between mb-6">
                        <h2 className="text-2xl font-bold text-white uppercase tracking-wide">Recent Activity</h2>
                        <button
                            onClick={() => navigate('/app/history')}
                            className="text-sm text-zinc-400 hover:text-white transition-colors"
                        >
                            View All
                        </button>
                    </div>

                    {loadingWidgets ? (
                        <div className="bg-zinc-900/50 border border-zinc-800 rounded-2xl p-6 animate-pulse">
                            <div className="h-6 w-48 bg-zinc-800 rounded mb-3" />
                            <div className="h-4 w-64 bg-zinc-800/70 rounded" />
                        </div>
                    ) : recentWorkout ? (
                        <div
                            onClick={() => navigate('/app/history')}
                            className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 cursor-pointer hover:border-zinc-700 transition-colors group"
                        >
                            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                                <div>
                                    <h3 className="text-xl font-bold text-white mb-2 group-hover:text-cp-yellow transition-colors">
                                        {recentWorkout.title}
                                    </h3>
                                    <div className="flex flex-wrap items-center gap-4 text-sm text-zinc-400">
                                        <div className="flex items-center gap-1">
                                            <Calendar size={14} />
                                            <span>{new Date(recentWorkout.createdAt || '').toLocaleDateString()}</span>
                                        </div>
                                        <div className="flex items-center gap-1">
                                            <Clock size={14} />
                                            <span>{recentWorkout.timerConfig.durationMinutes || '?'} min</span>
                                        </div>
                                        <div className="flex items-center gap-1">
                                            <Dumbbell size={14} />
                                            <span>{recentWorkout.timerConfig.type}</span>
                                        </div>
                                    </div>
                                </div>
                                <div className="flex items-center text-zinc-500 group-hover:text-white transition-colors">
                                    <ChevronRight size={20} />
                                </div>
                            </div>
                        </div>
                    ) : (
                        <div className="bg-zinc-900/50 border border-zinc-800 border-dashed rounded-2xl p-12 text-center">
                            <p className="text-zinc-500 mb-4">No workouts completed yet.</p>
                            <button
                                onClick={() => navigate('/app/custom')}
                                className="px-6 py-2 bg-zinc-800 text-white rounded-full text-sm font-bold hover:bg-zinc-700 transition-colors"
                            >
                                Start Your First Workout
                            </button>
                        </div>
                    )}
                </section>

            </main>
            
            {showFeedback && (
                <FeedbackModal 
                    isOpen={isFeedbackOpen} 
                    onClose={() => setIsFeedbackOpen(false)} 
                />
            )}
        </div>
    );
};

export default Home;
