// History views (pure): sets grouped by exercise, and the exercise history lines.

import type { ExerciseHistory, SetRead } from '../api/types.js';
import { setText } from './logic.js';

export interface SetGroup {
	exerciseId: string;
	name: string;
	sets: SetRead[];
}

/** A session's sets grouped by exercise, in the order they were first logged. */
export function groupSets(sets: SetRead[]): SetGroup[] {
	const groups: SetGroup[] = [];
	for (const s of sets) {
		let g = groups.find(
			(x) => x.exerciseId === s.exercise_id && x.sets[0]?.plan_item_id === s.plan_item_id
		);
		if (!g) {
			g = { exerciseId: s.exercise_id, name: s.name, sets: [] };
			groups.push(g);
		}
		g.sets.push(s);
	}
	for (const g of groups) g.sets.sort((a, b) => a.set_index - b.set_index);
	return groups;
}

/** "3 × 10 @ 15.65 kg" when every set is the same, else "15.65 kg × 10, 15.65 kg × 9". */
export function setsLine(sets: SetRead[]): string {
	if (!sets.length) return '';
	const same = sets.every(
		(s) => s.reps === sets[0].reps && s.seconds === sets[0].seconds && s.load_kg === sets[0].load_kg
	);
	if (same) {
		const s = sets[0];
		const work = s.seconds !== null ? `${s.seconds} s` : `${s.reps}`;
		return `${sets.length} × ${work}${s.load_kg !== null ? ` @ ${s.load_kg} kg` : ''}`;
	}
	return sets.map((s) => setText(s)).join(', ');
}

export function historyLines(h: ExerciseHistory): { date: string; text: string }[] {
	return h.sessions.map((s) => ({ date: s.date, text: setsLine(s.sets) }));
}

/** TASK-017: what the edit sheet needs, from a logged set (History has no plan item). */
export function historyItem(set: SetRead) {
	return {
		name: set.name,
		block: 'main' as const,
		measure: set.seconds !== null ? ('seconds' as const) : ('reps' as const),
		reps_min: set.reps,
		seconds_min: set.seconds,
		load_hint: null
	};
}
