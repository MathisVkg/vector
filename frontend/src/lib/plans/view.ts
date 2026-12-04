// Plan view model: blocks of a session, dose text, volume bars, swap options. Pure functions,
// so they can be unit tested without the UI or the i18n runtime.

import type {
	CandidateRead,
	PlanItemRead,
	PlanSessionRead,
	VolumeLine,
	Weekday
} from '../api/types.js';

export const WEEKDAYS: readonly Weekday[] = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];

export type ViewBlockName = 'warmup' | 'main' | 'accessory' | 'finisher' | 'cooldown';

export interface ViewBlock {
	name: ViewBlockName;
	/** Fixed duration for warm-up / cool-down; null for blocks made of items. */
	durationSec: number | null;
	items: PlanItemRead[];
}

const ITEM_BLOCKS: readonly ViewBlockName[] = ['main', 'accessory', 'finisher'];

/** Session blocks in order (§4): warm-up, main + secondary, accessories, finisher, cool-down.
 *  Empty item blocks are left out. */
export function sessionBlocks(session: PlanSessionRead): ViewBlock[] {
	const fixed = (name: 'warmup' | 'cooldown'): ViewBlock[] => {
		const b = session.fixed_blocks.find((f) => f.name === name);
		return b ? [{ name, durationSec: b.duration_sec, items: [] }] : [];
	};
	const middle = ITEM_BLOCKS.map((name) => ({
		name,
		durationSec: null,
		items: session.items
			.filter((i) => i.block === name)
			.sort((a, b) => a.order - b.order || a.id - b.id)
	})).filter((b) => b.items.length > 0);
	return [...fixed('warmup'), ...middle, ...fixed('cooldown')];
}

function range(min: number | null, max: number | null): string {
	if (min === null || max === null) return '';
	return min === max ? `${min}` : `${min}–${max}`;
}

export interface DoseText {
	/** e.g. "3 × 6–12" or "2 × 20–45 s"; "/side" is added for one-sided exercises. */
	main: string;
	rir: string | null; // e.g. "1–2"
	rest: string; // e.g. "90 s"
}

export function doseText(item: PlanItemRead): DoseText {
	const side = item.unilateral && item.block !== 'finisher' ? '/side' : '';
	let main: string;
	if (item.block === 'finisher') {
		main = `${item.sets} × ${item.seconds_max ?? 0} s`;
	} else if (item.seconds_min !== null) {
		main = `${item.sets} × ${range(item.seconds_min, item.seconds_max)} s${side}`;
	} else {
		main = `${item.sets} × ${range(item.reps_min, item.reps_max)}${side}`;
	}
	return {
		main,
		rir: item.rir_min !== null ? range(item.rir_min, item.rir_max) : null,
		rest: `${item.rest_sec} s`
	};
}

/** "2026-12-07" + weekday -> local date label parts without time zone surprises. */
export function dateParts(iso: string): { day: number; month: number; year: number } {
	const [year, month, day] = iso.split('-').map(Number);
	return { day, month, year };
}

/** "2026-12-07" → "7 December" (the plan page and the plan list, TASK-015). */
export function dayMonth(iso: string): string {
	const { day, month, year } = dateParts(iso);
	const name = new Date(year, month - 1, day).toLocaleDateString('en-GB', { month: 'long' });
	return `${day} ${name}`;
}

/** TASK-015: the active block's first draft week, shown on the Plan page when no plan is
 * active this week ("Week 1 of your block is ready"). */
export function readyBlockWeek<W extends { week_index: number; status: string }>(
	block: { plans: W[] } | null | undefined
): W | null {
	const drafts = (block?.plans ?? []).filter((p) => p.status === 'draft');
	return drafts.sort((a, b) => a.week_index - b.week_index)[0] ?? null;
}

// --- volume bars ------------------------------------------------------------------------

export type VolumeStatus = 'below' | 'low' | 'target' | 'high' | 'over';

export interface VolumeBar {
	muscle: string;
	sets: number;
	/** Percentages of the bar width (the scale is max(maximum, sets)). */
	fill: number;
	minimum: number;
	targetFrom: number;
	targetTo: number;
	maximum: number;
	status: VolumeStatus;
	line: VolumeLine;
}

export function volumeStatus(line: VolumeLine): VolumeStatus {
	if (line.sets > line.maximum) return 'over';
	if (line.sets < line.minimum) return 'below';
	if (line.sets < line.target_min) return 'low';
	if (line.sets > line.target_max) return 'high';
	return 'target';
}

export function volumeBars(volume: Record<string, VolumeLine>): VolumeBar[] {
	const pct = (v: number, scale: number) => Math.round((Math.min(v, scale) / scale) * 1000) / 10;
	return Object.entries(volume)
		.map(([muscle, line]) => {
			const scale = Math.max(line.maximum, line.sets, 1);
			return {
				muscle,
				sets: line.sets,
				fill: pct(line.sets, scale),
				minimum: pct(line.minimum, scale),
				targetFrom: pct(line.target_min, scale),
				targetTo: pct(line.target_max, scale),
				maximum: pct(line.maximum, scale),
				status: volumeStatus(line),
				line
			};
		})
		.sort((a, b) => b.sets - a.sets || a.muscle.localeCompare(b.muscle));
}

// --- swap -----------------------------------------------------------------------------

export interface SwapOption {
	exerciseId: string;
	name: string;
	score: number;
	/** The score parts that differ from the current exercise: the short "why". */
	why: { part: string; value: number; better: boolean }[];
}

/** The other stored candidates, best first, with the parts where they differ. */
export function swapOptions(item: PlanItemRead): SwapOption[] {
	const current = item.candidates_named.find((c) => c.exercise_id === item.exercise_id);
	return item.candidates_named
		.filter((c) => c.exercise_id !== item.exercise_id)
		.sort((a, b) => b.score - a.score || a.exercise_id.localeCompare(b.exercise_id))
		.map((c: CandidateRead) => ({
			exerciseId: c.exercise_id,
			name: c.name,
			score: c.score,
			why: Object.entries(c.parts)
				.filter(([part, value]) => !current || current.parts[part] !== value)
				.map(([part, value]) => ({
					part,
					value,
					better: current ? value > (current.parts[part] ?? 0) : false
				}))
		}));
}
