// Strategist mode views (pure, TASK-012): the review card rows, switching a conflict between
// the text and the form, the block page's strategy line, test plans and compare columns.
// Message keys are returned with their params; the components translate them.

import type {
	CompareColumn,
	JobRead,
	PlanRead,
	PlanStrategy,
	StrategySource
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
	conflict: { text: unknown; form: unknown; use: 'text' | 'form' } | null;
	empty: boolean; // nothing to show ("none")
}

function isEmpty(value: unknown): boolean {
	if (value === null || value === undefined || value === '') return true;
	if (Array.isArray(value)) return value.length === 0;
	if (typeof value === 'object' && 'type' in value) {
		return (value as { type: string }).type === 'none';
	}
	return false;
}

/** One row per field, marked "from your text" / "from your options", conflicts flagged. */
export function reviewRows(s: PlanStrategy): ReviewRow[] {
	return REVIEW_FIELDS.map((field) => {
		const c = s.conflicts.find((x) => x.field === field) ?? null;
		const value = s[field];
		return {
			field,
			value,
			source: s.sources[field] ?? 'default',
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
	return {
		...s,
		[field]: value,
		sources: { ...s.sources, [field]: use === 'form' ? 'form' : 'text' },
		conflicts: s.conflicts.map((x) => (x.field === field ? { ...x, use } : x))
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

export const COMPARE_COLUMNS: CompareColumn[] = ['rules', 'strategist', 'llm'];

/** The columns of a finished compare job with their plan ids (missing plans are left out). */
export function compareColumns(job: JobRead): { column: CompareColumn; planId: number }[] {
	const r = job.result;
	if (!r) return [];
	const ids: Record<CompareColumn, number | undefined> = {
		rules: r.rule_plan_id,
		strategist: r.strategist_plan_id,
		llm: r.llm_plan_id
	};
	return COMPARE_COLUMNS.filter((c) => ids[c] !== undefined).map((c) => ({
		column: c,
		planId: ids[c] as number
	}));
}

/** Rating keys per column (the API names the rules column `rule`). */
export const RATING_NAME: Record<CompareColumn, 'rule' | 'strategist' | 'llm'> = {
	rules: 'rule',
	strategist: 'strategist',
	llm: 'llm'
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

/** Toggle a focus preset (at most two); an edited field counts as "from your options". */
export function togglePreset(s: PlanStrategy, preset: string): PlanStrategy {
	const on = s.emphasis.includes(preset);
	if (!on && s.emphasis.length >= MAX_PRESETS) return s;
	return {
		...s,
		emphasis: on ? s.emphasis.filter((p) => p !== preset) : [...s.emphasis, preset],
		sources: { ...s.sources, emphasis: 'form' },
		conflicts: s.conflicts.filter((c) => c.field !== 'emphasis')
	};
}

/** Remove one entry of a list field (required patterns, preferred or avoided exercises). */
export function removeFrom(
	s: PlanStrategy,
	field: 'required_patterns' | 'prefer_exercises' | 'avoid_exercises',
	value: string
): PlanStrategy {
	return {
		...s,
		[field]: s[field].filter((v) => v !== value),
		sources: { ...s.sources, [field]: 'form' },
		conflicts: s.conflicts.filter((c) => c.field !== field)
	};
}

export function setFinisher(s: PlanStrategy, finisher: PlanStrategy['finisher']): PlanStrategy {
	return {
		...s,
		finisher,
		sources: { ...s.sources, finisher: 'form' },
		conflicts: s.conflicts.filter((c) => c.field !== 'finisher')
	};
}

/** "single_leg_calf_raise" → "Single leg calf raise" (exercise ids have no message keys). */
export function idText(id: string): string {
	const t = id.replace(/_/g, ' ');
	return t.charAt(0).toUpperCase() + t.slice(1);
}
