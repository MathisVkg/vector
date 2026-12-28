// The Plan sheet (pure, TASK-014): one form for a week or a 4-week block. The goal + the form
// is what gets planned (no review card). "Suggest" fills fields from the goal text: each field
// it changed carries a "suggested" chip with its quote; a field the user edited is never
// overwritten by a later Suggest; a field suggested before but not this time goes back to its
// value from before the suggestion.

import type {
	BlockRequest,
	GenerateRequest,
	GoalChange,
	GoalGroup,
	GoalRead,
	MobilityArea,
	MobilityOnlyRequest,
	MobilitySettings,
	Setup,
	SuggestResult,
	Weekday
} from '../api/types.js';
import { isMonday, layoutDays, sortDays } from './form.js';

/** TASK-022: "Mobility only" plans one week of mobility sessions (strength unchanged). */
export type Length = 'week' | 'block' | 'mobility';

/** TASK-022: the session lengths the sheet offers (a segmented control). */
export const MINUTE_OPTIONS = [30, 45, 60, 75] as const;

/** The offered length closest to a stored one (50 → 45, 55 → 60, 40 → 45). */
export function nearestMinutes(n: number): number {
	let best: number = MINUTE_OPTIONS[0];
	for (const o of MINUTE_OPTIONS) if (Math.abs(o - n) < Math.abs(best - n)) best = o;
	return best;
}

/** TASK-022: the sheet's tabs (Goal only on the phone, and not for "Mobility only"). */
export type SheetTab = 'goal' | 'week' | 'mobility' | 'advanced';

export function tabsFor(length: Length, phone: boolean): SheetTab[] {
	if (length === 'mobility') return ['week', 'mobility'];
	return phone ? ['goal', 'week', 'mobility', 'advanced'] : ['week', 'mobility', 'advanced'];
}

export interface SheetForm {
	goalId: string;
	goalText: string;
	length: Length;
	weekStart: string;
	sessions: number;
	minutes: number;
	days: Weekday[];
	otherSportDays: Weekday[];
	daysSince: string; // typed number
	unknownBreak: boolean;
	extraFocus: string | null;
	prefer: string[];
	avoid: string[];
	/** TASK-022: "Mobility only" days (default: 3 days without training) */
	mobilityDays: Weekday[];
	// TASK-021: the mobility settings (Advanced); the profile's are the default
	mobilityOn: boolean;
	mobilityAreas: MobilityArea[];
	mobilityInSessions: boolean;
	/** null = automatic rest days */
	mobilityRestDays: Weekday[] | null;
	mobilityRestMin: 10 | 15;
	/** TASK-026: the setup to plan for (null: the user has none; absent: the default) */
	setupId?: number | null;
}

/** TASK-026: the setups to choose from (archived ones are hidden). */
export function pickableSetups(setups: Setup[]): Setup[] {
	return setups.filter((s) => !s.archived);
}

/** The preselected setup: `wanted` (a block's) while it can still be picked, else the default. */
export function startSetup(setups: Setup[], wanted?: number | null): number | null {
	const list = pickableSetups(setups);
	const pick = list.find((s) => s.id === wanted) ?? list.find((s) => s.is_active) ?? list[0];
	return pick?.id ?? null;
}

/** TASK-027: the selector's options, the default setup first. */
export function setupOptions(setups: Setup[]): Setup[] {
	const list = pickableSetups(setups);
	return [...list.filter((s) => s.is_active), ...list.filter((s) => !s.is_active)];
}

export const ALWAYS_AREAS: MobilityArea[] = ['hamstrings', 'lower_back'];
export const OPTIONAL_AREAS: MobilityArea[] = ['hips', 'thoracic_shoulders'];

/** The form's mobility fields from saved settings (or the defaults: off). */
export function mobilityFields(
	m: MobilitySettings | null | undefined
): Pick<
	SheetForm,
	'mobilityOn' | 'mobilityAreas' | 'mobilityInSessions' | 'mobilityRestDays' | 'mobilityRestMin'
> {
	return {
		mobilityOn: Boolean(m?.enabled),
		mobilityAreas: withAlways(m?.areas ?? []),
		mobilityInSessions: m?.in_sessions ?? true,
		mobilityRestDays: m?.rest_days ?? null,
		mobilityRestMin: m?.rest_min ?? 15
	};
}

/** The settings the API takes, from the form. */
export function mobilityOf(form: SheetForm): MobilitySettings {
	return {
		enabled: form.mobilityOn,
		areas: withAlways(form.mobilityAreas),
		in_sessions: form.mobilityInSessions,
		rest_days: form.mobilityRestDays ? sortDays(form.mobilityRestDays) : null,
		rest_min: form.mobilityRestMin
	};
}

