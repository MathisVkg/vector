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
	/** TASK-021: a mobility hold uses the same timer ("Start 40 s"); a rest when absent. */
	kind?: 'rest' | 'hold';
	/** A hold done on each side: "Switch sides" halfway. */
	sides?: boolean;
}

// --- mobility holds (TASK-021) ------------------------------------------------------------------

/** The hold's whole time: the planned hold, twice for a per-side item. */
export function holdTotal(item: Pick<PlanItemRead, 'seconds_max' | 'unilateral'>): number {
	const s = item.seconds_max ?? 0;
	return item.unilateral ? s * 2 : s;
}

export function startHold(
	item: Pick<PlanItemRead, 'id' | 'seconds_max' | 'unilateral'>,
	now: number
): RestTimer {
	const total = holdTotal(item);
	return {
		planItemId: item.id,
		endsAt: now + total * 1000,
		total,
		kind: 'hold',
		sides: item.unilateral
	};
}

/** "Switch sides": a per-side hold past its half (and still running). */
export function holdSwitched(timer: RestTimer | null, now: number): boolean {
	if (!timer || timer.kind !== 'hold' || !timer.sides) return false;
	return now >= timer.endsAt - (timer.total * 1000) / 2 && now < timer.endsAt;
}

/** A mobility item is a hold (seconds) or dynamic (reps). */
export function isHold(item: Pick<PlanItemRead, 'seconds_max'>): boolean {
	return item.seconds_max !== null;
}

