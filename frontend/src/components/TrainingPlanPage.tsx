import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
    AlertCircle,
    CalendarRange,
    CheckCircle2,
    Loader2,
    Plus,
    RefreshCw,
    Target,
    Trash2,
} from 'lucide-react';

import Navbar from './Navbar';
import Button from './Button';
import ConfirmationModal from './ConfirmationModal';
import TrainingPlanGenerator from './TrainingPlanGenerator';
import TrainingPlanView from './TrainingPlanView';
import { useAuth } from '../context/AuthContext';
import { useConfig } from '../context/ConfigContext';
import {
    deleteTrainingPlan,
    describeTrainingPlanError,
    getTrainingPlan,
    listTrainingPlans,
} from '../services/trainingPlanService';
import { TrainingPlan } from '../types';

function formatDate(value: string): string {
    const date = new Date(`${value.slice(0, 10)}T00:00:00`);
    return Number.isNaN(date.getTime())
        ? value
        : date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

const TrainingPlanPage = () => {
    const navigate = useNavigate();
    const { userProfile, refreshProfile } = useAuth();
    const { config } = useConfig();

    const [loading, setLoading] = useState(true);
    const [loadError, setLoadError] = useState<string | null>(null);
    const [activePlan, setActivePlan] = useState<TrainingPlan | null>(null);
    const [showGenerator, setShowGenerator] = useState(false);
    const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
    const [deleting, setDeleting] = useState(false);
    const [actionError, setActionError] = useState<string | null>(null);

    const loadActivePlan = useCallback(async () => {
        setLoading(true);
        setLoadError(null);
        try {
            const summaries = await listTrainingPlans();
            const active = summaries.find((summary) => summary.status === 'active');
            setActivePlan(active ? await getTrainingPlan(active.planId) : null);
        } catch (error) {
            setLoadError(describeTrainingPlanError(error, 'We could not load your training plans.'));
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        void loadActivePlan();
    }, [loadActivePlan]);

    const handleLogout = async () => {
        navigate('/?logout=true');
    };

    const handleCreated = (plan: TrainingPlan) => {
        setActivePlan(plan);
        setShowGenerator(false);
        setActionError(null);
        // Plan generation consumes a weekly slot; refresh the cached usage counters.
        void refreshProfile();
    };

    const handleDelete = async () => {
        if (!activePlan) return;
        setDeleting(true);
        setActionError(null);
        try {
            await deleteTrainingPlan(activePlan.planId);
            setActivePlan(null);
            setShowGenerator(true);
        } catch (error) {
            setActionError(describeTrainingPlanError(error, 'Failed to delete the plan. Please try again.'));
        } finally {
            setDeleting(false);
            setShowDeleteConfirm(false);
        }
    };

    const tier = userProfile?.tier ?? 'free';
    // Self-hosted deployments with rate limits off allow unlimited plans.
    const canHoldMultiplePlans = !config?.enableRateLimits || tier === 'premium' || tier === 'elite';

    const completed = activePlan?.completedSessionsCount ?? 0;
    const total = activePlan?.totalSessionsCount ?? 0;
    const progress = total > 0 ? Math.min(100, Math.round((completed / total) * 100)) : 0;

    return (
        <div className="min-h-screen bg-black text-white font-sans selection:bg-cp-yellow selection:text-black pt-20 pb-24 md:pb-8">
            <Navbar onLogout={handleLogout} />

            <main className="max-w-5xl mx-auto px-4 md:px-6">
                <header className="mb-10">
                    <h1 className="text-3xl md:text-5xl font-black tracking-tighter text-white uppercase italic">
                        Training <span className="text-transparent bg-clip-text bg-gradient-to-r from-cp-yellow to-yellow-600">Plan</span>
                    </h1>
                    <p className="text-zinc-400 mt-2">Your macrocycle, from base building to race-day taper.</p>
                </header>

                {actionError && (
                    <div className="flex items-start gap-3 p-4 mb-6 bg-red-500/10 border border-red-500/30 rounded-xl">
                        <AlertCircle className="text-red-400 shrink-0 mt-0.5" size={18} />
                        <p className="text-sm text-red-300">{actionError}</p>
                    </div>
                )}

                {loading ? (
                    <div className="space-y-4">
                        <div className="bg-zinc-900/50 border border-zinc-800 rounded-2xl p-8 animate-pulse">
                            <div className="h-7 w-56 bg-zinc-800 rounded mb-4" />
                            <div className="h-4 w-80 bg-zinc-800/70 rounded mb-6" />
                            <div className="h-2 w-full bg-zinc-800/70 rounded" />
                        </div>
                        <div className="flex items-center justify-center gap-2 text-zinc-500 text-sm">
                            <Loader2 className="animate-spin" size={16} />
                            Loading your plan...
                        </div>
                    </div>
                ) : loadError ? (
                    <div className="bg-red-500/10 border border-red-500/30 rounded-2xl p-8 text-center">
                        <AlertCircle className="mx-auto text-red-400 mb-3" size={28} />
                        <p className="text-red-300 mb-4">{loadError}</p>
                        <Button variant="secondary" onClick={() => void loadActivePlan()}>
                            <RefreshCw size={16} className="mr-2" />
                            Retry
                        </Button>
                    </div>
                ) : showGenerator ? (
                    <TrainingPlanGenerator
                        onCreated={handleCreated}
                        onCancel={() => setShowGenerator(false)}
                    />
                ) : activePlan ? (
                    <div className="space-y-6">
                        <section className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 md:p-8">
                            <div className="flex flex-col md:flex-row md:items-start justify-between gap-4 mb-6">
                                <div>
                                    <div className="flex items-center gap-2 text-cp-yellow text-xs font-bold uppercase tracking-widest mb-2">
                                        <Target size={14} />
                                        Active plan
                                    </div>
                                    <h2 className="text-2xl md:text-3xl font-black uppercase italic tracking-tight text-white">
                                        {activePlan.goal}
                                    </h2>
                                </div>
                                <div className="flex flex-wrap gap-2">
                                    {canHoldMultiplePlans && (
                                        <Button variant="secondary" size="sm" onClick={() => setShowGenerator(true)}>
                                            <Plus size={16} className="mr-1" />
                                            New Plan
                                        </Button>
                                    )}
                                    <Button variant="danger" size="sm" onClick={() => setShowDeleteConfirm(true)}>
                                        <Trash2 size={16} className="mr-1" />
                                        Delete Plan
                                    </Button>
                                </div>
                            </div>

                            <dl className="grid grid-cols-2 sm:grid-cols-4 gap-4 mb-6 text-sm">
                                <div className="bg-zinc-950/60 border border-zinc-800 rounded-xl p-3">
                                    <dt className="text-xs uppercase tracking-wider text-zinc-500 mb-1">Horizon</dt>
                                    <dd className="font-bold text-white">
                                        {activePlan.targetDate
                                            ? formatDate(activePlan.targetDate)
                                            : `${activePlan.weeksTotal} weeks`}
                                    </dd>
                                </div>
                                <div className="bg-zinc-950/60 border border-zinc-800 rounded-xl p-3">
                                    <dt className="text-xs uppercase tracking-wider text-zinc-500 mb-1">Frequency</dt>
                                    <dd className="font-bold text-white">{activePlan.trainingDaysPerWeek} days / week</dd>
                                </div>
                                <div className="bg-zinc-950/60 border border-zinc-800 rounded-xl p-3">
                                    <dt className="text-xs uppercase tracking-wider text-zinc-500 mb-1">Sessions</dt>
                                    <dd className="font-bold text-white">{total} total</dd>
                                </div>
                                <div className="bg-zinc-950/60 border border-zinc-800 rounded-xl p-3">
                                    <dt className="text-xs uppercase tracking-wider text-zinc-500 mb-1">Progress</dt>
                                    <dd className="font-bold text-white flex items-center gap-1.5">
                                        <CheckCircle2 size={14} className="text-cp-yellow" />
                                        {completed} / {total}
                                    </dd>
                                </div>
                            </dl>

                            <div className="w-full bg-zinc-800 rounded-full h-2.5 mb-2">
                                <div
                                    className="h-2.5 rounded-full bg-cp-yellow transition-all duration-500"
                                    style={{ width: `${progress}%` }}
                                />
                            </div>
                            <div className="flex items-center justify-between text-xs text-zinc-500">
                                <span>{progress}% complete</span>
                                {!canHoldMultiplePlans && config?.enableRateLimits && (
                                    <span>Free tier: delete this plan to build another, or upgrade.</span>
                                )}
                            </div>
                        </section>

                        <TrainingPlanView
                            plan={activePlan}
                            onPlanChange={(updater) =>
                                setActivePlan((current) => (current ? updater(current) : current))
                            }
                            onQuotaConsumed={() => void refreshProfile()}
                        />
                    </div>
                ) : (
                    <div className="bg-zinc-900/50 border border-dashed border-zinc-800 rounded-2xl p-10 text-center">
                        <CalendarRange className="mx-auto text-cp-yellow mb-4" size={40} />
                        <h2 className="text-xl md:text-2xl font-black uppercase italic tracking-tight text-white mb-2">
                            No active plan
                        </h2>
                        <p className="text-zinc-400 max-w-md mx-auto mb-6">
                            Generate a structured multi-week plan with a base, build and taper phase, then pull sessions on demand.
                        </p>
                        <Button size="lg" onClick={() => setShowGenerator(true)}>
                            <Plus size={18} className="mr-2" />
                            Build my plan
                        </Button>
                    </div>
                )}
            </main>

            <ConfirmationModal
                isOpen={showDeleteConfirm}
                onClose={() => setShowDeleteConfirm(false)}
                onConfirm={() => void handleDelete()}
                title="Delete Training Plan?"
                message="This deletes the plan and all of its scheduled sessions. This action cannot be undone."
                confirmText="Delete"
                isDangerous={true}
                isLoading={deleting}
            />
        </div>
    );
};

export default TrainingPlanPage;
