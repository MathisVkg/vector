// Today screen logic (pure): which state to show, the week strip, and the card view model.

import type { PlanItemRead, PlanRead, PlanSessionRead, Weekday } from './api/types.js';
import { WEEKDAYS } from './plans/view.js';

/** YYYY-MM-DD of a Date in the browser's time zone (not UTC). */
export function localIsoDate(d: Date): string {
	const pad = (n: number) => String(n).padStart(2, '0');
	return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function addDays(iso: string, days: number): string {
	const [y, m, d] = iso.split('-').map(Number);
	return localIsoDate(new Date(y, m - 1, d + days));
}

export type TodayState =
	| { kind: 'no_plan' }
	| { kind: 'training'; session: PlanSessionRead }
	| { kind: 'rest'; next: PlanSessionRead | null };

/**
 * - no active plan for this week -> no_plan;
 * - a session dated today -> training;
 * - otherwise rest, with the next session of the week (null when the week's sessions are over).
 */
export function todayState(plan: PlanRead | null, today: string): TodayState {
	if (!plan) return { kind: 'no_plan' };
	const sessions = sortedSessions(plan);
	const session = sessions.find((s) => s.date === today);
	if (session) return { kind: 'training', session };
	return { kind: 'rest', next: sessions.find((s) => s.date > today) ?? null };
}

export interface StripDay {
	date: string;
	weekday: Weekday;
	/** Template of the session that day ("A" / "B"), or null on a rest day. */
	template: string | null;
	isToday: boolean;
	kind: 'today' | 'train' | 'rest';
}

/** Seven days from the plan's Monday; training days carry their template. */
export function weekStrip(plan: PlanRead, today: string): StripDay[] {
	return WEEKDAYS.map((weekday, i) => {
		const date = addDays(plan.week_start, i);
		const session = plan.sessions.find((s) => s.date === date);
		const isToday = date === today;
		return {
			date,
			weekday,
			template: session?.template ?? null,
			isToday,
			kind: isToday ? 'today' : session ? 'train' : 'rest'
		};
	});
}

function sortedSessions(plan: PlanRead): PlanSessionRead[] {
	return [...plan.sessions].sort((a, b) => a.date.localeCompare(b.date) || a.order - b.order);
}

/** The session on `date`, or else the next one after it (null when the week has none left). */
export function sessionForDay(plan: PlanRead, date: string): PlanSessionRead | null {
	const sessions = sortedSessions(plan);
	return sessions.find((s) => s.date === date) ?? sessions.find((s) => s.date > date) ?? null;
}

/** Strip day selected when the page opens: today on a training day, else the next session. */
export function defaultSelectedDate(plan: PlanRead, today: string): string | null {
	return sessionForDay(plan, today)?.date ?? null;
}

export type SelectionMode =
	| 'today' // today's own session
	| 'day' // a training day picked in the strip
	| 'next' // a rest day: the next session after it
	| 'week_done'; // nothing left this week

export interface Selection {
	/** Strip day that gets the "selected" outline (null when nothing is left). */
	date: string | null;
	session: PlanSessionRead | null;
	mode: SelectionMode;
}

/**
 * Which cards Today shows. `picked` is the day tapped in the strip (null = the default).
 * - default on a training day -> today; default on a rest day -> the next session ("Up next");
 * - a picked training day -> that day; a picked rest day -> the next session after it.
 */
export function selection(plan: PlanRead, today: string, picked: string | null): Selection {
	const day = picked ?? today;
	const session = sessionForDay(plan, day);
	if (!session) return { date: picked, session: null, mode: 'week_done' };
	if (session.date === day) {
		return { date: day, session, mode: day === today ? 'today' : 'day' };
	}
	return { date: picked ?? session.date, session, mode: 'next' };
}

export interface SessionSummary {
	minutes: number;
	exercises: number;
	sets: number;
}

/** Header numbers: estimated minutes, exercises and sets (the finisher's rounds don't count). */
export function sessionSummary(session: PlanSessionRead): SessionSummary {
	const work = session.items.filter((i) => i.block !== 'finisher');
	return {
		minutes: Math.round(session.estimated_min),
		exercises: work.length,
		sets: work.reduce((n, i) => n + i.sets, 0)
	};
}

/** Items in session order: main, accessories, then the finisher. */
export function orderedItems(session: PlanSessionRead): PlanItemRead[] {
	const rank = { main: 0, accessory: 1, finisher: 2 } as const;
	return [...session.items].sort(
		(a, b) => rank[a.block] - rank[b.block] || a.order - b.order || a.id - b.id
	);
}

function range(min: number | null, max: number | null): string {
	if (min === null || max === null) return '';
	return min === max ? `${min}` : `${min}–${max}`;
}

export interface CardModel {
	number: string; // "01"
	sets: number;
	/** The big second number: "6–12" reps, "20–45 s", or "30 s" for the finisher. */
	target: string;
	unit: 'reps' | 'seconds' | 'interval';
	perSide: boolean;
	rir: string | null; // "1–2"
	rest: string; // "90 s"
	/** Finisher format, e.g. "30 s on / 30 s off". */
	interval: string | null;
	loads: number[];
	/** Segments of the set bar (none for the finisher). */
	setSegments: number;
	isFinisher: boolean;
}

export function cardModel(item: PlanItemRead, index: number): CardModel {
	const finisher = item.block === 'finisher';
	const seconds = item.seconds_min !== null;
	return {
		number: String(index + 1).padStart(2, '0'),
		sets: item.sets,
		target: finisher
			? `${item.seconds_max ?? 0} s`
			: seconds
				? `${range(item.seconds_min, item.seconds_max)} s`
				: range(item.reps_min, item.reps_max),
		unit: finisher ? 'interval' : seconds ? 'seconds' : 'reps',
		perSide: item.unilateral && !finisher,
		rir: item.rir_min !== null ? range(item.rir_min, item.rir_max) : null,
		rest: `${item.rest_sec} s`,
		interval: finisher ? `${item.seconds_max ?? 0} s on / ${item.rest_sec} s off` : null,
		loads: item.load_hint?.loads_kg ?? [],
		setSegments: finisher ? 0 : item.sets,
		isFinisher: finisher
	};
}
