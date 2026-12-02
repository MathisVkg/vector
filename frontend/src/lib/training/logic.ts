// Training flow logic (pure): prefill, the set list with optimistic sets, the rest timer and the
// finish summary. The Today page drives it through `controller.svelte.ts`.

import type { PlanItemRead, PlanSessionRead, SetRead, SetValues } from '../api/types.js';

// --- logged sets (server + optimistic) ----------------------------------------------------------

export type SetStatus = 'synced' | 'pending';

export interface LocalSet extends SetValues {
	clientId: string;
	id: number | null; // null until the server confirms it
	planItemId: number;
	exerciseId: string;
	setIndex: number;
	status: SetStatus;
	warning: 'extra_set' | null;
}

export function fromServer(s: SetRead): LocalSet {
	return {
		clientId: s.client_id,
		id: s.id,
		planItemId: s.plan_item_id ?? -1,
		exerciseId: s.exercise_id,
		setIndex: s.set_index,
		reps: s.reps,
		seconds: s.seconds,
		load_kg: s.load_kg,
		rir: s.rir,
		status: 'synced',
		warning: s.warning
	};
}

/** The item's sets in order (1, 2, 3 …). */
export function setsOf(sets: LocalSet[], planItemId: number): LocalSet[] {
	return sets.filter((s) => s.planItemId === planItemId).sort((a, b) => a.setIndex - b.setIndex);
}

/** Add a set optimistically: the next index of its item, pending until confirmed. */
export function addSet(
	sets: LocalSet[],
	item: Pick<PlanItemRead, 'id' | 'exercise_id' | 'sets'>,
	values: SetValues,
	clientId: string
): LocalSet[] {
	const index = setsOf(sets, item.id).length + 1;
	return [
		...sets,
		{
			clientId,
			id: null,
			planItemId: item.id,
			exerciseId: item.exercise_id,
			setIndex: index,
			...values,
			status: 'pending',
			warning: index > item.sets ? 'extra_set' : null
		}
	];
}

/** The server confirmed a set (or returned the already logged one for a retried client id). */
export function confirmSet(sets: LocalSet[], server: SetRead): LocalSet[] {
	return sets.map((s) => (s.clientId === server.client_id ? fromServer(server) : s));
}

/** Remove a set and renumber the item's remaining sets 1..n (same as the server). */
export function removeSet(sets: LocalSet[], clientId: string): LocalSet[] {
	const gone = sets.find((s) => s.clientId === clientId);
	if (!gone) return sets;
	const rest = sets.filter((s) => s.clientId !== clientId);
	const order = setsOf(rest, gone.planItemId).map((s) => s.clientId);
	return rest.map((s) =>
		s.planItemId === gone.planItemId ? { ...s, setIndex: order.indexOf(s.clientId) + 1 } : s
	);
}

export function editSet(
	sets: LocalSet[],
	clientId: string,
	values: Partial<SetValues>
): LocalSet[] {
	return sets.map((s) => (s.clientId === clientId ? { ...s, ...values } : s));
}

// --- prefill (one-tap logging) ------------------------------------------------------------------

/** Seconds-measured exercise or a finisher round. */
export function isTimed(item: Pick<PlanItemRead, 'measure' | 'block'>): boolean {
	return item.block === 'finisher' || item.measure === 'seconds';
}

/**
 * The values one tap logs:
 * - reps: the previous set of this session, else the prescribed target (`progression`), else
 *   the bottom of the range; seconds likewise (the finisher: one work interval);
 * - load: the highlighted chip, else the prescribed `load_kg`, else the last load used for this
 *   exercise (only when still achievable); none for bodyweight;
 * - RIR: the plan's target (its lower bound), none for the finisher.
 */
export function prefill(
	item: PlanItemRead,
	sessionSets: LocalSet[],
	selectedLoad: number | null,
	lastLoads: Record<string, number>
): SetValues {
	const previous = setsOf(sessionSets, item.id).at(-1) ?? null;
	const timed = isTimed(item);
	const loads = item.load_hint?.loads_kg ?? [];
	const achievable = (kg: number | null | undefined) =>
		kg !== null && kg !== undefined && loads.some((x) => Math.abs(x - kg) < 1e-6) ? kg : null;
	let load: number | null = null;
	if (loads.length) {
		load =
			achievable(selectedLoad) ??
			achievable(item.load_kg) ??
			achievable(lastLoads[item.exercise_id]);
	}
	if (timed) {
		const seconds =
			item.block === 'finisher'
				? (item.seconds_max ?? item.seconds_min ?? 30)
				: (previous?.seconds ?? item.seconds_min ?? 30);
		return {
			reps: null,
			seconds,
			load_kg: load,
			rir: item.block === 'finisher' ? null : rirOf(item)
		};
	}
	const reps =
		previous?.reps ?? item.progression?.target_reps ?? item.reps_min ?? item.reps_max ?? 8;
	return { reps, seconds: null, load_kg: load, rir: rirOf(item) };
}

