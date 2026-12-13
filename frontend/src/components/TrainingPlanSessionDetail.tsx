import { useEffect, useRef, useState } from 'react';
import {
    AlertCircle,
    CheckCircle2,
    Loader2,
    RefreshCw,
    RotateCcw,
    SkipForward,
    Timer,
} from 'lucide-react';

import Button from './Button';
import MarkdownRenderer from './MarkdownRenderer';
import WorkoutTimer from './WorkoutTimer';
import { StatusBadge, DifficultyPill, DifficultyLabel } from './TrainingPlanBadges';
import {
    GeneratedWorkout,
    PerceivedDifficulty,
    PlanSessionCounters,
    SessionStatus,
    TrainingSessionBrief,
} from '../types';
import {
    describeTrainingPlanError,
    generatePlanSession,
    updatePlanSession,
} from '../services/trainingPlanService';

interface TrainingPlanSessionDetailProps {
    planId: string;
    session: TrainingSessionBrief;
    /**
     * Patch the session card in the parent view without a reload. Optional
     * `counters` are merged into the same atomic plan update so the card and
     * the progress bar never clobber each other.
     */
    onSessionChange: (patch: Partial<TrainingSessionBrief>, counters?: PlanSessionCounters) => void;
    /** Called when a generation consumed a weekly quota slot (cached === false). */
    onQuotaConsumed: () => void;
}

const MAX_NOTES_CHARS = 500;

const DIFFICULTY_OPTIONS: PerceivedDifficulty[] = ['too_easy', 'just_right', 'too_hard'];

