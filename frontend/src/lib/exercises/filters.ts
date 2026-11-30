// Exercise list filters: pure functions, kept in the URL query so a view can be bookmarked.

import type { EquipmentGroups, ExerciseSummary, Load, Stability, Status } from '../api/types.js';

export const STABILITY_ORDER: readonly Stability[] = ['low', 'medium', 'high'];
export type SupportLevel = 'none' | Stability;
export const SUPPORT_LEVELS: readonly SupportLevel[] = ['none', ...STABILITY_ORDER];

/** `support` is not a checkbox: it is available when the support level is not `none`. */
export const SUPPORT_EQUIPMENT = 'support';

export const DIFFICULTY_MIN = 1;
export const DIFFICULTY_MAX = 5;

export interface Filters {
	q: string;
	patterns: string[]; // empty = all
	status: Status | null;
	difficulty: [number, number];
	loads: Load[]; // empty = all
	/** Equipment the user has (without `support`). `null` = do not filter on equipment. */
	equipment: string[] | null;
	/** Best support the user has. Only used when `equipment` is not null. */
	support: SupportLevel;
}

export const DEFAULT_FILTERS: Filters = {
	q: '',
	patterns: [],
	status: null,
	difficulty: [DIFFICULTY_MIN, DIFFICULTY_MAX],
	loads: [],
	equipment: null,
	support: 'none'
};

export type PresetId = 'home' | 'bodyweight' | 'all';

/** Presets only set the equipment part; search, pattern and other filters stay. */
export const PRESETS: Record<PresetId, Pick<Filters, 'equipment' | 'support'>> = {
	// Owner setup (docs/catalogue-curation-01.md §1): sturdy chair = medium support,
	// big solid table = row_anchor.
	home: {
		equipment: ['dumbbell', 'pull_up_bar', 'ab_wheel', 'mat', 'row_anchor'],
		support: 'medium'
	},
	bodyweight: { equipment: [], support: 'none' },
	all: { equipment: null, support: 'none' }
};

export function applyPreset(filters: Filters, preset: PresetId): Filters {
	const p = PRESETS[preset];
	return { ...filters, equipment: p.equipment ? [...p.equipment] : null, support: p.support };
}

/** The preset the current equipment filter equals, if any. */
export function activePreset(filters: Filters): PresetId | null {
	for (const [id, p] of Object.entries(PRESETS) as [PresetId, (typeof PRESETS)[PresetId]][]) {
		const same =
			p.equipment === null
				? filters.equipment === null
				: filters.equipment !== null &&
					sameSet(p.equipment, filters.equipment) &&
					p.support === filters.support;
		if (same) return id;
	}
	return null;
}

function sameSet(a: readonly string[], b: readonly string[]): boolean {
	return a.length === b.length && a.every((x) => b.includes(x));
}

// --- matching ---------------------------------------------------------------

/**
 * Same rule as the backend `Exercise.doable_with`: every requirement group needs one available
 * item, and the support must be at least as stable as the exercise asks for.
 */
export function doableWith(
	exercise: Pick<ExerciseSummary, 'equipment' | 'support'>,
	equipment: readonly string[],
	support: SupportLevel
): boolean {
	const available = new Set(equipment);
	if (support !== 'none') available.add(SUPPORT_EQUIPMENT);
	if (!exercise.equipment.every((group) => group.some((item) => available.has(item)))) {
		return false;
	}
	if (exercise.support && support !== 'none') {
		return STABILITY_ORDER.indexOf(support) >= STABILITY_ORDER.indexOf(exercise.support);
	}
	return true;
}

export function needsNoEquipment(groups: EquipmentGroups): boolean {
	return groups.length === 0;
}

export function matches(exercise: ExerciseSummary, f: Filters): boolean {
	const q = f.q.trim().toLowerCase();
	if (q && !exercise.name.toLowerCase().includes(q)) return false;
	if (f.patterns.length && !f.patterns.includes(exercise.pattern)) return false;
	if (f.status && exercise.status !== f.status) return false;
	if (exercise.difficulty < f.difficulty[0] || exercise.difficulty > f.difficulty[1]) return false;
	if (f.loads.length && !f.loads.includes(exercise.load)) return false;
	if (f.equipment !== null && !doableWith(exercise, f.equipment, f.support)) return false;
	return true;
}

export function filterExercises(list: readonly ExerciseSummary[], f: Filters): ExerciseSummary[] {
	return list.filter((e) => matches(e, f));
}

/** Groups in the given pattern order; patterns without matches are left out. */
export function groupByPattern(
	list: readonly ExerciseSummary[],
	patternOrder: readonly string[]
): [string, ExerciseSummary[]][] {
	const groups = new Map<string, ExerciseSummary[]>(patternOrder.map((p) => [p, []]));
	for (const e of list) {
		if (!groups.has(e.pattern)) groups.set(e.pattern, []);
		groups.get(e.pattern)!.push(e);
	}
	return [...groups].filter(([, items]) => items.length > 0);
}

// --- URL query ----------------------------------------------------------------
// q=text  p=squat,hinge  st=draft  d=2-4  load=bodyweight  eq=dumbbell,mat (eq= : nothing)  sup=low
// Defaults are left out, so an unfiltered view has a clean URL.

const LIST_SEP = ',';

/** Read-only view of a query (`URLSearchParams` or SvelteKit's `page.url.searchParams`). */
export type QueryParams = Pick<URLSearchParams, 'get' | 'has'>;

function list(params: QueryParams, key: string): string[] {
	const raw = params.get(key);
	return raw ? raw.split(LIST_SEP).filter(Boolean) : [];
}

function clampDifficulty(n: number): number {
	return Math.min(DIFFICULTY_MAX, Math.max(DIFFICULTY_MIN, Math.round(n)));
}

export function parseFilters(params: QueryParams): Filters {
	const f: Filters = { ...DEFAULT_FILTERS, difficulty: [...DEFAULT_FILTERS.difficulty] };
	f.q = params.get('q') ?? '';
	f.patterns = list(params, 'p');
	const st = params.get('st');
	f.status = st === 'draft' || st === 'curated' ? st : null;
	const d = params.get('d')?.match(/^(\d)-(\d)$/);
	if (d) {
		const lo = clampDifficulty(Number(d[1]));
		const hi = clampDifficulty(Number(d[2]));
		f.difficulty = [Math.min(lo, hi), Math.max(lo, hi)];
	}
	f.loads = list(params, 'load') as Load[];
	f.equipment = params.has('eq') ? list(params, 'eq').filter((e) => e !== SUPPORT_EQUIPMENT) : null;
	const sup = params.get('sup');
	f.support = SUPPORT_LEVELS.includes(sup as SupportLevel) ? (sup as SupportLevel) : 'none';
	return f;
}

export function serializeFilters(f: Filters): URLSearchParams {
	const params = new URLSearchParams();
	if (f.q.trim()) params.set('q', f.q);
	if (f.patterns.length) params.set('p', f.patterns.join(LIST_SEP));
	if (f.status) params.set('st', f.status);
	if (f.difficulty[0] !== DIFFICULTY_MIN || f.difficulty[1] !== DIFFICULTY_MAX) {
		params.set('d', `${f.difficulty[0]}-${f.difficulty[1]}`);
	}
	if (f.loads.length) params.set('load', f.loads.join(LIST_SEP));
	if (f.equipment !== null) {
		params.set('eq', f.equipment.join(LIST_SEP));
		if (f.support !== 'none') params.set('sup', f.support);
	}
	return params;
}

export function isDefault(f: Filters): boolean {
	return serializeFilters(f).size === 0;
}