/** Hamstrings and lower back always, then the optional areas in their fixed order. */
export function withAlways(areas: MobilityArea[]): MobilityArea[] {
	return [...ALWAYS_AREAS, ...OPTIONAL_AREAS.filter((a) => areas.includes(a))];
}

/** The fields Suggest may fill. */
export type SheetField =
	| 'goalId'
	| 'sessions'
	| 'minutes'
	| 'days'
	| 'otherSportDays'
	| 'extraFocus'
	| 'mobilityOn'
	| 'mobilityAreas';

export interface SuggestState {
	/** suggested fields and their quotes (the chip) */
	quotes: Partial<Record<SheetField, string>>;
	/** fields the user changed: Suggest never touches them again */
	edited: SheetField[];
	/** each suggested field's value from before the first suggestion */
	base: Partial<Record<SheetField, unknown>>;
}

export const emptySuggest = (): SuggestState => ({ quotes: {}, edited: [], base: {} });

export const GROUPS: GoalGroup[] = ['general', 'sport', 'skill'];

/** The goal list grouped General / Sport / Skill (empty groups left out). */
export function groupedGoals(goals: GoalRead[]): { group: GoalGroup; goals: GoalRead[] }[] {
	return GROUPS.map((group) => ({ group, goals: goals.filter((g) => g.group === group) })).filter(
		(g) => g.goals.length
	);
}

export function goalById(goals: GoalRead[], id: string): GoalRead | undefined {
	return goals.find((g) => g.id === id);
}

/** 0.5.0: the shortest session a goal can plan (0: any the rules allow); 0.7.1: at this
 * many sessions (get_stronger / build_muscle at 4: 45). */
export function minMinutes(goal: GoalRead | undefined, sessions?: number): number {
	const bySessions =
		sessions === undefined ? 0 : (goal?.min_session_min_by_sessions?.[sessions] ?? 0);
	return Math.max(goal?.min_session_min ?? 0, bySessions);
}

type LengthInputs = {
	max_session_min: { min: number; max: number };
	max_session_min_by_sessions?: Record<string, number>;
};

/** 0.7.1: the longest session the rules allow at this many sessions (4 → 60). */
export function maxMinutes(inputs: LengthInputs, sessions: number): number {
	return Math.min(
		inputs.max_session_min.max,
		inputs.max_session_min_by_sessions?.[sessions] ?? inputs.max_session_min.max
	);
}

export interface LengthNote {
	key: 'sheet_length_max_sessions' | 'sheet_length_goal_min' | 'sheet_min_minutes';
	params: Record<string, string>;
}

/** 0.7.1: why a length option is dimmed at this session count and goal (null: it isn't). */
export function lengthReason(
	n: number,
	goal: GoalRead | undefined,
	inputs: LengthInputs,
	sessions: number
): LengthNote | null {
	if (n > maxMinutes(inputs, sessions)) {
		const max = String(maxMinutes(inputs, sessions));
		return { key: 'sheet_length_max_sessions', params: { sessions: String(sessions), max } };
	}
	const bySessions = goal?.min_session_min_by_sessions?.[sessions];
	if (bySessions && n < bySessions) {
		return {
			key: 'sheet_length_goal_min',
			params: { sessions: String(sessions), min: String(bySessions) }
		};
	}
	if (n < (goal?.min_session_min ?? 0)) {
		return { key: 'sheet_min_minutes', params: { n: String(goal?.min_session_min) } };
	}
	return null;
}

/**
 * 0.7.1: the length clamped to what the goal and session count allow (4 × 75 → 60,
 * get_stronger 4 × 30 → 45), with the reason when it changed (the sheet's one-line note).
 */
export function fitLength(
	minutes: number,
	goal: GoalRead | undefined,
	inputs: LengthInputs,
	sessions: number
): { minutes: number; note: LengthNote | null } {
	const reason = lengthReason(minutes, goal, inputs, sessions);
	if (!reason) return { minutes, note: null };
	const allowed = MINUTE_OPTIONS.filter((n) => !lengthReason(n, goal, inputs, sessions));
	if (!allowed.length) return { minutes, note: null };
	const best = allowed.reduce((a, b) => (Math.abs(b - minutes) < Math.abs(a - minutes) ? b : a));
	return { minutes: best, note: reason };
}

/** 0.7.0: the most sessions a week the goal plans (null: the rules' maximum). */
export function maxSessions(goal: GoalRead | undefined): number | null {
	return goal?.max_sessions ?? null;
}