/** The values a mobility round logs: the planned hold or reps; no load, no RIR. */
export function mobilityValues(item: Pick<PlanItemRead, 'seconds_max' | 'reps_max'>): SetValues {
	return isHold(item)
		? { reps: null, seconds: item.seconds_max, load_kg: null, rir: null }
		: { reps: item.reps_max, seconds: null, load_kg: null, rir: null };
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

/** TASK-017: −15 s never goes below "now" (the rest is then over). */
export function changeRest(timer: RestTimer, seconds: number, now: number): RestTimer {
	if (seconds >= 0) return addRest(timer, seconds, now);
	const endsAt = Math.max(now, timer.endsAt + seconds * 1000);
	return { ...timer, endsAt, total: Math.max(0, timer.total + seconds) };
}

/** TASK-017: "Rest done" stays this long after 00:00, then the rest disappears. */
export const REST_DONE_MS = 3000;

export type RestPhase = 'none' | 'running' | 'done';

/** running until the end time, then "done" for REST_DONE_MS, then none. */
export function restPhase(timer: RestTimer | null, now: number): RestPhase {
	if (!timer) return 'none';
	if (now < timer.endsAt) return 'running';
	return now < timer.endsAt + REST_DONE_MS ? 'done' : 'none';
}

// --- rest choices (TASK-017; display and timer only, never the plan) ---------------------------

export type RestMode = 'planned' | 'shorter' | 'longer';
export const REST_STEPS = [60, 75, 90, 120] as const;
export const REST_MODE_DELTA = 30;
export const REST_MIN = 30;

/** The planned rest after the profile's "Rest times" setting. */
export function profileRest(planned: number, mode: RestMode | null | undefined): number {
	if (planned <= 0) return planned;
	if (mode === 'shorter') return Math.max(REST_MIN, planned - REST_MODE_DELTA);
	if (mode === 'longer') return planned + REST_MODE_DELTA;
	return planned;
}

/** The rest used for an exercise: its own choice wins over the profile setting. */
export function effectiveRest(
	planned: number,
	choice: number | null | undefined,
	mode: RestMode | null | undefined
): number {
	if (planned <= 0) return planned;
	return choice ?? profileRest(planned, mode);
}

/** The values a tap on the rest chip cycles through (60 / 75 / 90 / 120 and the planned one). */
export function restOptions(planned: number): number[] {
	return [...new Set([...REST_STEPS, planned])].filter((n) => n > 0).sort((a, b) => a - b);
}

/**
 * The next value of the chip and what to remember: `null` when the next value is the default
 * (the planned rest after the profile setting), so nothing is stored for the exercise.
 */
export function cycleRest(
	planned: number,
	current: number,
	mode: RestMode | null | undefined
): { value: number; choice: number | null } {
	const options = restOptions(planned);
	const next = options.find((n) => n > current) ?? options[0];
	return { value: next, choice: next === profileRest(planned, mode) ? null : next };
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
	return { main: 0, accessory: 1, finisher: 2, mobility: 3 }[i.block] ?? 1;
}

// --- tap guard and undo ---------------------------------------------------------------------------

export const TAP_GUARD_MS = 1000;
export const UNDO_MS = 6000;

/** The button ignores a second tap within 1 s. */
export function acceptTap(lastTap: number | null, now: number): boolean {
	return lastTap === null || now - lastTap >= TAP_GUARD_MS;
}

// --- finisher rounds (TASK-026) -----------------------------------------------------------------

/** The card's − / +: the rounds of this session (session.yaml finisher.rounds.max). */
export const ROUNDS_MIN = 1;
export const ROUNDS_MAX = 8;
export const ROUNDS_KEY = 'vector.finisherRounds';

/** Rounds chosen on the card, per plan item. The plan's own dose never changes. */
export type RoundChoices = Record<string, number>;

/** The rounds to do now: the choice on the card, else the plan's; never below the logged ones. */
export function roundsOf(
	item: Pick<PlanItemRead, 'id' | 'sets' | 'block'>,
	choices: RoundChoices,
	logged = 0
): number {
	if (item.block !== 'finisher') return item.sets;
	return Math.max(choices[item.id] ?? item.sets, logged);
}

/** One round more or less; the same as the plan's number stores nothing. */
export function changeRounds(
	item: Pick<PlanItemRead, 'id' | 'sets' | 'block'>,
	choices: RoundChoices,
	delta: number,
	logged = 0
): RoundChoices {
	const now = roundsOf(item, choices, logged);
	const top = Math.max(ROUNDS_MAX, now);
	const next = Math.min(top, Math.max(ROUNDS_MIN, logged, now + delta));
	const out = { ...choices };
	if (next === item.sets) delete out[item.id];
	else out[item.id] = next;
	return out;
}

/** The session with the chosen rounds (the rest timer and the finish summary count these). */
export function withRounds<T extends Pick<PlanSessionRead, 'items'>>(
	session: T,
	choices: RoundChoices
): T {
	const items = session.items.map((i) => {
		const sets = roundsOf(i, choices);
		return sets === i.sets ? i : { ...i, sets };
	});
	return { ...session, items };
}

/** The line under the rounds: what the next one will be. */
export type RoundsNote = 'next' | 'hold' | 'max' | 'light';
export function roundsNote(
	item: Pick<PlanItemRead, 'sets' | 'reasons'>,
	rounds: number
): RoundsNote {
	if (item.reasons.some((r) => r.code === 'deload_week')) return 'light';
	if (rounds < item.sets) return 'hold';
	return rounds >= ROUNDS_MAX ? 'max' : 'next';
}

/** Read the stored choices; anything malformed counts as none. */
export function parseRounds(raw: string | null): RoundChoices {
	if (!raw) return {};
	try {
		const v: unknown = JSON.parse(raw);
		if (!v || typeof v !== 'object' || Array.isArray(v)) return {};
		return Object.fromEntries(
			Object.entries(v).filter(
				(e): e is [string, number] =>
					Number.isInteger(e[1]) && e[1] >= ROUNDS_MIN && e[1] <= ROUNDS_MAX
			)
		);
	} catch {
		return {};
	}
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

// --- the open session, kept above the routes (TASK-017) -----------------------------------------

export interface OpenSession {
	id: number; // the session log
	planSessionId: number | null;
	rest: RestTimer | null;
}

export const OPEN_SESSION_KEY = 'vector.openSession';

/** Read the stored open session; anything malformed counts as none. */
export function parseOpenSession(raw: string | null): OpenSession | null {
	if (!raw) return null;
	try {
		const v = JSON.parse(raw) as Partial<OpenSession>;
		if (
			typeof v.id !== 'number' ||
			(typeof v.planSessionId !== 'number' && v.planSessionId !== null)
		)
			return null;
		const r = v.rest as Partial<RestTimer> | null | undefined;
		const rest =
			r && typeof r.planItemId === 'number' && typeof r.endsAt === 'number'
				? {
						planItemId: r.planItemId,
						endsAt: r.endsAt,
						total: Number(r.total) || 0,
						...(r.kind === 'hold' ? { kind: 'hold' as const, sides: Boolean(r.sides) } : {})
					}
				: null;
		return { id: v.id, planSessionId: v.planSessionId, rest };
	} catch {
		return null;
	}
}
