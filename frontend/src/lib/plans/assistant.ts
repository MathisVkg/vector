// Planner job and block views (pure, TASK-011 / 014): job progress lines, the block view and
// the "Assistant report" of an old assistant week. Message keys are returned with their params; the
// components translate them.

import type { BlockChange, BlockRead, JobRead, OutlineWeek, PlannerMeta } from '../api/types.js';
import { message } from '../i18n.js';
import { modifierMessage, type ModifierMessage } from './modifier.js';

// --- job progress -------------------------------------------------------------------------------

export type LineState = 'running' | 'done' | 'failed';

export interface JobLine {
	key: string; // message key, e.g. job_step_week
	params: Record<string, string>;
	state: LineState;
}

function weekOf(job: JobRead): string {
	const n = job.result?.week_index ?? job.request?.week_index;
	return typeof n === 'number' ? String(n) : '';
}

/** One line per step, in order: "Planning with the rules", "Writing the block outline", … */
export function jobLines(job: JobRead): JobLine[] {
	const week = job.kind === 'block_start' ? '1' : job.kind === 'block_next_week' ? weekOf(job) : '';
	const lines: JobLine[] = [];
	for (const s of job.steps) {
		const state: LineState = s.status;
		if (s.key === 'outline') lines.push({ key: 'job_step_outline', params: {}, state });
		else if (s.key === 'rules') {
			lines.push(
				week
					? { key: 'job_step_week', params: { n: week }, state }
					: { key: 'job_step_rules', params: {}, state }
			);
		} else if (s.key.startsWith('goal:')) {
			lines.push({ key: 'job_step_goal', params: { goal: s.key.slice(5) }, state });
		} else if (s.key === 'save') lines.push({ key: 'job_step_save', params: {}, state });
		else if (s.key === 'done') lines.push({ key: 'job_step_done', params: {}, state });
	}
	if (job.status === 'queued' && !lines.length) {
		lines.push({ key: 'job_step_queued', params: {}, state: 'running' });
	}
	return lines;
}

export function jobActive(job: JobRead | null): boolean {
	return job !== null && (job.status === 'queued' || job.status === 'running');
}

/** A failed or stopped job can run again with the same request. */
export function jobRetryable(job: JobRead): boolean {
	return (
		(job.status === 'failed' || job.status === 'stopped') &&
		['block_start', 'block_next_week', 'goal_test'].includes(job.kind)
	);
}

/** The card's title key per job kind. */
export function jobTitleKey(job: JobRead): string {
	if (job.kind === 'block_next_week') return 'job_title_week';
	if (job.kind === 'goal_test') return 'job_title_goal_test';
	return 'job_title_block';
}

/**
 * The job the Plan page shows: a running one, or one that finished in the last 10 minutes
 * (a failed or stopped one until it is closed). Old kinds (compare, strategy) never show.
 */
export function shownJob(job: JobRead | null, now = Date.now()): JobRead | null {
	if (!job || !['block_start', 'block_next_week', 'goal_test'].includes(job.kind)) return null;
	if (jobActive(job)) return job;
	const at = job.finished_at ? Date.parse(job.finished_at) : 0;
	return now - at < 10 * 60_000 ? job : null;
}

/** Where a finished job's result lives (the goal tester shows its own columns). */
export function jobTarget(
	job: JobRead
): { kind: 'block'; id: number } | { kind: 'plan'; id: number } | null {
	if (job.status !== 'done' || !job.result || job.kind === 'goal_test') return null;
	if (job.result.block_id !== undefined) return { kind: 'block', id: job.result.block_id };
	if (job.result.plan_id !== undefined) return { kind: 'plan', id: job.result.plan_id };
	return null;
}

// --- assistant report ---------------------------------------------------------------------------

export interface Report {
	byRules: boolean; // the rules planned the week (fallback, or a rule plan)
	model: string | null;
	seconds: number | null;
	issues: number;
	repairRounds: number;
	fixes: number;
	fallbackReason: string | null;
	texts: number;
}

export function report(meta: PlannerMeta | null | undefined): Report | null {
	// TASK-012: rule and strategist weeks have no assistant report (TASK-022: nor mobility only)
	if (!meta || ['rule', 'strategist', 'mobility_only'].includes(meta.planner)) return null;
	return {
		byRules: meta.planner === 'rule_fallback',
		model: meta.model ?? null,
		seconds: meta.total_ms !== undefined ? Math.round(meta.total_ms / 1000) : null,
		issues: meta.violations_before_repair?.count ?? 0,
		repairRounds: meta.repair_rounds ?? 0,
		fixes: meta.deterministic_repairs?.length ?? 0,
		fallbackReason: meta.fallback_reason ?? null,
		texts: meta.texts_replaced ?? 0
	};
}

// --- block view ---------------------------------------------------------------------------------

export interface BlockWeekView {
	index: number; // 1..4
	focus: string;
	/** TASK-016: the title is the plain "Week N" (not repeated under the week label) */
	plainTitle: boolean;
	intent: string;
	volume: 'low' | 'normal' | 'high';
	deload: boolean;
	planId: number | null;
	planStatus: string | null;
	report: Report | null;
	modifier: ModifierMessage | null; // §9 break / deload notice of the planned week
	state: 'planned' | 'next' | 'later';
}

/** TASK-015: a week's title from its keys ("Pulling focus · Higher volume"); an older block
 * keeps the model's title. */
export function weekTitle(w: OutlineWeek | undefined, n: number): string {
	if (w?.title_keys?.length)
		return w.title_keys.map((k) => message(k, { n: String(n) })).join(' · ');
	return w?.focus || message('week_title_plain', { n: String(n) });
}

/** TASK-016: a week whose title is only "Week N". */
export function isPlainTitle(w: OutlineWeek | undefined): boolean {
	if (w?.title_keys?.length) return w.title_keys.every((k) => k === 'week_title_plain');
	return !w?.focus;
}

export function blockView(block: BlockRead): { weeks: BlockWeekView[]; next: number | null } {
	const byIndex = new Map(block.plans.map((p) => [p.week_index, p]));
	const planned = block.plans.map((p) => p.week_index);
	const lastPlanned = planned.length ? Math.max(...planned) : 0;
	const next = lastPlanned < block.weeks ? lastPlanned + 1 : null;
	const weeks = Array.from({ length: block.weeks }, (_, i) => {
		const index = i + 1;
		const w = block.outline.weeks[i];
		const plan = byIndex.get(index) ?? null;
		return {
			index,
			focus: weekTitle(w, index),
			plainTitle: isPlainTitle(w),
			intent: w?.intent || (w?.intent_key ? message(w.intent_key) : ''),
			volume: w?.volume_level ?? 'normal',
			deload: w?.deload ?? false,
			planId: plan?.plan_id ?? null,
			planStatus: plan?.status ?? null,
			report: report(plan?.planner_meta),
			modifier: modifierMessage(plan?.modifier ?? null),
			state: plan ? 'planned' : index === next ? 'next' : 'later'
		} satisfies BlockWeekView;
	});
	return { weeks, next };
}

/** TASK-026: the exercises this block changed after the last one (its first week's plan). */
export function blockChanges(block: Pick<BlockRead, 'plans'>): BlockChange[] {
	const first = block.plans.find((p) => p.week_index === 1);
	return first?.planner_meta?.block_changes ?? [];
}
