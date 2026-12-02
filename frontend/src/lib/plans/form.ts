// Generate form helpers (pure): default week start, default days per layout, body building.

import type { GenerateRequest, GoalMode, Weekday } from '../api/types.js';
import { WEEKDAYS } from './view.js';

/** Next Monday, or today when today is a Monday (same rule as the backend). */
export function defaultWeekStart(today: Date): string {
	const d = new Date(today.getFullYear(), today.getMonth(), today.getDate());
	const offset = (8 - d.getDay()) % 7; // getDay: 0 = Sunday, 1 = Monday
	d.setDate(d.getDate() + offset);
	return isoDate(d);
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

export interface GenerateForm {
	weekStart: string;
	sessions: number;
	minutes: number;
	goalMode: GoalMode;
	days: Weekday[];
	daysSince: string; // typed number
	unknownBreak: boolean;
}

export function generateBody(form: GenerateForm): GenerateRequest {
	const since = Number(form.daysSince);
	return {
		week_start: form.weekStart,
		sessions_per_week: form.sessions,
		max_session_min: form.minutes,
		goal_mode: form.goalMode,
		days: sortDays(form.days),
		days_since_last_session:
			form.unknownBreak || form.daysSince.trim() === '' || !Number.isInteger(since) || since < 0
				? 'unknown'
				: since
	};
}
