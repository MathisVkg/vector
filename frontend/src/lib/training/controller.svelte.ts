// The training session on Today: start, one-tap logging (optimistic), undo, edit / remove,
// rest timer, finish, and the offline queue. All rules live in `logic.ts` / `queue.ts`.
// TASK-017: the rest timer and "a session is open" live in `session.svelte.ts` (whole app).

import { errorMessage } from '../api/errors.js';
import { ApiError, api } from '../api/client.js';
import type {
	FinishBody,
	PlanItemRead,
	PlanSessionRead,
	SessionRead,
	SetValues
} from '../api/types.js';
import {
	acceptTap,
	addSet,
	changeRounds,
	confirmSet,
	cycleRest,
	editSet,
	effectiveRest,
	fromServer,
	mobilityValues,
	parseRounds,
	prefill,
	removeSet,
	restAfter,
	ROUNDS_KEY,
	roundsOf,
	startHold,
	setsOf,
	UNDO_MS,
	withRounds,
	type LocalSet,
	type RestMode,
	type RestTimer,
	type RoundChoices
} from './logic.js';
import * as q from './queue.js';
import { openSession } from './session.svelte.js';

export interface UndoInfo {
	clientId: string;
	index: number;
	values: SetValues;
	until: number;
}

function storage(): q.KeyValue | null {
	try {
		return typeof localStorage === 'undefined' ? null : localStorage;
	} catch {
		return null;
	}
}

export class Training {
	session = $state<SessionRead | null>(null);
	sets = $state<LocalSet[]>([]);
	now = $state(Date.now());
	/** TASK-017: the rest chosen per exercise (s) and the profile's "Rest times". */
	rests = $state<Record<string, number>>({});
	restMode = $state<RestMode>('planned');
	/** TASK-026: finisher rounds chosen on the card (− / +), per plan item; kept on this device
	 * until the session ends. What is logged is what counts. */
	rounds = $state<RoundChoices>({});
	undo = $state<UndoInfo | null>(null);
	error = $state<string | null>(null);
	busy = $state(false);
	lastLoads: Record<string, number>;

	private lastTap: number | null = null;
	// client ids with a request on the way: bookkeeping only, nothing renders it (not reactive)
	// eslint-disable-next-line svelte/prefer-svelte-reactivity
	private inFlight = new Set<string>();
	private queue: q.QueuedSet[] = [];
	private changes: q.QueuedChange[] = []; // TASK-017: queued edits / deletes
	private ticker: ReturnType<typeof setInterval> | null = null;
	private retryTimer: ReturnType<typeof setTimeout> | null = null;
	/** TASK-021: mobility items skipped in this session ("Skip" in the swap sheet). */
	skipped = $state<number[]>([]);
	/** The open session's plan items (a hold that ends logs its round). */
	private items: PlanItemRead[] = [];
	private planSession: PlanSessionRead | null = null;
	private onOnline = () => void this.flush(true);
	private onVisible = () => (this.now = Date.now());

	constructor(current: SessionRead | null, lastLoads: Record<string, number> = {}) {
		this.lastLoads = { ...lastLoads };
		this.queue = q.load(storage());
		this.changes = q.loadChanges(storage());
		this.rounds = parseRounds(this.stored(ROUNDS_KEY));
		this.adopt(current);
		if (typeof window !== 'undefined') {
			window.addEventListener('online', this.onOnline);
			document.addEventListener('visibilitychange', this.onVisible);
		}
		void this.flush(true);
		openSession.onHoldEnd = (id) => this.holdEnded(id);
	}

	/** Today tells which plan session is shown for the open log (its items for holds). */
	bindSession(ps: PlanSessionRead | null): void {
		this.planSession = ps;
		this.items = ps?.items ?? [];
		// a hold that ended while Today was closed: log it now
		const rest = openSession.rest;
		if (rest?.kind === 'hold' && Date.now() >= rest.endsAt) {
			openSession.skip();
			this.holdEnded(rest.planItemId);
		}
	}

	dispose(): void {
		if (openSession.onHoldEnd) openSession.onHoldEnd = null;
		if (this.ticker) clearInterval(this.ticker);
		if (this.retryTimer) clearTimeout(this.retryTimer);
		if (typeof window !== 'undefined') {
			window.removeEventListener('online', this.onOnline);
			document.removeEventListener('visibilitychange', this.onVisible);
		}
	}