const TrainingPlanSessionDetail = ({
    planId,
    session,
    onSessionChange,
    onQuotaConsumed,
}: TrainingPlanSessionDetailProps) => {
    const [workout, setWorkout] = useState<GeneratedWorkout | null>(null);
    const [loadingWorkout, setLoadingWorkout] = useState(false);
    const [workoutError, setWorkoutError] = useState<string | null>(null);
    const [showTimer, setShowTimer] = useState(false);
    const [updatingStatus, setUpdatingStatus] = useState(false);
    const [savingNotes, setSavingNotes] = useState(false);
    const [feedbackError, setFeedbackError] = useState<string | null>(null);
    const [notesDraft, setNotesDraft] = useState(session.notes ?? '');

    const autoLoadRef = useRef(false);

    // Refresh the local notes draft when the stored notes change underneath us.
    useEffect(() => {
        setNotesDraft(session.notes ?? '');
    }, [session.notes, session.sessionId]);

    const loadWorkout = async (forceRegenerate: boolean) => {
        setLoadingWorkout(true);
        setWorkoutError(null);
        try {
            const response = await generatePlanSession(planId, session.sessionId, forceRegenerate);
            if (response.workout) {
                setWorkout(response.workout);
                setShowTimer(false);
            }
            onSessionChange({
                status: response.status,
                hasWorkout: response.hasWorkout,
            });
            if (!response.cached) {
                // Fresh generation consumed a weekly slot; refresh usage counters.
                onQuotaConsumed();
            }
        } catch (error) {
            setWorkoutError(describeTrainingPlanError(error, 'Could not generate this workout. Please try again.'));
        } finally {
            setLoadingWorkout(false);
        }
    };

    // A cached workout already exists server-side: load it once automatically
    // (cached hit costs no quota).
    useEffect(() => {
        if (autoLoadRef.current || !session.hasWorkout || workout) return;
        autoLoadRef.current = true;
        void loadWorkout(false);
        // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional one-shot auto-load on expand
    }, [session.hasWorkout, workout]);

    const sendStatus = async (status: SessionStatus) => {
        setUpdatingStatus(true);
        setFeedbackError(null);
        try {
            const response = await updatePlanSession(planId, session.sessionId, { status });
            onSessionChange(
                {
                    status: response.status,
                    completedAt: response.completedAt,
                    perceivedDifficulty: response.perceivedDifficulty,
                    notes: response.notes,
                },
                {
                    completedSessionsCount: response.completedSessionsCount,
                    totalSessionsCount: response.totalSessionsCount,
                },
            );
        } catch (error) {
            setFeedbackError(describeTrainingPlanError(error, 'Could not update this session. Please try again.'));
        } finally {
            setUpdatingStatus(false);
        }
    };

    const sendDifficulty = async (difficulty: PerceivedDifficulty) => {
        setFeedbackError(null);
        try {
            const response = await updatePlanSession(planId, session.sessionId, { perceivedDifficulty: difficulty });
            onSessionChange(
                { perceivedDifficulty: response.perceivedDifficulty },
                {
                    completedSessionsCount: response.completedSessionsCount,
                    totalSessionsCount: response.totalSessionsCount,
                },
            );
        } catch (error) {
            setFeedbackError(describeTrainingPlanError(error, 'Could not save the difficulty. Please try again.'));
        }
    };

    const saveNotes = async () => {
        if (notesDraft === (session.notes ?? '')) return;
        setSavingNotes(true);
        setFeedbackError(null);
        try {
            const response = await updatePlanSession(planId, session.sessionId, { notes: notesDraft });
            onSessionChange({ notes: response.notes });
        } catch (error) {
            setFeedbackError(describeTrainingPlanError(error, 'Could not save the notes. Please try again.'));
        } finally {
            setSavingNotes(false);
        }
    };

    const reopenStatus: SessionStatus = session.hasWorkout ? 'generated' : 'pending';
    const isClosed = session.status === 'completed' || session.status === 'skipped';

    return (
        <div className="bg-zinc-950/70 border border-zinc-800 rounded-xl p-4 md:p-5 space-y-4">
            {/* Header: brief + planned intensity/duration */}
            <div className="flex items-start justify-between gap-3">
                <p className="text-sm text-zinc-300 leading-relaxed">{session.briefDescription}</p>
                <StatusBadge status={session.status} />
            </div>
            <div className="flex flex-wrap gap-2 text-xs text-zinc-400">
                <span className="bg-zinc-900 border border-zinc-800 rounded-full px-2.5 py-1">
                    {session.targetDurationMinutes} min
                </span>
                <span className="bg-zinc-900 border border-zinc-800 rounded-full px-2.5 py-1">
                    {session.intensity}
                </span>
                {session.perceivedDifficulty && <DifficultyPill difficulty={session.perceivedDifficulty} />}
            </div>

            {workoutError && (
                <div className="flex items-start gap-3 p-3 bg-red-500/10 border border-red-500/30 rounded-xl">
                    <AlertCircle className="text-red-400 shrink-0 mt-0.5" size={16} />
                    <p className="text-sm text-red-300">{workoutError}</p>
                </div>
            )}

            {/* Workout content */}
            {loadingWorkout && !workout && (
                <div className="flex items-center gap-2 py-6 text-sm text-zinc-400 justify-center">
                    <Loader2 className="animate-spin text-cp-yellow" size={18} />
                    Generating your workout...
                </div>
            )}

            {!workout && !loadingWorkout && (
                <div className="flex justify-center py-2">
                    <Button onClick={() => void loadWorkout(false)} disabled={loadingWorkout}>
                        {session.hasWorkout ? 'Load Workout' : 'Generate Workout'}
                    </Button>
                </div>
            )}

            {workout && (
                <div className="space-y-4">
                    {workout.coachNotes && (
                        <div className="bg-zinc-900 border border-zinc-800 rounded-xl p-4">
                            <p className="text-xs font-bold uppercase tracking-widest text-cp-yellow mb-2">
                                Coach notes
                            </p>
                            <MarkdownRenderer content={workout.coachNotes} compact />
                        </div>
                    )}

                    <div className="bg-zinc-900 border border-zinc-800 rounded-xl p-4 md:p-5">
                        <MarkdownRenderer content={workout.markdownContent} />
                    </div>

                    <div className="flex flex-wrap gap-2">
                        <Button
                            variant={showTimer ? 'secondary' : 'primary'}
                            onClick={() => setShowTimer((open) => !open)}
                        >
                            <Timer size={16} className="mr-2" />
                            {showTimer ? 'Hide Timer' : 'Start Timer'}
                        </Button>
                        <Button
                            variant="outline"
                            onClick={() => void loadWorkout(true)}
                            disabled={loadingWorkout}
                        >
                            {loadingWorkout ? (
                                <Loader2 size={16} className="mr-2 animate-spin" />
                            ) : (
                                <RefreshCw size={16} className="mr-2" />
                            )}
                            Regenerate
                        </Button>
                    </div>

                    {showTimer && (
                        <div className="bg-zinc-900 rounded-2xl border border-zinc-800 overflow-hidden shadow-2xl">
                            <WorkoutTimer config={workout.timerConfig} />
                        </div>
                    )}
                </div>
            )}

            {/* Completion feedback */}
            <div className="border-t border-zinc-800 pt-4 space-y-3">
                {feedbackError && (
                    <div className="flex items-start gap-3 p-3 bg-red-500/10 border border-red-500/30 rounded-xl">
                        <AlertCircle className="text-red-400 shrink-0 mt-0.5" size={16} />
                        <p className="text-sm text-red-300">{feedbackError}</p>
                    </div>
                )}

                <div className="flex flex-wrap gap-2">
                    {isClosed ? (
                        <Button
                            variant="outline"
                            size="sm"
                            onClick={() => void sendStatus(reopenStatus)}
                            disabled={updatingStatus}
                        >
                            <RotateCcw size={14} className="mr-1.5" />
                            Reopen
                        </Button>
                    ) : (
                        <>
                            <Button
                                size="sm"
                                onClick={() => void sendStatus('completed')}
                                disabled={updatingStatus}
                            >
                                <CheckCircle2 size={14} className="mr-1.5" />
                                Mark Completed
                            </Button>
                            <Button
                                variant="secondary"
                                size="sm"
                                onClick={() => void sendStatus('skipped')}
                                disabled={updatingStatus}
                            >
                                <SkipForward size={14} className="mr-1.5" />
                                Skip
                            </Button>
                        </>
                    )}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs text-zinc-500 uppercase tracking-wider font-bold">How did it feel?</span>
                    {DIFFICULTY_OPTIONS.map((option) => (
                        <button
                            key={option}
                            type="button"
                            onClick={() => void sendDifficulty(option)}
                            disabled={updatingStatus}
                            className={`text-xs font-bold rounded-full px-3 py-1 border transition-colors disabled:opacity-50 ${
                                session.perceivedDifficulty === option
                                    ? 'bg-cp-yellow text-black border-cp-yellow'
                                    : 'bg-zinc-900 text-zinc-300 border-zinc-700 hover:border-zinc-500'
                            }`}
                        >
                            <DifficultyLabel difficulty={option} />
                        </button>
                    ))}
                </div>

                <div className="flex items-center gap-2">
                    <input
                        type="text"
                        value={notesDraft}
                        maxLength={MAX_NOTES_CHARS}
                        onChange={(event) => setNotesDraft(event.target.value)}
                        placeholder="Optional note about this session (max 500 chars)"
                        className="flex-1 bg-zinc-900 border border-zinc-800 rounded-lg px-3 py-2 text-sm text-white placeholder-zinc-600 focus:outline-none focus:border-cp-yellow/60"
                    />
                    <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => void saveNotes()}
                        disabled={savingNotes || notesDraft === (session.notes ?? '')}
                    >
                        {savingNotes ? <Loader2 size={14} className="animate-spin" /> : 'Save note'}
                    </Button>
                </div>
            </div>
        </div>
    );
};

export default TrainingPlanSessionDetail;
