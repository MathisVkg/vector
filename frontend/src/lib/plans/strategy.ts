// Strategist mode views (pure, TASK-012 / 013): the review card rows (source, adjustment,
// conflict), switching a conflict between the text and the form, editing a field (marked
// "edited"), the block page's strategy line, test plans and compare columns.
// Message keys are returned with their params; the components translate them.

import type {
	CompareColumn,
	JobRead,
	PlanRead,
	PlannerMeta,
	PlanStrategy,
	StrategyAdjustment,
	StrategySource,
	Weekday
} from '../api/types.js';

export const REVIEW_FIELDS = [
	'mode',
	'sessions_per_week',
	'max_session_min',
	'days',
	'external_activity',
	'emphasis',
	'required_patterns',
	'prefer_exercises',
	'avoid_exercises',
	'finisher'
] as const;
export type ReviewField = (typeof REVIEW_FIELDS)[number];

export interface ReviewRow {
	field: ReviewField;
	value: unknown; // the value planned with
	source: StrategySource;
	adjustment: StrategyAdjustment | null; // source `adjusted`: the original and why
	evidence: string | null; // the quote from the goal (source `text`)
	conflict: { text: unknown; form: unknown; use: 'text' | 'form' } | null;
	empty: boolean; // nothing to show ("none")
}

/** Old strategies (TASK-012) said `form` for what is now `options`. */
function sourceOf(s: PlanStrategy, field: string): StrategySource {
	const v = (s.sources[field] ?? 'default') as string;
	return (v === 'form' ? 'options' : v) as StrategySource;
}

function isEmpty(value: unknown): boolean {
	if (value === null || value === undefined || value === '') return true;
	if (Array.isArray(value)) return value.length === 0;
	if (typeof value === 'object' && 'type' in value) {
		return (value as { type: string }).type === 'none';
	}
	return false;
}

/** One row per field with its source (text / options / adjusted / edited), conflicts flagged. */
export function reviewRows(s: PlanStrategy): ReviewRow[] {
	return REVIEW_FIELDS.map((field) => {
		const c = s.conflicts.find((x) => x.field === field) ?? null;
		const value = s[field];
		const source = sourceOf(s, field);
		return {
			field,
			value,
			source,
			adjustment:
				source === 'adjusted'
					? ((s.adjustments ?? []).find((a) => a.field === field) ?? null)
					: null,
			evidence: source === 'text' ? (s.evidence?.[field] ?? null) : null,
			conflict: c ? { text: c.text, form: c.form, use: c.use } : null,
			empty: isEmpty(value)
		};
	});
}

/** The review card's switch: plan this field with the text's or the form's value. */
export function switchConflict(s: PlanStrategy, field: string, use: 'text' | 'form'): PlanStrategy {
	const c = s.conflicts.find((x) => x.field === field);
	if (!c) return s;
	const value = use === 'form' ? c.form : c.text;
	const adjusted = (s.adjustments ?? []).some((a) => a.field === field);
	return {
		...s,
		[field]: value,
		sources: {
			...s.sources,
			[field]: use === 'form' ? 'options' : adjusted ? 'adjusted' : 'text'
		},
		conflicts: s.conflicts.map((x) => (x.field === field ? { ...x, use } : x))
	};
}

/** A field the user changed on the card: marked `edited`, its conflict and adjustment gone. */
export function edited<K extends keyof PlanStrategy>(
	s: PlanStrategy,
	field: K,
	value: PlanStrategy[K]
): PlanStrategy {
	return {
		...s,
		[field]: value,
		sources: { ...s.sources, [field]: 'edited' },
		conflicts: s.conflicts.filter((c) => c.field !== field),
		adjustments: (s.adjustments ?? []).filter((a) => a.field !== field)
	};
}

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

export const COMPARE_COLUMNS: CompareColumn[] = ['rules', 'strategist'];

/** The columns of a finished compare job with their plan ids (missing plans are left out). */
export function compareColumns(job: JobRead): { column: CompareColumn; planId: number }[] {
	const r = job.result;
	if (!r) return [];
	const ids: Record<CompareColumn, number | undefined> = {
		rules: r.rule_plan_id,
		strategist: r.strategist_plan_id
	};
	return COMPARE_COLUMNS.filter((c) => ids[c] !== undefined).map((c) => ({
		column: c,
		planId: ids[c] as number
	}));
}

/** Rating keys per column (the API names the rules column `rule`). */
export const RATING_NAME: Record<CompareColumn, 'rule' | 'strategist'> = {
	rules: 'rule',
	strategist: 'strategist'
};

/** Toggle a compare column, keeping at least one and the fixed order. */
export function toggleColumn(cols: CompareColumn[], c: CompareColumn): CompareColumn[] {
	const next = cols.includes(c) ? cols.filter((x) => x !== c) : [...cols, c];
	return next.length ? COMPARE_COLUMNS.filter((x) => next.includes(x)) : cols;
}

// --- editing (review card "Edit", block page "Edit strategy") --------------------------------

