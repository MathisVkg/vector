// The training session on Today: start, one-tap logging (optimistic), undo, edit / remove,
// rest timer, finish, and the offline queue. All rules live in `logic.ts` / `queue.ts`.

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
	addRest,
	addSet,
	confirmSet,
	editSet,
	fromServer,
	prefill,
	remaining,
	removeSet,
	restAfter,
	setsOf,
	startRest,
	UNDO_MS,
	type LocalSet,
	type RestTimer
} from './logic.js';
import * as q from './queue.js';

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
	rest = $state<RestTimer | null>(null);
	restDone = $state(false); // the subtle cue when the rest is over
	now = $state(Date.now());
	undo = $state<UndoInfo | null>(null);
	error = $state<string | null>(null);
	busy = $state(false);
	lastLoads: Record<string, number>;

	private lastTap: number | null = null;
	// client ids with a request on the way: bookkeeping only, nothing renders it (not reactive)
	// eslint-disable-next-line svelte/prefer-svelte-reactivity
	private inFlight = new Set<string>();
	private queue: q.QueuedSet[] = [];
	private ticker: ReturnType<typeof setInterval> | null = null;
	private retryTimer: ReturnType<typeof setTimeout> | null = null;
	private onOnline = () => void this.flush(true);
	private onVisible = () => (this.now = Date.now());

	constructor(current: SessionRead | null, lastLoads: Record<string, number> = {}) {
		this.lastLoads = { ...lastLoads };
		this.queue = q.load(storage());
		this.adopt(current);
		if (typeof window !== 'undefined') {
			window.addEventListener('online', this.onOnline);
			document.addEventListener('visibilitychange', this.onVisible);
		}
		void this.flush(true);
	}

	dispose(): void {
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
		return this.sets.filter((s) => s.status === 'pending').length;
	}

	get restLeft(): number {
		return remaining(this.rest, this.now);
	}

	private fail(err: unknown): void {
		this.error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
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
			this.rest = null;
			this.stopTicker();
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
			this.rest = null;
			this.stopTicker();
		} catch (err) {
			this.fail(err);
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
		if (restAfter(planSession, item, this.sets) && item.rest_sec > 0) {
			this.rest = startRest(item.id, item.rest_sec, now);
			this.restDone = false;
		}
		this.startTicker(); // rest countdown and the undo expiry
		void this.send(session.id, { client_id: clientId, plan_item_id: item.id, ...values });
		return true;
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
	}

	private scheduleRetry(): void {
		if (this.retryTimer) clearTimeout(this.retryTimer);
		const next = Math.min(...this.queue.map((e) => e.nextAt));
		if (!Number.isFinite(next)) return;
		this.retryTimer = setTimeout(() => void this.flush(), Math.max(500, next - Date.now()));
	}

	private persist(): void {
		q.save(storage(), this.queue);
	}

	async undoLast(): Promise<void> {
		const u = this.undo;
		this.undo = null;
		if (u) await this.remove(u.clientId);
	}

	async remove(clientId: string): Promise<void> {
		const set = this.sets.find((s) => s.clientId === clientId);
		if (!set) return;
		this.sets = removeSet(this.sets, clientId);
		if (this.rest && this.rest.planItemId === set.planItemId) this.rest = null;
		if (set.id === null) {
			this.queue = q.remove(this.queue, clientId); // never reached the server
			this.persist();
			return;
		}
		try {
			await api.deleteSet(set.id);
		} catch (err) {
			this.fail(err);
		}
	}

	async edit(clientId: string, values: Partial<SetValues>): Promise<void> {
		const set = this.sets.find((s) => s.clientId === clientId);
		if (!set) return;
		this.sets = editSet(this.sets, clientId, values);
		if (set.id === null) {
			this.queue = this.queue.map((e) =>
				e.body.client_id === clientId ? { ...e, body: { ...e.body, ...values } } : e
			);
			this.persist();
			return;
		}
		try {
			this.sets = confirmSet(this.sets, await api.editSet(set.id, values));
		} catch (err) {
			this.sets = editSet(this.sets, clientId, set); // back to what the server has
			this.fail(err);
		}
	}

	// --- rest timer ------------------------------------------------------------------------

	skipRest(): void {
		this.rest = null;
		this.restDone = false;
		this.stopTicker();
	}

	moreRest(seconds = 15): void {
		if (!this.rest) return;
		this.rest = addRest(this.rest, seconds, Date.now());
		this.restDone = false;
		this.startTicker();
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
		if (this.rest && remaining(this.rest, this.now) === 0 && !this.restDone) {
			this.restDone = true;
			try {
				navigator.vibrate?.(200); // where available; no sound by default
			} catch {
				// vibration not allowed: the visual cue is enough
			}
			setTimeout(() => {
				if (this.restDone) this.skipRest();
			}, 4000);
		}
		if (!this.rest && !this.undo) this.stopTicker();
	}
}
