/** Date and range helpers shared by the training plan UI (mirrors the backend horizon rules). */

export const MIN_PLAN_WEEKS = 2;
export const MAX_PLAN_WEEKS = 12;
export const DEFAULT_PLAN_WEEKS = 8;
export const DEFAULT_TRAINING_DAYS = 4;
export const MAX_PLAN_GOAL_CHARS = 200;
export const MAX_PLAN_NOTES_CHARS = 500;

export function startOfToday(): Date {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate());
}

export function addDays(base: Date, days: number): Date {
    const next = new Date(base);
    next.setDate(next.getDate() + days);
    return next;
}

export function toIsoDate(date: Date): string {
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    return `${date.getFullYear()}-${month}-${day}`;
}

function parseIsoDate(value: string): Date | null {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
    if (!match) return null;
    const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
    return Number.isNaN(date.getTime()) ? null : date;
}

/** Whole weeks between today and an ISO date, rounded up like the backend. */
export function weeksUntil(isoDate: string): number | null {
    const parsed = parseIsoDate(isoDate);
    if (!parsed) return null;
    const days = Math.round((parsed.getTime() - startOfToday().getTime()) / 86_400_000);
    if (days <= 0) return null;
    return Math.ceil(days / 7);
}

export function clampTrainingDays(value: number | undefined): number {
    if (!value || Number.isNaN(value)) return DEFAULT_TRAINING_DAYS;
    return Math.min(7, Math.max(1, Math.round(value)));
}
