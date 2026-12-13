import {
    PerceivedDifficulty,
    SessionStatus,
} from '../types';

const STATUS_BADGES: Record<SessionStatus, { label: string; className: string }> = {
    pending: { label: 'Pending', className: 'bg-zinc-800 text-zinc-400 border-zinc-700' },
    generated: { label: 'Generated', className: 'bg-sky-500/10 text-sky-300 border-sky-500/30' },
    completed: { label: 'Completed', className: 'bg-cp-yellow/10 text-cp-yellow border-cp-yellow/30' },
    skipped: { label: 'Skipped', className: 'bg-red-500/10 text-red-300 border-red-500/30' },
};

const DIFFICULTY_LABELS: Record<PerceivedDifficulty, string> = {
    too_easy: 'Too easy',
    just_right: 'Just right',
    too_hard: 'Too hard',
};

/** Colored pill for a session lifecycle status (pending / generated / completed / skipped). */
export const StatusBadge = ({ status }: { status: SessionStatus }) => {
    const badge = STATUS_BADGES[status] ?? STATUS_BADGES.pending;
    return (
        <span
            className={`shrink-0 text-[10px] font-bold uppercase tracking-wider border rounded-full px-2 py-0.5 ${badge.className}`}
        >
            {badge.label}
        </span>
    );
};

/** Small pill for an optional perceived-difficulty feedback value. */
export const DifficultyPill = ({ difficulty }: { difficulty: PerceivedDifficulty }) => (
    <span className="inline-flex items-center text-[10px] font-bold uppercase tracking-wider text-zinc-300 bg-zinc-800 border border-zinc-700 rounded-full px-2 py-0.5">
        {DIFFICULTY_LABELS[difficulty] ?? difficulty}
    </span>
);

/** Human label for a perceived-difficulty value. */
export const DifficultyLabel = ({ difficulty }: { difficulty: PerceivedDifficulty }) => (
    <>{DIFFICULTY_LABELS[difficulty] ?? difficulty}</>
);