/** The rules 0.3.0 emphasis presets (emphasis.yaml), in display order. */
export const PRESETS = [
	'pull_priority',
	'push_priority',
	'single_leg_priority',
	'posterior_chain',
	'running_support',
	'shoulder_health',
	'core_priority',
	'conditioning'
] as const;
export const MAX_PRESETS = 2;

/** Toggle a focus preset (at most two). */
export function togglePreset(s: PlanStrategy, preset: string): PlanStrategy {
	const on = s.emphasis.includes(preset);
	if (!on && s.emphasis.length >= MAX_PRESETS) return s;
	return edited(
		s,
		'emphasis',
		on ? s.emphasis.filter((p) => p !== preset) : [...s.emphasis, preset]
	);
}

export type ListField = 'required_patterns' | 'prefer_exercises' | 'avoid_exercises';
export const MAX_LIST = { required_patterns: 3, prefer_exercises: 3, avoid_exercises: 3 };

/** Remove one entry of a list field (required patterns, preferred or avoided exercises). */
export function removeFrom(s: PlanStrategy, field: ListField, value: string): PlanStrategy {
	return edited(
		s,
		field,
		s[field].filter((v) => v !== value)
	);
}

/** Add an entry (at most three; preferring an avoided exercise un-avoids it and vice versa). */
export function addTo(s: PlanStrategy, field: ListField, value: string): PlanStrategy {
	if (!value || s[field].includes(value) || s[field].length >= MAX_LIST[field]) return s;
	let out = edited(s, field, [...s[field], value]);
	const other =
		field === 'prefer_exercises'
			? 'avoid_exercises'
			: field === 'avoid_exercises'
				? 'prefer_exercises'
				: null;
	if (other && out[other].includes(value)) out = removeFrom(out, other, value);
	return out;
}

export function setFinisher(s: PlanStrategy, finisher: PlanStrategy['finisher']): PlanStrategy {
	return edited(s, 'finisher', finisher);
}

export function setSessions(s: PlanStrategy, n: number): PlanStrategy {
	return edited(s, 'sessions_per_week', n);
}

export function setMinutes(s: PlanStrategy, n: number): PlanStrategy {
	return edited(s, 'max_session_min', n);
}

const DAY_ORDER: Weekday[] = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
const byDay = (a: Weekday, b: Weekday) => DAY_ORDER.indexOf(a) - DAY_ORDER.indexOf(b);

/** Training days; a day of the other sport can't be a training day. */
export function toggleDay(s: PlanStrategy, day: Weekday): PlanStrategy {
	if (s.external_activity.days.includes(day)) return s;
	const days = s.days.includes(day) ? s.days.filter((d) => d !== day) : [...s.days, day];
	return edited(s, 'days', days.sort(byDay));
}

/** The other sport (none / climbing / running / …); `none` clears its days. */
export function setActivity(s: PlanStrategy, type: string): PlanStrategy {
	const days = type === 'none' ? [] : s.external_activity.days;
	return edited(s, 'external_activity', { type, days });
}

/** An other-sport day: it is taken off the training days. */
export function toggleActivityDay(s: PlanStrategy, day: Weekday): PlanStrategy {
	const a = s.external_activity;
	if (a.type === 'none') return s;
	const days = a.days.includes(day) ? a.days.filter((d) => d !== day) : [...a.days, day];
	let out = edited(s, 'external_activity', { type: a.type, days: days.sort(byDay) });
	if (out.days.includes(day))
		out = edited(
			out,
			'days',
			out.days.filter((d) => d !== day)
		);
	return out;
}

/** The text an adjusted row shows: a message key and its params ("4 → 3 (the rules allow 2–3)"). */
export function adjustmentKey(a: StrategyAdjustment): {
	key: string;
	params: Record<string, string>;
} {
	return { key: `strategy_adjusted_${a.reason}`, params: { ...a.params } };
}

// --- plan page (TASK-013, F) -----------------------------------------------------------------

export type Line = { key: string; params: Record<string, string> };

/** "Week 2 focus: Strengthen pulling (+1 set on 4 exercises)", or "noted; no change possible". */
export function weekFocusLine(
	meta: PlannerMeta | null | undefined,
	presetName: string
): Line | null {
	const v = meta?.week_focus_view;
	if (!v) return null;
	if (v.sets_added <= 0) return { key: 'plan_week_focus_none', params: {} };
	return {
		key: 'plan_week_focus',
		params: { n: String(v.week), focus: v.focus || presetName, count: String(v.sets_added) }
	};
}

/** The block link of a plan page: strategist weeks say "Strategist block", old ones "Assistant". */
export function blockWeekKey(meta: PlannerMeta | null | undefined): string {
	return meta?.planner === 'strategist' ? 'plan_block_week_strategist' : 'plan_block_week';
}

/** "single_leg_calf_raise" → "Single leg calf raise" (exercise ids have no message keys). */
export function idText(id: string): string {
	const t = id.replace(/_/g, ' ');
	return t.charAt(0).toUpperCase() + t.slice(1);
}