	/** Restore a session from the server (page reload): its sets plus any still queued here. */
	private adopt(current: SessionRead | null): void {
		this.session = current;
		if (current?.status === 'in_progress') openSession.begin(current.id, current.plan_session_id);
		else openSession.end(); // nothing in progress on the server: no bar anywhere
		const server = (current?.sets ?? []).map(fromServer);
		const pending: LocalSet[] = [];
		for (const entry of this.queue) {
			if (entry.sessionId !== current?.id) continue;
			if (server.some((s) => s.clientId === entry.body.client_id)) continue;
			const idx = server.filter((s) => s.planItemId === entry.body.plan_item_id).length;
			pending.push({
				clientId: entry.body.client_id,
				id: null,
				planItemId: entry.body.plan_item_id,
				exerciseId: '',
				setIndex: idx + pending.filter((p) => p.planItemId === entry.body.plan_item_id).length + 1,
				reps: entry.body.reps,
				seconds: entry.body.seconds,
				load_kg: entry.body.load_kg,
				rir: entry.body.rir,
				status: 'pending',
				warning: null
			});
		}
		this.queue = this.queue.filter((e) => e.sessionId === current?.id);
		this.persist();
		this.sets = [...server, ...pending];
	}

	get active(): boolean {
		return this.session?.status === 'in_progress';
	}

	isFor(planSessionId: number): boolean {
		return this.active && this.session?.plan_session_id === planSessionId;
	}

	setsOf(planItemId: number): LocalSet[] {
		return setsOf(this.sets, planItemId);
	}

	get pendingCount(): number {
		return this.sets.filter((s) => s.status === 'pending').length + this.changes.length;
	}

	get rest(): RestTimer | null {
		return openSession.rest;
	}

	/** "Rest done", shown for about 3 s after 00:00 */
	get restDone(): boolean {
		return openSession.phase === 'done';
	}

	get restLeft(): number {
		return openSession.left;
	}

	/** TASK-021: a per-side hold past its half. */
	get switchSides(): boolean {
		return openSession.switchSides;
	}

	private fail(err: unknown): void {
		this.error = errorMessage(err);
	}

	// --- session ---------------------------------------------------------------------------

	async start(planSessionId: number): Promise<void> {
		this.busy = true;
		this.error = null;
		try {
			this.adopt(await api.startSession(planSessionId));
		} catch (err) {
			if (err instanceof ApiError && err.detail?.includes('SESSION_IN_PROGRESS')) {
				this.adopt(await api.currentSession().catch(() => null));
			} else this.fail(err);
		} finally {
			this.busy = false;
		}
	}

	async finish(body: FinishBody): Promise<SessionRead | null> {
		if (!this.session) return null;
		this.busy = true;
		this.error = null;
		try {
			await this.flush(true);
			const done = await api.finishSession(this.session.id, body);
			this.session = done;
			openSession.end();
			this.saveRounds({}); // the choices were for this session
			return done;
		} catch (err) {
			this.fail(err);
			return null;
		} finally {
			this.busy = false;
		}
	}

	async abandon(): Promise<void> {
		if (!this.session) return;
		try {
			this.session = await api.abandonSession(this.session.id);
			openSession.end();
		} catch (err) {
			this.fail(err);
		}
	}

	// --- finisher rounds (TASK-026) --------------------------------------------------------

	private stored(key: string): string | null {
		try {
			return storage()?.getItem(key) ?? null;
		} catch {
			return null;
		}
	}

	/** The rounds of a finisher in this session: the card's choice, else the plan's. */
	roundsOf(item: PlanItemRead): number {
		return roundsOf(item, this.rounds, this.setsOf(item.id).length);
	}

	changeRounds(item: PlanItemRead, delta: number): void {
		this.saveRounds(changeRounds(item, this.rounds, delta, this.setsOf(item.id).length));
	}

	private saveRounds(next: RoundChoices): void {
		this.rounds = next;
		try {
			storage()?.setItem(ROUNDS_KEY, JSON.stringify(next));
		} catch {
			// private mode or full storage: the choice holds while the page is open
		}
	}

	// --- sets ------------------------------------------------------------------------------

