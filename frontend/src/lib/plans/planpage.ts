// TASK-016: the Plan page's order and its one main action (pure, unit tested).
//
// Header "Plan" (primary only without a block and without a plan this week) → "Current block"
// card (TASK-026: above the week, with the block's progress) → "This week" card (draft / active /
// done / nothing planned) → "Your plans" (blocks as one row with their weeks under it, then every
// other plan: upcoming first, past ones collapsed after 3).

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

export interface BlockStep {
	week: number;
	state: 'done' | 'current' | 'next';
	deload: boolean;
}

export interface BlockCard {
	/** this week in the block, 1–4 (0: the block hasn't started; `weeks` once it has ended) */
	week: number;
	ended: boolean;
	steps: BlockStep[];
	/** the last week is running or over and no later block exists: "Plan next block" */
	planNext: boolean;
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
	upcoming: PlanEntry[];
	past: PlanEntry[];
}

/** A row of "Your plans": a single week, or a block with its weeks (TASK-026). */
export type PlanEntry =
	| { kind: 'plan'; key: string; start: string; plan: PlanListItem }
	| {
			kind: 'block';
			key: string;
			start: string;
			/** the block's last day */
			end: string;
			block: BlockRead;
			plans: PlanListItem[];
	  };

export const PAST_SHOWN = 3;

function addDays(iso: string, days: number): string {
	const [y, m, d] = iso.split('-').map(Number);
	return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

/** The Monday after the week of `iso` (YYYY-MM-DD): "Plan next week". */
export function nextMonday(iso: string): string {
	return addDays(mondayOf(iso), 7);
}

/** Monday of the week of `iso` (YYYY-MM-DD), as YYYY-MM-DD. */
export function mondayOf(iso: string): string {
	const [y, m, d] = iso.split('-').map(Number);
	const date = new Date(Date.UTC(y, m - 1, d));
	date.setUTCDate(date.getUTCDate() - ((date.getUTCDay() + 6) % 7));
	return date.toISOString().slice(0, 10);
}

/** The last day (Sunday) of a block. */
export function blockEnd(block: BlockRead): string {
	return addDays(mondayOf(block.start_week), 7 * block.weeks - 1);
}

/** The block week `today` is in, by the calendar (below 1: not started, above `weeks`: over). */
function calendarWeek(block: BlockRead, today: string): number {
	const ms = Date.parse(mondayOf(today)) - Date.parse(mondayOf(block.start_week));
	return Math.round(ms / (7 * 86_400_000)) + 1;
}

/**
 * TASK-026: the block of the "Current block" card: the one this week's plan belongs to (whatever
 * its status: a block is "completed" as soon as its last week is planned), else the active one,
 * else the last block that has ended, as long as nothing was planned after it.
 */
export function currentBlock(
	plans: PlanListItem[],
	blocks: BlockRead[],
	today: string
): BlockRead | null {
	const running = blocks.find((b) => b.status === 'active') ?? null;
	const plan = thisWeekPlan(plans, today, running);
	const own = plan?.block_id ? blocks.find((b) => b.id === plan.block_id) : undefined;
	if (own) return own;
	if (running && !(plan && blockEnd(running) < today)) return running;
	if (plan) return null;
	const last = blocks
		.filter((b) => b.status === 'completed' && blockEnd(b) < today)
		.sort((a, b) => b.start_week.localeCompare(a.start_week) || b.id - a.id)[0];
	if (!last) return null;
	const end = blockEnd(last);
	return plans.some((p) => p.status !== 'archived' && p.week_start > end) ? null : last;
}

function blockSteps(block: BlockRead, week: number, ended: boolean): BlockStep[] {
	return Array.from({ length: block.weeks }, (_, i) => ({
		week: i + 1,
		state: ended || i + 1 < week ? 'done' : i + 1 === week ? 'current' : 'next',
		deload: block.outline.weeks[i]?.deload ?? false
	}));
}

/** "Your plans": each block with weeks is one row (all its weeks, this one too), every other
 * plan its own; `skip` is this week's plan (it has its card). */
function planEntries(
	plans: PlanListItem[],
	blocks: BlockRead[],
	skip: number | undefined
): PlanEntry[] {
	const out: PlanEntry[] = [];
	const inBlock = new Set<number>();
	for (const block of blocks) {
		const weeks = plans
			.filter((p) => p.block_id === block.id)
			.sort((a, b) => (a.week_index ?? 0) - (b.week_index ?? 0) || a.id - b.id);
		if (!weeks.length) continue;
		for (const p of weeks) inBlock.add(p.id);
		out.push({
			kind: 'block',
			key: `block-${block.id}`,
			start: block.start_week,
			end: blockEnd(block),
			block,
			plans: weeks
		});
	}
	for (const plan of plans) {
		if (plan.id === skip || inBlock.has(plan.id)) continue;
		out.push({ kind: 'plan', key: `plan-${plan.id}`, start: plan.week_start, plan });
	}
	return out;
}

const entryId = (e: PlanEntry) => (e.kind === 'block' ? e.block.id : e.plan.id);

function nextBlockWeek(block: BlockRead): number | null {
	if (block.status === 'archived') return null; // a newer block replaced it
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

export function planPage(
	plans: PlanListItem[],
	today: string,
	block: BlockRead | null,
	blocks: BlockRead[] = block ? [block] : []
): PlanPage {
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
		const own = plan?.block_id === block.id ? plan.week_index : null;
		const now = own ?? calendarWeek(block, today);
		const ended = now > block.weeks;
		const next = ended ? null : nextBlockWeek(block);
		const later = blocks.some((b) => b.id !== block.id && b.start_week > block.start_week);
		const ahead = block.plans
			.filter((p) => p.week_start > monday)
			.sort((a, b) => a.week_index - b.week_index)[0];
		const planned = ahead ? { week: ahead.week_index, planId: ahead.plan_id } : null;
		const primary =
			next !== null &&
			planned === null &&
			(state === 'done' || state === 'none' || (state === 'active' && lastDayPassed));
		card = {
			week: Math.min(Math.max(now, 0), block.weeks),
			ended,
			steps: blockSteps(block, now, ended),
			planNext: !later && next === null && now >= block.weeks,
			next,
			primary,
			planned
		};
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
	else if (card?.planNext && !next && (state === 'done' || (state === 'active' && lastDayPassed)))
		main = 'block';
	else if (state === 'draft') main = 'activate';
	else if (state === 'active') main = 'today';
	else if (state === 'done') main = next ? 'open_next' : 'plan_next';
	else main = 'plan';
	const blockWeek = plan && block && plan.block_id === block.id ? (plan.week_index ?? null) : null;

	const entries = planEntries(plans, blocks, plan?.id);
	const isPast = (e: PlanEntry) => (e.kind === 'block' ? e.end : e.start) < monday;
	const upcoming = entries
		.filter((e) => !isPast(e))
		.sort((a, b) => a.start.localeCompare(b.start) || entryId(b) - entryId(a));
	const past = entries
		.filter(isPast)
		.sort((a, b) => b.start.localeCompare(a.start) || entryId(b) - entryId(a));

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
