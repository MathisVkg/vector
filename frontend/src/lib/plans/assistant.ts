// LLMPlanner views (pure, TASK-011): job progress lines, the block view, the compare view and
// the "Assistant report" of a week. Message keys are returned with their params; the
// components translate them.

import type { BlockRead, JobRead, PlanRead, PlannerMeta, PlanSessionRead } from '../api/types.js';
import { modifierMessage, type ModifierMessage } from './modifier.js';
import { doseText } from './view.js';

// --- job progress -------------------------------------------------------------------------------

export type LineState = 'running' | 'done' | 'failed';

export interface JobLine {
	key: string; // message key, e.g. job_step_week
	params: Record<string, string>;
	state: LineState;
}

function issues(detail: string | null): string {
	const m = detail?.match(/(\d+)\s+issue/);
	return m ? m[1] : '0';
}

function weekOf(job: JobRead): string {
	const n = job.result?.week_index ?? job.request?.week_index;
	return typeof n === 'number' ? String(n) : '';
}

/** One line per step, in order: "Writing the block outline", "Planning week 1", … */
export function jobLines(job: JobRead): JobLine[] {
	const week = job.kind === 'block_start' ? '1' : job.kind === 'block_next_week' ? weekOf(job) : '';
	const lines: JobLine[] = [];
	for (const s of job.steps) {
		const state: LineState = s.status;
		if (s.key === 'strategy') lines.push({ key: 'job_step_strategy', params: {}, state });
		else if (s.key === 'outline') lines.push({ key: 'job_step_outline', params: {}, state });
		else if (s.key === 'rules') lines.push({ key: 'job_step_rules', params: {}, state });
		else if (s.key === 'week') {
			lines.push(
				week
					? { key: 'job_step_week', params: { n: week }, state }
					: { key: 'job_step_week_compare', params: {}, state }
			);
		} else if (s.key === 'check') {
			lines.push({ key: 'job_step_check', params: { n: issues(s.detail) }, state });
		} else if (s.key.startsWith('repair_')) {
			lines.push({ key: 'job_step_repair', params: { round: s.key.slice(7) }, state });
		} else if (s.key === 'fix') lines.push({ key: 'job_step_fix', params: {}, state });
		else if (s.key === 'save') lines.push({ key: 'job_step_save', params: {}, state });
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

/** Where a finished job's result lives. */
export function jobTarget(
	job: JobRead
):
	| { kind: 'block'; id: number }
	| { kind: 'compare'; id: number }
	| { kind: 'plan'; id: number }
	| null {
	if (job.status !== 'done' || !job.result) return null;
	if (job.kind === 'compare') return { kind: 'compare', id: job.id };
	if (job.kind === 'strategy') return null; // the review card takes over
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
	// TASK-012: rule and strategist weeks have no assistant report
	if (!meta || meta.planner === 'rule' || meta.planner === 'strategist') return null;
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
	intent: string;
	volume: 'low' | 'normal' | 'high';
	deload: boolean;
	planId: number | null;
	planStatus: string | null;
	report: Report | null;
	modifier: ModifierMessage | null; // §9 break / deload notice of the planned week
	state: 'planned' | 'next' | 'later';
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
			focus: w?.focus ?? `Week ${index}`,
			intent: w?.intent ?? '',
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

// --- compare view -------------------------------------------------------------------------------

export interface CompareSession {
	day: string;
	title: string | null;
	minutes: number;
	items: { name: string; dose: string; role: string }[];
}

export interface CompareSide {
	planId: number;
	sessions: CompareSession[];
	totalSets: number;
	avgMinutes: number;
	exercises: number; // distinct exercises in the week
	report: Report | null;
}

function sessionView(s: PlanSessionRead): CompareSession {
	return {
		day: s.weekday,
		title: s.title ?? null,
		minutes: Math.round(s.estimated_min),
		items: s.items.map((it) => ({ name: it.name, dose: doseText(it).main, role: it.role }))
	};
}

export function compareSide(plan: PlanRead): CompareSide {
	const items = plan.sessions.flatMap((s) => s.items.filter((it) => it.role !== 'finisher'));
	const minutes = plan.sessions.map((s) => s.estimated_min);
	return {
		planId: plan.id,
		sessions: plan.sessions.map(sessionView),
		totalSets: items.reduce((n, it) => n + it.sets, 0),
		avgMinutes: minutes.length
			? Math.round(minutes.reduce((a, b) => a + b, 0) / minutes.length)
			: 0,
		exercises: new Set(items.map((it) => it.exercise_id)).size,
		report: report(plan.planner_meta)
	};
}