	/** One tap: log the next set with the prefilled values. Returns false when ignored. */
	log(item: PlanItemRead, planSession: PlanSessionRead, selectedLoad: number | null): boolean {
		const session = this.session;
		if (!session || !this.active) return false;
		const now = Date.now();
		if (!acceptTap(this.lastTap, now)) return false;
		this.lastTap = now;
		const values = prefill(item, this.sets, selectedLoad, this.lastLoads);
		const clientId = q.newClientId(now);
		this.sets = addSet(this.sets, item, values, clientId);
		if (values.load_kg !== null) this.lastLoads[item.exercise_id] = values.load_kg;
		const index = this.setsOf(item.id).length;
		this.undo = { clientId, index, values, until: now + UNDO_MS };
		const plan = withRounds(planSession, this.rounds);
		const dose = plan.items.find((i) => i.id === item.id) ?? item;
		if (restAfter(plan, dose, this.sets)) openSession.startRest(item.id, this.restFor(item));
		this.startTicker(); // the undo expiry
		void this.send(session.id, { client_id: clientId, plan_item_id: item.id, ...values });
		return true;
	}

	// --- mobility (TASK-021) -------------------------------------------------------------------

	/** "Start 40 s": the hold's countdown on the shared timer; its end logs the round. */
	startHold(item: PlanItemRead): void {
		if (!this.active) return;
		openSession.startHold(startHold(item, Date.now()));
	}

	stopHold(): void {
		if (openSession.rest?.kind === 'hold') openSession.skip();
	}

	private holdEnded(planItemId: number): void {
		const item = this.items.find((i) => i.id === planItemId);
		if (item) this.logMobility(item);
	}

	/** One mobility round (a hold that ended, or "Done" for a dynamic item): no rest timer. */
	logMobility(item: PlanItemRead): boolean {
		const session = this.session;
		if (!session || !this.active) return false;
		if (this.setsOf(item.id).length >= item.sets) return false;
		const now = Date.now();
		const values = mobilityValues(item);
		const clientId = q.newClientId(now);
		this.sets = addSet(this.sets, item, values, clientId);
		this.undo = { clientId, index: this.setsOf(item.id).length, values, until: now + UNDO_MS };
		this.startTicker();
		void this.send(session.id, { client_id: clientId, plan_item_id: item.id, ...values });
		return true;
	}

	skip(item: PlanItemRead): void {
		if (!this.skipped.includes(item.id)) this.skipped = [...this.skipped, item.id];
		if (openSession.rest?.planItemId === item.id) openSession.skip();
	}

	unskip(item: PlanItemRead): void {
		this.skipped = this.skipped.filter((id) => id !== item.id);
	}

	private async send(sessionId: number, body: q.QueuedSet['body']): Promise<void> {
		// One request per set at a time (a retry timer and the `online` event can overlap).
		if (this.inFlight.has(body.client_id)) return;
		this.inFlight.add(body.client_id);
		try {
			const saved = await api.logSet(sessionId, body);
			this.sets = confirmSet(this.sets, saved);
			this.queue = q.remove(this.queue, body.client_id);
			this.persist();
		} catch (err) {
			const synced = this.sets.some((s) => s.clientId === body.client_id && s.status === 'synced');
			if (synced) {
				// a late failure of an older attempt: the set is on the server already
				this.queue = q.remove(this.queue, body.client_id);
				this.persist();
			} else if (q.retryable(err)) {
				this.queue = q.failed(
					q.enqueue(this.queue, sessionId, body, Date.now()),
					body.client_id,
					Date.now()
				);
				this.persist();
				this.scheduleRetry();
			} else {
				this.sets = removeSet(this.sets, body.client_id); // refused: don't pretend
				this.queue = q.remove(this.queue, body.client_id);
				this.persist();
				this.fail(err);
			}
		} finally {
			this.inFlight.delete(body.client_id);
		}
	}

	/** Retry queued sets (due ones, or all when `force`, e.g. back online). */
	async flush(force = false): Promise<void> {
		for (const entry of q.due(this.queue, Date.now(), force)) {
			await this.send(entry.sessionId, entry.body);
		}
		// edits / deletes after the sets they change
		const now = Date.now();
		for (const change of this.changes.filter((c) => force || c.nextAt <= now)) {
			await this.sendChange(change);
		}
	}

	private scheduleRetry(): void {
		if (this.retryTimer) clearTimeout(this.retryTimer);
		const next = Math.min(...[...this.queue, ...this.changes].map((e) => e.nextAt));
		if (!Number.isFinite(next)) return;
		this.retryTimer = setTimeout(() => void this.flush(), Math.max(500, next - Date.now()));
	}

	private persist(): void {
		q.save(storage(), this.queue);
		q.saveChanges(storage(), this.changes);
	}

	async undoLast(): Promise<void> {
		const u = this.undo;
		this.undo = null;
		if (u) await this.remove(u.clientId);
	}