/**
 * TASK-011 fix: a loaded exercise with no load to log (no highlighted chip, no prescription, no
 * earlier load) must not log a set without a load: the card asks for a load first.
 */
export function needsLoadPick(
	item: PlanItemRead,
	sessionSets: LocalSet[],
	selectedLoad: number | null,
	lastLoads: Record<string, number>
): boolean {
	if (item.block === 'finisher' || !item.load_hint?.loads_kg.length) return false;
	return prefill(item, sessionSets, selectedLoad, lastLoads).load_kg === null;
}

function rirOf(item: Pick<PlanItemRead, 'rir_min'>): number | null {
	return item.rir_min === null ? null : Math.min(3, Math.max(0, item.rir_min));
}

// --- rest timer (timestamp-based) ---------------------------------------------------------------

export interface RestTimer {
	planItemId: number;
	endsAt: number; // epoch ms: correct after the screen locks or the tab sleeps
	total: number; // seconds, for the progress ring
}

export function startRest(planItemId: number, restSec: number, now: number): RestTimer {
	return { planItemId, endsAt: now + restSec * 1000, total: restSec };
}

export function remaining(timer: RestTimer | null, now: number): number {
	if (!timer) return 0;
	return Math.max(0, Math.ceil((timer.endsAt - now) / 1000));
}

export function addRest(timer: RestTimer, seconds: number, now: number): RestTimer {
	const base = Math.max(timer.endsAt, now); // +15 s after it ran out restarts from now
	return { ...timer, endsAt: base + seconds * 1000, total: timer.total + seconds };
}

export function formatClock(seconds: number): string {
	const m = Math.floor(seconds / 60);
	const s = seconds % 60;
	return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

/** No rest after the last set of the last exercise of the session. */
export function restAfter(
	session: Pick<PlanSessionRead, 'items'>,
	item: Pick<PlanItemRead, 'id' | 'sets'>,
	sets: LocalSet[]
): boolean {
	const items = [...session.items].sort((a, b) => rank(a) - rank(b) || a.order - b.order);
	const last = items.at(-1);
	return !(last && last.id === item.id && setsOf(sets, item.id).length >= item.sets);
}

function rank(i: Pick<PlanItemRead, 'block'>): number {
	return { main: 0, accessory: 1, finisher: 2 }[i.block] ?? 1;
}

// --- tap guard and undo ---------------------------------------------------------------------------

export const TAP_GUARD_MS = 1000;
export const UNDO_MS = 6000;

/** The button ignores a second tap within 1 s. */
export function acceptTap(lastTap: number | null, now: number): boolean {
	return lastTap === null || now - lastTap >= TAP_GUARD_MS;
}

// --- finish summary -----------------------------------------------------------------------------

export interface Summary {
	done: number;
	prescribed: number;
	unlogged: number; // prescribed sets not logged (extra sets don't make up for others)
	minutes: number;
	exercises: { id: string; name: string }[]; // exercises with at least one set (pain toggles)
}

export function summary(
	session: Pick<PlanSessionRead, 'items'>,
	sets: LocalSet[],
	startedAt: number,
	now: number
): Summary {
	let unlogged = 0;
	const exercises: { id: string; name: string }[] = [];
	for (const it of session.items) {
		const n = setsOf(sets, it.id).length;
		unlogged += Math.max(0, it.sets - n);
		if (n > 0 && !exercises.some((e) => e.id === it.exercise_id)) {
			exercises.push({ id: it.exercise_id, name: it.name });
		}
	}
	return {
		done: sets.length,
		prescribed: session.items.reduce((n, it) => n + it.sets, 0),
		unlogged,
		minutes: Math.max(0, Math.round((now - startedAt) / 60000)),
		exercises
	};
}

/** "15.65 kg × 10", "30 s", "× 12" (bodyweight). */
export function setText(v: SetValues): string {
	const work = v.seconds !== null ? `${v.seconds} s` : `${v.reps ?? 0}`;
	if (v.load_kg !== null) return `${v.load_kg} kg × ${work}`;
	return v.seconds !== null ? work : `× ${work}`;
}
