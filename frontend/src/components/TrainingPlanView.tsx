import { Fragment, useState } from 'react';
import { CheckCircle2, ChevronDown, Clock, Flame } from 'lucide-react';

import TrainingPlanSessionDetail from './TrainingPlanSessionDetail';
import { DifficultyPill, StatusBadge } from './TrainingPlanBadges';
import {
    PlanSessionCounters,
    TrainingPlan,
    TrainingSessionBrief,
} from '../types';

interface TrainingPlanViewProps {
    plan: TrainingPlan;
    /**
     * Apply a single atomic update against the latest plan state. The parent
     * must run the updater against its current plan (functional setState) so
     * rapid updates never overwrite each other.
     */
    onPlanChange: (updater: (current: TrainingPlan) => TrainingPlan) => void;
    /** Called when a generation consumed a weekly quota slot; parent refreshes usage. */
    onQuotaConsumed: () => void;
}

interface SessionCardProps {
    session: TrainingSessionBrief;
    expanded: boolean;
    onToggle: () => void;
}

const SessionCard = ({ session, expanded, onToggle }: SessionCardProps) => (
    <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        className={`w-full text-left bg-zinc-950/60 border rounded-xl p-4 transition-colors ${
            expanded
                ? 'border-cp-yellow/60'
                : 'border-zinc-800 hover:border-zinc-600'
        }`}
    >
        <div className="flex items-center justify-between gap-2 mb-1.5">
            <span className="text-[10px] font-bold uppercase tracking-widest text-zinc-500">
                Day {session.day}
            </span>
            <StatusBadge status={session.status} />
        </div>
        <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
                <h4 className="font-bold text-white text-sm line-clamp-2">{session.sessionLabel}</h4>
                <p className="text-xs text-zinc-500 mt-0.5 truncate">{session.focus}</p>
            </div>
            <ChevronDown
                size={16}
                className={`shrink-0 mt-0.5 text-zinc-500 transition-transform ${expanded ? 'rotate-180' : ''}`}
            />
        </div>
        <div className="flex flex-wrap items-center gap-2 mt-3 text-xs text-zinc-400">
            <span className="inline-flex items-center gap-1">
                <Clock size={12} className="text-cp-yellow" />
                {session.targetDurationMinutes} min
            </span>
            <span className="inline-flex items-center gap-1">
                <Flame size={12} className="text-cp-yellow" />
                {session.intensity}
            </span>
            {session.perceivedDifficulty && <DifficultyPill difficulty={session.perceivedDifficulty} />}
        </div>
    </button>
);

const TrainingPlanView = ({ plan, onPlanChange, onQuotaConsumed }: TrainingPlanViewProps) => {
    const [expandedSessionId, setExpandedSessionId] = useState<string | null>(null);

    /**
     * Patch one session AND (optionally) the plan counters in a single atomic
     * update: one `onPlanChange` call, so the weeks patch is never overwritten
     * by the counters patch.
     */
    const handleSessionChange = (
        weekNumber: number,
        sessionId: string,
        patch: Partial<TrainingSessionBrief>,
        counters?: PlanSessionCounters,
    ) => {
        onPlanChange((current) => ({
            ...current,
            ...(counters ?? {}),
            weeks: current.weeks.map((week) => {
                if (week.weekNumber !== weekNumber) return week;
                return {
                    ...week,
                    sessions: week.sessions.map((session) =>
                        session.sessionId === sessionId ? { ...session, ...patch } : session,
                    ),
                };
            }),
        }));
    };

    if (plan.weeks.length === 0) {
        return (
            <section className="bg-zinc-900/50 border border-zinc-800 rounded-2xl p-6 md:p-8">
                <p className="text-sm text-zinc-500">No weeks were generated for this plan.</p>
            </section>
        );
    }

    return (
        <div className="space-y-4">
            {plan.weeks.map((week) => {
                const completed = week.sessions.filter((session) => session.status === 'completed').length;
                return (
                    <section
                        key={week.weekNumber}
                        className="bg-zinc-900/50 border border-zinc-800 rounded-2xl p-5 md:p-6"
                    >
                        <div className="flex flex-wrap items-center gap-2 mb-1">
                            <span className="text-xs font-bold uppercase tracking-widest text-cp-yellow">
                                Week {week.weekNumber}
                            </span>
                            <span className="text-[10px] font-bold uppercase tracking-wider text-zinc-400 bg-zinc-800 border border-zinc-700 rounded-full px-2 py-0.5">
                                {week.phase}
                            </span>
                            <span className="ml-auto inline-flex items-center gap-1 text-xs text-zinc-500">
                                <CheckCircle2 size={12} className="text-cp-yellow" />
                                {completed}/{week.sessions.length} done
                            </span>
                        </div>
                        <h3 className="font-bold text-white text-sm mb-4">{week.theme}</h3>

                        <div className="grid sm:grid-cols-2 grid-flow-dense gap-3">
                            {week.sessions.map((session) => (
                                <Fragment key={session.sessionId}>
                                    <SessionCard
                                        session={session}
                                        expanded={expandedSessionId === session.sessionId}
                                        onToggle={() =>
                                            setExpandedSessionId(
                                                expandedSessionId === session.sessionId ? null : session.sessionId,
                                            )
                                        }
                                    />
                                    {expandedSessionId === session.sessionId && (
                                        <div className="sm:col-span-2">
                                            <TrainingPlanSessionDetail
                                                planId={plan.planId}
                                                session={session}
                                                onSessionChange={(patch, counters) =>
                                                    handleSessionChange(
                                                        week.weekNumber,
                                                        session.sessionId,
                                                        patch,
                                                        counters,
                                                    )
                                                }
                                                onQuotaConsumed={onQuotaConsumed}
                                            />
                                        </div>
                                    )}
                                </Fragment>
                            ))}
                        </div>
                    </section>
                );
            })}
        </div>
    );
};

export default TrainingPlanView;