/** 0.7.0: "4 strength sessions plus your sport": a goal with another sport and 4 sessions. */
export function needsRestDayNote(goal: GoalRead | undefined, sessions: number): boolean {
	return sessions >= 4 && Boolean(goal && goal.other_sport.type !== 'none');
}

type SplitLayout = {
	weeks: string[][];
	min_rest_days_between: number;
	split_rest_days_between?: number | null;
};
type SplitTemplates = {
	sessions: Record<string, { region?: string | null }>;
	weekly_layouts: Record<string, SplitLayout>;
};

/**
 * 0.7.0 (§3.5): the region of each picked day, in week order ("upper" / "lower"), when the
 * layout is a split (4 sessions: Upper 1 / Lower 1 / Upper 2 / Lower 2); null otherwise.
 */
export function splitRegions(
	t: SplitTemplates,
	sessions: number,
	days: Weekday[]
): { day: Weekday; region: string }[] | null {
	const layout = t.weekly_layouts[String(sessions)];
	if (!layout || layout.split_rest_days_between == null || days.length !== sessions) return null;
	const order = layout.weeks[0];
	return sortDays(days).map((day, i) => ({
		day,
		region: t.sessions[order[i % order.length]]?.region ?? ''
	}));
}

/** The pairs of picked days (week order) closer than the layout's rest days (backend check_days). */
export function tooClose(
	t: SplitTemplates,
	sessions: number,
	days: Weekday[]
): [Weekday, Weekday][] {
	const layout = t.weekly_layouts[String(sessions)];
	if (!layout || days.length !== sessions) return [];
	const sorted = sortDays(days);
	const regions = splitRegions(t, sessions, sorted)?.map((r) => r.region);
	const out: [Weekday, Weekday][] = [];
	for (let i = 0; i + 1 < sorted.length; i++) {
		const split =
			layout.split_rest_days_between != null &&
			regions &&
			regions[i] &&
			regions[i + 1] &&
			regions[i] !== regions[i + 1];
		const rest = split ? (layout.split_rest_days_between as number) : layout.min_rest_days_between;
		if (WEEK.indexOf(sorted[i + 1]) - WEEK.indexOf(sorted[i]) < rest + 1) {
			out.push([sorted[i], sorted[i + 1]]);
		}
	}
	return out;
}

/** The valid days nearest the picked ones (most kept, then closest), for "Use these days". */
export function nearestValidDays(
	t: SplitTemplates,
	sessions: number,
	days: Weekday[]
): Weekday[] | null {
	let best: { key: [number, number, number]; days: Weekday[] } | null = null;
	const picked = new Set(days);
	const dist = (d: Weekday) =>
		Math.min(...days.map((p) => Math.abs(WEEK.indexOf(p) - WEEK.indexOf(d))));
	for (let mask = 0; mask < 128; mask++) {
		const combo = WEEK.filter((_, i) => mask & (1 << i));
		if (combo.length !== sessions || tooClose(t, sessions, combo).length) continue;
		const kept = combo.filter((d) => picked.has(d)).length;
		const moved = combo.reduce((n, d) => n + (picked.has(d) ? 0 : dist(d)), 0);
		const key: [number, number, number] = [-kept, moved, mask];
		if (!best || before(key, best.key)) best = { key, days: combo };
	}
	return best?.days ?? null;
}

function before(a: number[], b: number[]): boolean {
	for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] < b[i];
	return false;
}

/** The goal asks for the other sport's days (climbing, running, team and racket sports). */
export function asksSportDays(goal: GoalRead | undefined): boolean {
	return Boolean(goal && goal.other_sport.type !== 'none' && goal.other_sport.ask_days);
}

/** The user changed a field: its chip goes, and Suggest leaves it alone from now on. */
export function markEdited(s: SuggestState, field: SheetField): SuggestState {
	const quotes = { ...s.quotes };
	delete quotes[field];
	return {
		quotes,
		edited: s.edited.includes(field) ? s.edited : [...s.edited, field],
		base: s.base
	};
}

type Layouts = Record<string, { example_days: string[] }>;

const FIELD_OF: Record<string, SheetField> = {
	sessions_per_week: 'sessions',
	max_session_min: 'minutes',
	training_days: 'days',
	other_sport_days: 'otherSportDays',
	extra_focus: 'extraFocus',
	mobility: 'mobilityOn', // TASK-021
	mobility_areas: 'mobilityAreas'
};

function read(form: SheetForm, field: SheetField): unknown {
	return structuredClone(form[field]);
}