	async remove(clientId: string): Promise<void> {
		const set = this.sets.find((s) => s.clientId === clientId);
		if (!set || !this.session) return;
		this.sets = removeSet(this.sets, clientId);
		if (this.rest && this.rest.planItemId === set.planItemId) openSession.skip();
		if (set.id === null && this.queue.some((e) => e.body.client_id === clientId)) {
			this.queue = q.remove(this.queue, clientId); // never reached the server
			this.persist();
			return;
		}
		const change = { sessionId: this.session.id, clientId, kind: 'delete' as const, values: {} };
		if (this.inFlight.has(clientId))
			this.later(change); // its POST is still on the way
		else await this.sendChange(change);
	}

	async edit(clientId: string, values: Partial<SetValues>): Promise<void> {
		const set = this.sets.find((s) => s.clientId === clientId);
		if (!set || !this.session) return;
		this.sets = editSet(this.sets, clientId, values);
		if (set.id === null && this.queue.some((e) => e.body.client_id === clientId)) {
			this.queue = this.queue.map((e) =>
				e.body.client_id === clientId ? { ...e, body: { ...e.body, ...values } } : e
			);
			this.persist();
			return;
		}
		const change = { sessionId: this.session.id, clientId, kind: 'edit' as const, values };
		if (this.inFlight.has(clientId)) return this.later(change);
		const ok = await this.sendChange(change);
		if (!ok) this.sets = editSet(this.sets, clientId, set); // refused: back to the server's
	}

	/** Queue a change to send after the set's own request (retried with the queue). */
	private later(change: Pick<q.QueuedChange, 'sessionId' | 'clientId' | 'kind' | 'values'>): void {
		this.changes = q.enqueueChange(this.changes, change, Date.now() + 1000);
		this.persist();
		this.scheduleRetry();
	}

	/** TASK-017: an edit or delete by client id; network trouble queues it (retried later).
	 * Returns false when the server refused it. */
	private async sendChange(
		change: Pick<q.QueuedChange, 'sessionId' | 'clientId' | 'kind' | 'values'>
	): Promise<boolean> {
		try {
			if (change.kind === 'delete') await api.deleteSetByClient(change.sessionId, change.clientId);
			else {
				const saved = await api.editSetByClient(change.sessionId, change.clientId, change.values);
				this.sets = confirmSet(this.sets, saved);
			}
			this.changes = this.changes.filter((c) => c.clientId !== change.clientId);
			this.persist();
			return true;
		} catch (err) {
			if (q.retryable(err)) {
				this.changes = q.changeFailed(
					q.enqueueChange(this.changes, change, Date.now()),
					change.clientId,
					Date.now()
				);
				this.persist();
				this.scheduleRetry();
				return true; // kept here, sent later
			}
			this.changes = this.changes.filter((c) => c.clientId !== change.clientId);
			this.persist();
			this.fail(err);
			return false;
		}
	}

	// --- rest timer (TASK-017: the app-wide store) ---------------------------------------------

	/** The rest after a set of this item: the user's choice, else the profile setting. */
	restFor(item: Pick<PlanItemRead, 'exercise_id' | 'rest_sec'>): number {
		return effectiveRest(item.rest_sec, this.rests[item.exercise_id], this.restMode);
	}

	/** Tap on the rest chip: 60 / 75 / 90 / 120 s (and the planned value), remembered per
	 * exercise on the server. Display and timer only: the plan never changes. */
	async cycleRest(item: Pick<PlanItemRead, 'exercise_id' | 'rest_sec'>): Promise<void> {
		const next = cycleRest(item.rest_sec, this.restFor(item), this.restMode);
		const before = this.rests;
		const rests = { ...this.rests };
		if (next.choice === null) delete rests[item.exercise_id];
		else rests[item.exercise_id] = next.choice;
		this.rests = rests;
		try {
			this.rests = await api.setRest(item.exercise_id, next.choice);
		} catch (err) {
			if (!q.retryable(err)) {
				this.rests = before;
				this.fail(err);
			} // offline: the choice holds for now and is not saved
		}
	}

	skipRest(): void {
		openSession.skip();
	}

	moreRest(seconds = 15): void {
		openSession.change(seconds);
	}

	private startTicker(): void {
		this.now = Date.now();
		if (this.ticker) return;
		this.ticker = setInterval(() => this.tick(), 250);
	}

	private stopTicker(): void {
		if (this.ticker) clearInterval(this.ticker);
		this.ticker = null;
	}

	private tick(): void {
		this.now = Date.now();
		if (this.undo && this.now > this.undo.until) this.undo = null;
		if (!this.undo) this.stopTicker();
	}
}
