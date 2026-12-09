// Plan form helpers (pure): default week start, default days per layout, days since.

import type { Weekday } from '../api/types.js';
import { WEEKDAYS } from './view.js';

/** TASK-016: a started week is planned only with at least this many training days left. */
export const MIN_DAYS_LEFT = 2;

/** Monday = 0 … Sunday = 6. */
function weekdayIndex(d: Date): number {
	return (d.getDay() + 6) % 7;
}

/**
 * The default start week (same rule as the backend). Without days: next Monday, or today when
 * today is a Monday. TASK-016, with the chosen training days: this week's Monday when at least
 * two of them are today or later, else next Monday.
 */
export function defaultWeekStart(today: Date, days?: Weekday[]): string {
	const d = new Date(today.getFullYear(), today.getMonth(), today.getDate());
	if (days) {
		const now = weekdayIndex(d);
		const left = days.filter((day) => WEEKDAYS.indexOf(day) >= now).length;
		d.setDate(d.getDate() - now + (left >= MIN_DAYS_LEFT ? 0 : 7));
		return isoDate(d);
	}
	const offset = (8 - d.getDay()) % 7; // getDay: 0 = Sunday, 1 = Monday
	d.setDate(d.getDate() + offset);
	return isoDate(d);
}

export interface WeekCheck {
	/** the chosen week contains today (it has started, and today is not its Monday) */
	started: boolean;
	/** the chosen days that are today or later (all of them when the week hasn't started) */
	left: Weekday[];
	/** too few days left: the sheet moves to next Monday */
	moveTo: string | null;
}

/** TASK-016: what a started week means for the chosen days (days before today are dropped). */
export function checkWeek(weekStart: string, today: Date, days: Weekday[]): WeekCheck {
	if (!/^\d{4}-\d{2}-\d{2}$/.test(weekStart)) return { started: false, left: days, moveTo: null };
	const [y, m, d] = weekStart.split('-').map(Number);
	const start = new Date(y, m - 1, d);
	const day = new Date(today.getFullYear(), today.getMonth(), today.getDate());
	const offset = Math.round((day.getTime() - start.getTime()) / 86_400_000);
	if (offset <= 0 || offset > 6) return { started: false, left: days, moveTo: null };
	const left = days.filter((x) => WEEKDAYS.indexOf(x) >= offset);
	const next = new Date(start);
	next.setDate(start.getDate() + 7);
	return { started: true, left, moveTo: left.length < MIN_DAYS_LEFT ? isoDate(next) : null };
}

/** TASK-016: "Mon 7 December – Sun 13 December" parts, whatever the browser locale. */
export function weekRange(weekStart: string): {
	fromDay: Weekday;
	from: string;
	toDay: Weekday;
	to: string;
} | null {
	if (!/^\d{4}-\d{2}-\d{2}$/.test(weekStart)) return null;
	const [y, m, d] = weekStart.split('-').map(Number);
	const start = new Date(y, m - 1, d);
	const end = new Date(y, m - 1, d + 6);
	const text = (x: Date) => `${x.getDate()} ${x.toLocaleDateString('en-GB', { month: 'long' })}`;
	return {
		fromDay: WEEKDAYS[weekdayIndex(start)],
		from: text(start),
		toDay: WEEKDAYS[weekdayIndex(end)],
		to: text(end)
	};
}

export function isoDate(d: Date): string {
	const pad = (n: number) => String(n).padStart(2, '0');
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function isMonday(iso: string): boolean {
	const [y, m, d] = iso.split('-').map(Number);
	return new Date(y, m - 1, d).getDay() === 1;
}

/** Layout days in week order, or [] when the rules have no layout for that count. */
export function layoutDays(
	layouts: Record<string, { example_days: string[] }>,
	sessions: number
): Weekday[] {
	return ((layouts[String(sessions)]?.example_days ?? []) as Weekday[]).slice();
}

export function sortDays(days: Weekday[]): Weekday[] {
	return [...days].sort((a, b) => WEEKDAYS.indexOf(a) - WEEKDAYS.indexOf(b));
}

/**
 * Days between the last completed session and the first training day of the planned week
 * (TASK-010: pre-fills "days since your last session"). Null when the week has no days.
 */
export function daysSince(lastSession: string, weekStart: string, days: Weekday[]): number | null {
	if (!days.length || !/^\d{4}-\d{2}-\d{2}$/.test(weekStart)) return null;
	const first = Math.min(...days.map((d) => WEEKDAYS.indexOf(d)));
	const [y, m, d] = weekStart.split('-').map(Number);
	const [ly, lm, ld] = lastSession.split('-').map(Number);
	const start = Date.UTC(y, m - 1, d + first);
	const last = Date.UTC(ly, lm - 1, ld);
	return Math.max(0, Math.round((start - last) / 86_400_000));
}