/**
 * Apply a suggestion: suggested fields the user did not edit take the new values (with their
 * quotes); fields suggested before but not now return to their earlier value. Changing the
 * sessions without suggested days resets the days to the layout's.
 */
export function applySuggestion(
	form: SheetForm,
	state: SuggestState,
	res: SuggestResult,
	goals: GoalRead[],
	layouts: Layouts
): { form: SheetForm; state: SuggestState } {
	const next: SheetForm = structuredClone(form);
	const quotes: Partial<Record<SheetField, string>> = {};
	const base = { ...state.base };
	const free = (f: SheetField) => !state.edited.includes(f);

	const values: Partial<Record<SheetField, { value: unknown; quote: string }>> = {};
	if (res.goal_id && goalById(goals, String(res.goal_id.value))) {
		values.goalId = { value: res.goal_id.value, quote: res.goal_id.quote };
	}
	for (const [key, field] of Object.entries(FIELD_OF)) {
		const v = res.fields[key as keyof SuggestResult['fields']];
		if (v) values[field] = { value: v.value, quote: v.quote };
	}
	const v = values.goalId?.value;
	const goalId = typeof v === 'string' ? v : next.goalId;
	const goal = goalById(goals, goalId);
	if (values.extraFocus && !goal?.extra_focus_allowed) delete values.extraFocus;
	if (values.otherSportDays && !asksSportDays(goal)) delete values.otherSportDays;
	if (values.mobilityAreas) {
		// TASK-021: the suggested areas join the ones already chosen
		const now: MobilityArea[] = free('mobilityAreas') ? next.mobilityAreas : [];
		values.mobilityAreas = {
			...values.mobilityAreas,
			value: withAlways([...now, ...(values.mobilityAreas.value as MobilityArea[])])
		};
	}

	// fields suggested before but not this time: back to their value from before
	for (const f of Object.keys(state.quotes) as SheetField[]) {
		if (!values[f] && free(f) && f in base) {
			(next as unknown as Record<string, unknown>)[f] = structuredClone(base[f]);
			delete base[f];
		}
	}
	for (const [f, v] of Object.entries(values) as [
		SheetField,
		{ value: unknown; quote: string }
	][]) {
		if (!free(f)) continue;
		if (!(f in base)) base[f] = read(form, f);
		(next as unknown as Record<string, unknown>)[f] =
			f === 'days' || f === 'otherSportDays' ? sortDays(v.value as Weekday[]) : v.value;
		quotes[f] = v.quote;
	}
	if (quotes.sessions !== undefined && !quotes.days && free('days')) {
		if (!('days' in base)) base.days = read(form, 'days');
		next.days = layoutDays(layouts, next.sessions);
	}
	return { form: next, state: { quotes, edited: state.edited, base } };
}

/** TASK-022: the field a problem is about (orange border) and the tab that holds it. */
export type ProblemField =
	'sessions' | 'minutes' | 'weekStart' | 'days' | 'mobilityDays' | 'daysSince';

export interface Problem {
	key: string;
	params: Record<string, string>;
	field: ProblemField;
}

export const TAB_OF: Record<ProblemField, SheetTab> = {
	sessions: 'week',
	minutes: 'week',
	weekStart: 'week',
	days: 'week',
	mobilityDays: 'week',
	daysSince: 'advanced'
};

/** Problems that stop planning (message keys with params), or [] when the form can plan. */
export function formProblems(form: SheetForm, goal?: GoalRead, inputs?: LengthInputs): Problem[] {
	const out: Problem[] = [];
	const only = form.length === 'mobility';
	if (!only && form.minutes < minMinutes(goal)) {
		const n = String(minMinutes(goal));
		out.push({ key: 'sheet_min_minutes', params: { n }, field: 'minutes' });
	} else if (!only && inputs) {
		// 0.7.1: 4 × 75, get_stronger / build_muscle 4 × 30
		const why = lengthReason(form.minutes, goal, inputs, form.sessions);
		// TASK-024: the error line gives the cap (the estimate is only for the note)
		const key =
			why?.key === 'sheet_length_max_sessions' ? 'sheet_length_max_sessions_cap' : why?.key;
		if (why && key) out.push({ key, params: why.params, field: 'minutes' });
	}
	if (!/^\d{4}-\d{2}-\d{2}$/.test(form.weekStart) || !isMonday(form.weekStart)) {
		out.push({ key: 'plan_week_not_monday', params: {}, field: 'weekStart' });
	}
	if (only) {
		if (!form.mobilityDays.length) {
			out.push({ key: 'sheet_pick_mobility_days', params: {}, field: 'mobilityDays' });
		}
		return out;
	}
	const most = maxSessions(goal);
	if (most !== null && form.sessions > most) {
		out.push({ key: 'sheet_goal_max_sessions', params: { max: String(most) }, field: 'sessions' });
	}
	if (form.days.length !== form.sessions) {
		out.push({ key: 'plan_pick_days', params: { n: String(form.sessions) }, field: 'days' });
	}
	// TASK-016: "I don't know" unticked but no number: say so instead of planning as unknown
	if (!form.unknownBreak && daysSinceValue(form) === 'unknown') {
		out.push({ key: 'plan_days_since_missing', params: {}, field: 'daysSince' });
	}
	return out;
}

