import { useEffect, useMemo, useState } from 'react';
import { AlertCircle, CalendarDays, CalendarRange, Loader2, Sparkles } from 'lucide-react';

import Button from './Button';
import { useAuth } from '../context/AuthContext';
import { describeTrainingPlanError, generateTrainingPlan } from '../services/trainingPlanService';
import { TrainingPlan, TrainingPlanGenerateRequest } from '../types';
import {
    DEFAULT_PLAN_WEEKS,
    DEFAULT_TRAINING_DAYS,
    MAX_PLAN_GOAL_CHARS,
    MAX_PLAN_NOTES_CHARS,
    MAX_PLAN_WEEKS,
    MIN_PLAN_WEEKS,
    addDays,
    clampTrainingDays,
    startOfToday,
    toIsoDate,
    weeksUntil,
} from '../utils/trainingPlanForm';

const DAY_OPTIONS = [1, 2, 3, 4, 5, 6, 7];

type HorizonMode = 'weeks' | 'date';

interface TrainingPlanGeneratorProps {
    onCreated: (plan: TrainingPlan) => void;
    onCancel?: () => void;
}

const TrainingPlanGenerator = ({ onCreated, onCancel }: TrainingPlanGeneratorProps) => {
    const { userProfile: profile } = useAuth();

    const [goal, setGoal] = useState('');
    const [mode, setMode] = useState<HorizonMode>('weeks');
    const [weeksTotal, setWeeksTotal] = useState(DEFAULT_PLAN_WEEKS);
    const [targetDate, setTargetDate] = useState('');
    const [daysPerWeek, setDaysPerWeek] = useState(DEFAULT_TRAINING_DAYS);
    const [notes, setNotes] = useState('');
    const [submitting, setSubmitting] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [prefilled, setPrefilled] = useState(false);

    // Pre-fill once, as soon as the profile is available (it can load after mount).
    useEffect(() => {
        if (prefilled || !profile) return;

        if (profile.primary_goal) {
            setGoal((current) => current || profile.primary_goal || '');
        }
        setDaysPerWeek(clampTrainingDays(profile.training_days_per_week));

        const prefillDate = (profile.target_race_date ?? '').slice(0, 10);
        const prefillWeeks = prefillDate ? weeksUntil(prefillDate) : null;
        if (prefillWeeks !== null && prefillWeeks >= MIN_PLAN_WEEKS && prefillWeeks <= MAX_PLAN_WEEKS) {
            setTargetDate(prefillDate);
            setMode('date');
        }

        setPrefilled(true);
    }, [profile, prefilled]);

    const today = useMemo(() => startOfToday(), []);
    const minDate = useMemo(() => toIsoDate(addDays(today, 8)), [today]);
    const maxDate = useMemo(() => toIsoDate(addDays(today, 84)), [today]);

    const goalError = goal.trim().length === 0
        ? 'Describe your goal so the coach can tailor the plan.'
        : null;

    const dateWeeks = mode === 'date' && targetDate ? weeksUntil(targetDate) : null;
    const dateError = mode === 'date'
        ? !targetDate
            ? 'Pick a target date.'
            : dateWeeks === null
                ? 'Target date must be in the future.'
                : dateWeeks < MIN_PLAN_WEEKS || dateWeeks > MAX_PLAN_WEEKS
                    ? `Target date must be ${MIN_PLAN_WEEKS}-${MAX_PLAN_WEEKS} weeks out (this is ${dateWeeks}).`
                    : null
        : null;

    const weeksError = mode === 'weeks' && (weeksTotal < MIN_PLAN_WEEKS || weeksTotal > MAX_PLAN_WEEKS)
        ? `Choose between ${MIN_PLAN_WEEKS} and ${MAX_PLAN_WEEKS} weeks.`
        : null;

    const canSubmit = !submitting && !goalError && (mode === 'weeks' ? !weeksError : !dateError);

    const handleSubmit = async (event: React.FormEvent) => {
        event.preventDefault();
        if (!canSubmit) return;

        setSubmitting(true);
        setError(null);

        const payload: TrainingPlanGenerateRequest = {
            goal: goal.trim(),
            trainingDaysPerWeek: daysPerWeek,
        };
        if (mode === 'date' && targetDate) {
            payload.targetDate = targetDate;
        } else {
            payload.weeksTotal = weeksTotal;
        }
        const trimmedNotes = notes.trim();
        if (trimmedNotes) payload.notes = trimmedNotes;

        try {
            const plan = await generateTrainingPlan(payload);
            onCreated(plan);
        } catch (err) {
            setError(describeTrainingPlanError(err, 'Failed to build your training plan. Please try again.'));
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <div className="bg-zinc-900 border border-zinc-800 rounded-2xl p-6 md:p-8">
            <div className="flex items-start gap-4 mb-6">
                <div className="p-3 bg-cp-yellow/10 rounded-xl text-cp-yellow shrink-0">
                    <CalendarRange size={24} />
                </div>
                <div>
                    <h2 className="text-xl md:text-2xl font-black uppercase italic tracking-tight text-white">
                        Build your training plan
                    </h2>
                    <p className="text-zinc-400 text-sm mt-1">
                        Set the horizon and weekly frequency. The coach lays out the macrocycle; you generate each session on demand.
                    </p>
                </div>
            </div>

            <form onSubmit={handleSubmit} className="space-y-6">
                {/* Goal */}
                <div className="space-y-2">
                    <label htmlFor="plan-goal" className="text-sm font-medium text-zinc-400">
                        Goal
                    </label>
                    <input
                        id="plan-goal"
                        type="text"
                        value={goal}
                        onChange={(e) => setGoal(e.target.value)}
                        maxLength={MAX_PLAN_GOAL_CHARS}
                        placeholder="e.g. Sub-90 minute Hyrox finish"
                        className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white placeholder:text-zinc-600 focus:border-cp-yellow focus:outline-none"
                    />
                    {goalError && goal.length > 0 ? (
                        <p className="text-xs text-red-400">{goalError}</p>
                    ) : (
                        <p className="text-xs text-zinc-500">
                            Required — the coach anchors the whole macrocycle on it.
                        </p>
                    )}
                </div>

                {/* Horizon mode */}
                <div className="space-y-3">
                    <span className="text-sm font-medium text-zinc-400">Plan length</span>
                    <div className="grid grid-cols-2 gap-1 rounded-xl bg-zinc-950 p-1 border border-zinc-800">
                        <button
                            type="button"
                            onClick={() => setMode('weeks')}
                            aria-pressed={mode === 'weeks'}
                            className={`flex items-center justify-center gap-2 py-2 rounded-lg text-sm font-bold uppercase tracking-wider transition-colors ${mode === 'weeks' ? 'bg-cp-yellow text-black' : 'text-zinc-400 hover:text-white'}`}
                        >
                            <CalendarRange size={16} />
                            Duration
                        </button>
                        <button
                            type="button"
                            onClick={() => setMode('date')}
                            aria-pressed={mode === 'date'}
                            className={`flex items-center justify-center gap-2 py-2 rounded-lg text-sm font-bold uppercase tracking-wider transition-colors ${mode === 'date' ? 'bg-cp-yellow text-black' : 'text-zinc-400 hover:text-white'}`}
                        >
                            <CalendarDays size={16} />
                            Target date
                        </button>
                    </div>

                    {mode === 'weeks' ? (
                        <div className="space-y-2">
                            <div className="flex items-center justify-between text-sm">
                                <label htmlFor="plan-weeks" className="text-zinc-400">Duration</label>
                                <span className="font-mono font-bold text-white">{weeksTotal} weeks</span>
                            </div>
                            <input
                                id="plan-weeks"
                                type="range"
                                min={MIN_PLAN_WEEKS}
                                max={MAX_PLAN_WEEKS}
                                step={1}
                                value={weeksTotal}
                                onChange={(e) => setWeeksTotal(Number(e.target.value))}
                                className="w-full accent-cp-yellow"
                            />
                            <p className="text-xs text-zinc-500">Between {MIN_PLAN_WEEKS} and {MAX_PLAN_WEEKS} weeks.</p>
                        </div>
                    ) : (
                        <div className="space-y-2">
                            <label htmlFor="plan-target-date" className="text-sm text-zinc-400">
                                Target / race date
                            </label>
                            <input
                                id="plan-target-date"
                                type="date"
                                value={targetDate}
                                min={minDate}
                                max={maxDate}
                                onChange={(e) => setTargetDate(e.target.value)}
                                className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none [color-scheme:dark]"
                            />
                            {dateError ? (
                                <p className="text-xs text-red-400">{dateError}</p>
                            ) : (
                                <p className="text-xs text-zinc-500">
                                    {dateWeeks !== null
                                        ? `${dateWeeks} weeks out — inside the ${MIN_PLAN_WEEKS}-${MAX_PLAN_WEEKS} week range.`
                                        : `Pick a date ${MIN_PLAN_WEEKS}-${MAX_PLAN_WEEKS} weeks out.`}
                                </p>
                            )}
                        </div>
                    )}
                </div>

                {/* Days per week */}
                <div className="space-y-2">
                    <label htmlFor="plan-days" className="text-sm font-medium text-zinc-400">
                        Training days per week
                    </label>
                    <select
                        id="plan-days"
                        value={daysPerWeek}
                        onChange={(e) => setDaysPerWeek(Number(e.target.value))}
                        className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white focus:border-cp-yellow focus:outline-none"
                    >
                        {DAY_OPTIONS.map((days) => (
                            <option key={days} value={days}>
                                {days} {days === 1 ? 'day' : 'days'} per week
                            </option>
                        ))}
                    </select>
                </div>

                {/* Notes */}
                <div className="space-y-2">
                    <div className="flex items-center justify-between">
                        <label htmlFor="plan-notes" className="text-sm font-medium text-zinc-400">
                            Notes <span className="text-zinc-600">(optional)</span>
                        </label>
                        <span className="text-xs font-mono text-zinc-500">
                            {notes.length}/{MAX_PLAN_NOTES_CHARS}
                        </span>
                    </div>
                    <textarea
                        id="plan-notes"
                        value={notes}
                        onChange={(e) => setNotes(e.target.value)}
                        maxLength={MAX_PLAN_NOTES_CHARS}
                        placeholder="Equipment, travel weeks, injuries, preferred session length..."
                        className="w-full bg-zinc-950 border border-zinc-800 rounded-lg px-4 py-3 text-white placeholder:text-zinc-600 focus:border-cp-yellow focus:outline-none min-h-[90px]"
                    />
                </div>

                {error && (
                    <div className="flex items-start gap-3 p-4 bg-red-500/10 border border-red-500/30 rounded-xl">
                        <AlertCircle className="text-red-400 shrink-0 mt-0.5" size={18} />
                        <p className="text-sm text-red-300">{error}</p>
                    </div>
                )}

                <div className="flex flex-col sm:flex-row sm:items-center gap-3 pt-2">
                    <Button
                        type="submit"
                        size="lg"
                        disabled={!canSubmit}
                        className="w-full sm:w-auto sm:flex-1 font-bold uppercase tracking-widest"
                    >
                        {submitting ? (
                            <>
                                <Loader2 className="mr-2 animate-spin" size={18} />
                                Building plan...
                            </>
                        ) : (
                            <>
                                <Sparkles className="mr-2" size={18} />
                                Generate Plan
                            </>
                        )}
                    </Button>
                    {onCancel && (
                        <Button type="button" variant="secondary" size="lg" onClick={onCancel} disabled={submitting}>
                            Cancel
                        </Button>
                    )}
                </div>

                <p className="text-xs text-zinc-500">
                    Building a plan uses one weekly generation slot, shared with workout generation.
                </p>
            </form>
        </div>
    );
};

export default TrainingPlanGenerator;
