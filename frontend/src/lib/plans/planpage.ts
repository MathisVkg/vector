// TASK-016: the Plan page's order and its one main action (pure, unit tested).
//
// Header "Plan" (primary only without a block and without a plan this week) → "This week" card
// (draft / active / done / nothing planned) → "Current block" card → "Your plans" (every other
// plan: upcoming first, past weeks collapsed after 3).

import type { BlockRead, JobRead, PlanListItem } from '../api/types.js';

export type WeekState = 'draft' | 'active' | 'done' | 'none';

/** The main action of the "This week" card; `block` = the block card's "Plan week N" is the
 * main action and the card points to it instead of repeating it. */
export type WeekAction = 'activate' | 'today' | 'plan_next' | 'open_next' | 'plan' | 'block';

export interface ThisWeek {
	state: WeekState;
	plan: PlanListItem | null;
	/** the plan belongs to the current block (its week number), else null */
	blockWeek: number | null;
	done: number; // completed sessions
	total: number; // planned sessions
	main: WeekAction;
	/** `open_next`: next week is already planned (this plan id; the block's week when it has one) */
	next: { planId: number; week: number | null } | null;
	/** "Open week" next to the main action */
	open: boolean;
}

export interface BlockCard {
	/** the next block week to plan (null: all planned) */
	next: number | null;
	/** "Plan week N" is the page's main action (the week is done or its last day has passed) */
	primary: boolean;
	/** the block's next week is already planned: "Week N planned · Open" */
	planned: { week: number; planId: number } | null;
}

export interface PlanPage {
	headerPrimary: boolean;
	thisWeek: ThisWeek;
	block: BlockCard | null;
	upcoming: PlanListItem[];
	past: PlanListItem[];
}

export const PAST_SHOWN = 3;

/** The Monday after the week of `iso` (YYYY-MM-DD): "Plan next week". */
export function nextMonday(iso: string): string {
	const [y, m, d] = mondayOf(iso).split('-').map(Number);
	return new Date(Date.UTC(y, m - 1, d + 7)).toISOString().slice(0, 10);
}

/** Monday of the week of `iso` (YYYY-MM-DD), as YYYY-MM-DD. */
export function mondayOf(iso: string): string {
	const [y, m, d] = iso.split('-').map(Number);
	const date = new Date(Date.UTC(y, m - 1, d));
	date.setUTCDate(date.getUTCDate() - ((date.getUTCDay() + 6) % 7));
	return date.toISOString().slice(0, 10);
}

function nextBlockWeek(block: BlockRead): number | null {
	const planned = block.plans.map((p) => p.week_index);
	const last = planned.length ? Math.max(...planned) : 0;
	return last < block.weeks ? last + 1 : null;
}

/** The week the user should be doing now: the active plan of this week, else its draft (the
 * block's first), else nothing. */
export function thisWeekPlan(
	plans: PlanListItem[],
	today: string,
	block: BlockRead | null
): PlanListItem | null {
	const monday = mondayOf(today);
	const week = plans.filter((p) => p.week_start === monday);
	const active = week.find((p) => p.status === 'active');
	if (active) return active;
	const drafts = week
		.filter((p) => p.status === 'draft')
		.sort(
			(a, b) =>
				Number(b.block_id === block?.id && block !== null) -
					Number(a.block_id === block?.id && block !== null) || b.id - a.id
		);
	return drafts[0] ?? null;
}

export function planPage(plans: PlanListItem[], today: string, block: BlockRead | null): PlanPage {
	const monday = mondayOf(today);
	const plan = thisWeekPlan(plans, today, block);
	const total = plan?.sessions ?? 0;
	const done = plan?.completed_sessions ?? 0;
	let state: WeekState = 'none';
	if (plan?.status === 'draft') state = 'draft';
	else if (plan) state = total > 0 && done >= total ? 'done' : 'active';
	const lastDayPassed = Boolean(plan?.last_day && plan.last_day < today);

	let card: BlockCard | null = null;
	if (block) {
		const next = nextBlockWeek(block);
		const ahead = block.plans
			.filter((p) => p.week_start > monday)
			.sort((a, b) => a.week_index - b.week_index)[0];
		const planned = ahead ? { week: ahead.week_index, planId: ahead.plan_id } : null;
		const primary =
			next !== null &&
			planned === null &&
			(state === 'done' || state === 'none' || (state === 'active' && lastDayPassed));
		card = { next, primary, planned };
	}

	// next week already planned (the block's next week, else any plan of next week)
	const nextStart = nextMonday(monday);
	const loose = plans
		.filter((p) => p.week_start === nextStart && p.status !== 'archived')
		.sort((a, b) => b.id - a.id)[0];
	const next = card?.planned
		? { planId: card.planned.planId, week: card.planned.week }
		: loose
			? { planId: loose.id, week: null }
			: null;

	let main: WeekAction;
	if (card?.primary) main = 'block';
	else if (state === 'draft') main = 'activate';
	else if (state === 'active') main = 'today';
	else if (state === 'done') main = next ? 'open_next' : 'plan_next';
	else main = 'plan';
	const blockWeek = plan && block && plan.block_id === block.id ? (plan.week_index ?? null) : null;

	const others = plans.filter((p) => p.id !== plan?.id);
	const upcoming = others
		.filter((p) => p.week_start >= monday)
		.sort((a, b) => a.week_start.localeCompare(b.week_start) || b.id - a.id);
	const past = others
		.filter((p) => p.week_start < monday)
		.sort((a, b) => b.week_start.localeCompare(a.week_start) || b.id - a.id);

	return {
		headerPrimary: !block && state === 'none',
		thisWeek: { state, plan, blockWeek, done, total, main, next, open: plan !== null },
		block: card,
		upcoming,
		past
	};
}

/** What a finished planner job does on the Plan page: a done job closes by itself with a short
 * confirmation (about 6 s) and a link; a failed or stopped one stays (Retry / Close). */
export function jobOutcome(
	job: JobRead
): { close: true; key: string; target: { kind: 'block' | 'plan'; id: number } | null } | null {
	if (job.status !== 'done') return null;
	const r = job.result ?? {};
	if (job.kind === 'block_start' && r.block_id !== undefined)
		return { close: true, key: 'job_done_block', target: { kind: 'block', id: r.block_id } };
	if (job.kind === 'block_next_week' && r.plan_id !== undefined)
		return { close: true, key: 'job_done_week', target: { kind: 'plan', id: r.plan_id } };
	return { close: true, key: 'job_done_plan', target: null };
}

export const CONFIRM_MS = 6000;