/** TASK-022: "Mobility only" days by default: the first 3 days without training. */
export function defaultMobilityDays(training: Weekday[]): Weekday[] {
	return WEEK.filter((d) => !training.includes(d)).slice(0, 3);
}

const WEEK: Weekday[] = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];

/** TASK-022: the "Mobility only" request (one week; the strength plan isn't changed). */
export function mobilityOnlyOf(form: SheetForm): MobilityOnlyRequest {
	return {
		week_start: form.weekStart,
		days: sortDays(form.mobilityDays),
		settings: { ...mobilityOf(form), enabled: true, rest_days: sortDays(form.mobilityDays) }
	};
}

function daysSinceValue(form: SheetForm): number | 'unknown' {
	const since = Number(form.daysSince);
	return form.unknownBreak || form.daysSince.trim() === '' || !Number.isInteger(since) || since < 0
		? 'unknown'
		: since;
}

/** The request for `/plans/generate` (a week) or `/blocks` (a block). */
export function requestOf(form: SheetForm, goal: GoalRead | undefined): BlockRequest {
	const body: GenerateRequest & BlockRequest = {
		goal_id: form.goalId,
		week_start: form.weekStart,
		sessions_per_week: form.sessions,
		max_session_min: form.minutes,
		days: sortDays(form.days),
		days_since_last_session: daysSinceValue(form),
		other_sport_days: asksSportDays(goal) ? sortDays(form.otherSportDays) : [],
		extra_focus: goal?.extra_focus_allowed ? form.extraFocus : null,
		prefer: [...form.prefer],
		avoid: [...form.avoid]
	};
	body.mobility = mobilityOf(form); // TASK-021: saved as the profile's settings too
	if (form.setupId != null) body.setup_id = form.setupId; // TASK-026
	if (form.length === 'block' && form.goalText.trim()) body.goal_text = form.goalText.trim();
	return body;
}

/** "Change goal or focus" on the block page: the fields that apply from the next week. */
export function changeOf(form: SheetForm, goal: GoalRead | undefined): GoalChange {
	const r = requestOf(form, goal);
	return {
		goal_id: r.goal_id,
		sessions_per_week: r.sessions_per_week,
		max_session_min: r.max_session_min,
		days: r.days,
		other_sport_days: r.other_sport_days,
		extra_focus: r.extra_focus,
		prefer: r.prefer,
		avoid: r.avoid,
		mobility: r.mobility
	};
}

/** Toggle a training day, or an other-sport day (an other-sport day is not a training day). */
export function toggle(days: Weekday[], day: Weekday): Weekday[] {
	return sortDays(days.includes(day) ? days.filter((d) => d !== day) : [...days, day]);
}

/** The Plan sheet's form from a block's stored options ("Change goal or focus"). */
export function formFromBlock(
	options: Record<string, unknown>,
	goalId: string,
	fallback: SheetForm
): SheetForm {
	const list = (k: string) => (Array.isArray(options[k]) ? (options[k] as string[]) : null);
	return {
		...fallback,
		goalId,
		length: 'block',
		mobilityDays: fallback.mobilityDays,
		sessions:
			typeof options.sessions_per_week === 'number' ? options.sessions_per_week : fallback.sessions,
		minutes:
			typeof options.max_session_min === 'number' ? options.max_session_min : fallback.minutes,
		days: (list('days') as Weekday[] | null) ?? fallback.days,
		otherSportDays: (list('other_sport_days') as Weekday[] | null) ?? [],
		extraFocus: typeof options.extra_focus === 'string' ? options.extra_focus : null,
		prefer: list('prefer') ?? [],
		avoid: list('avoid') ?? [],
		// TASK-021: the block's mobility settings (else the sheet's, i.e. the profile's)
		...(options.mobility && typeof options.mobility === 'object'
			? mobilityFields(options.mobility as MobilitySettings)
			: {})
	};
}
