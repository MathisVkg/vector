// Strategist views (pure, TASK-012 / 013 / 014): the strategy line, the strategy notes of a
// plan (message keys with params), test plans and the week focus line.
// Message keys are returned with their params; the components translate them.

import type { PlanRead, PlannerMeta, PlanStrategy, StrategyNote } from '../api/types.js';
import { message, muscleLabel } from '../i18n.js';

export interface StrategyLine {
	emphasis: string[];
	required: string[];
}

/** "Focus: pull priority, shoulder health · required: vertical pull" (null = nothing to say). */
export function strategyLine(s: PlanStrategy | null | undefined): StrategyLine | null {
	if (!s) return null;
	const line = { emphasis: [...s.emphasis], required: [...s.required_patterns] };
	return line.emphasis.length || line.required.length ? line : null;
}

/** Plans made with the admin test toggle (§9 break rule skipped) are never activated. */
export function isTestPlan(plan: Pick<PlanRead, 'inputs'>): boolean {
	return Boolean((plan.inputs as Record<string, unknown>)?.test_skip_break);
}

export type Line = { key: string; params: Record<string, string> };

/**
 * The strategy's notes as message keys (`strategy_note_<key>`), TASK-014 G. Old strategies
 * (TASK-012 / 013) kept plain strings: they show as they are (`strategy_note_text`).
 */
export function strategyNotes(s: PlanStrategy | null | undefined): Line[] {
	const out: Line[] = [];
	for (const n of s?.notes ?? []) {
		const note: StrategyNote = typeof n === 'string' ? { key: 'text', params: { text: n } } : n;
		out.push({ key: `strategy_note_${note.key}`, params: { ...note.params } });
	}
	return out;
}

/** "Week 2 focus: Strengthen pulling (+1 set on 4 exercises)", or "noted; no change possible". */
export function weekFocusLine(
	meta: PlannerMeta | null | undefined,
	presetName: string
): Line | null {
	const v = meta?.week_focus_view;
	if (!v) return null;
	if (v.sets_added <= 0) {
		// TASK-020: say why (weekly maximum, no time, set ranges, a lighter week)
		const why = v.none_reason;
		if (why?.key === 'weekly_max' && why.muscle)
			return {
				key: 'plan_week_focus_none_weekly_max',
				params: { muscle: muscleLabel(why.muscle) }
			};
		if (why && why.key !== 'weekly_max')
			return { key: `plan_week_focus_none_${why.key}`, params: {} };
		return { key: 'plan_week_focus_none', params: {} };
	}
	return {
		key: 'plan_week_focus',
		params: {
			n: String(v.week),
			focus: v.title_keys?.length
				? v.title_keys.map((k) => message(k, { n: String(v.week) })).join(' · ')
				: v.focus || presetName,
			count: String(v.sets_added)
		}
	};
}

/** The block link of a plan page: strategist weeks say "Strategist block", old ones "Assistant". */
export function blockWeekKey(meta: PlannerMeta | null | undefined): string {
	return meta?.planner === 'strategist' ? 'plan_block_week_strategist' : 'plan_block_week';
}
