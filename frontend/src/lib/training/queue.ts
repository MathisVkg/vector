// Offline queue for logged sets (pure, storage injected). A set whose request failed because of
// the network is kept in localStorage and retried with backoff and on `online` events. The
// server's idempotency (`client_id`) makes a retry safe: a set is never logged twice.

import type { SetCreate } from '../api/types.js';

export const QUEUE_KEY = 'vector.pendingSets';

export interface QueuedSet {
	sessionId: number;
	body: SetCreate;
	attempts: number;
	nextAt: number; // epoch ms of the next retry
}

export interface KeyValue {
	getItem(key: string): string | null;
	setItem(key: string, value: string): void;
}

export function load(storage: KeyValue | null): QueuedSet[] {
	if (!storage) return [];
	try {
		const raw: unknown = JSON.parse(storage.getItem(QUEUE_KEY) ?? '[]');
		return Array.isArray(raw) ? (raw as QueuedSet[]) : [];
	} catch {
		return [];
	}
}

export function save(storage: KeyValue | null, queue: QueuedSet[]): void {
	storage?.setItem(QUEUE_KEY, JSON.stringify(queue));
}

/** Add (or keep) a set: one entry per client id. */
export function enqueue(
	queue: QueuedSet[],
	sessionId: number,
	body: SetCreate,
	now: number
): QueuedSet[] {
	if (queue.some((q) => q.body.client_id === body.client_id)) return queue;
	return [...queue, { sessionId, body, attempts: 0, nextAt: now }];
}

export function remove(queue: QueuedSet[], clientId: string): QueuedSet[] {
	return queue.filter((q) => q.body.client_id !== clientId);
}

/** 2 s, 4 s, 8 s … capped at 60 s. */
export function backoff(attempts: number): number {
	return Math.min(60_000, 2000 * 2 ** Math.max(0, attempts - 1));
}

export function failed(queue: QueuedSet[], clientId: string, now: number): QueuedSet[] {
	return queue.map((q) =>
		q.body.client_id === clientId
			? { ...q, attempts: q.attempts + 1, nextAt: now + backoff(q.attempts + 1) }
			: q
	);
}

/** Entries due now (all of them when `force`, e.g. on the `online` event). */
export function due(queue: QueuedSet[], now: number, force = false): QueuedSet[] {
	return queue.filter((q) => force || q.nextAt <= now);
}

/** Network trouble or an expired Access session (retry later) vs. a real refusal (drop it). */
export function retryable(err: unknown): boolean {
	const e = err as { kind?: string; status?: number | null };
	// TASK-020: `access` = Cloudflare's login answered instead of vector: keep it, retry later
	return (
		e?.kind === 'network' || e?.kind === 'access' || (e?.kind === 'http' && (e.status ?? 0) >= 500)
	);
}

/** A client id for a new set (unique per device and set). */
export function newClientId(now: number, random: () => number = Math.random): string {
	return `${now.toString(36)}-${Math.floor(random() * 1e9).toString(36)}`;
}

// --- TASK-017: edits and deletes of logged sets -------------------------------------------------
// Keyed by the set's client id (the server may not know its id yet), so a replay is safe: an
// edit sets the same values again and deleting a set that is gone is a no-op.

export const CHANGES_KEY = 'vector.pendingSetChanges';

export interface QueuedChange {
	sessionId: number;
	clientId: string;
	kind: 'edit' | 'delete';
	values: Partial<SetCreate>;
	attempts: number;
	nextAt: number;
}

export function loadChanges(storage: KeyValue | null): QueuedChange[] {
	if (!storage) return [];
	try {
		const raw: unknown = JSON.parse(storage.getItem(CHANGES_KEY) ?? '[]');
		return Array.isArray(raw) ? (raw as QueuedChange[]) : [];
	} catch {
		return [];
	}
}

export function saveChanges(storage: KeyValue | null, changes: QueuedChange[]): void {
	storage?.setItem(CHANGES_KEY, JSON.stringify(changes));
}

/** One entry per set: a later edit merges its values, a delete replaces any edit. */
export function enqueueChange(
	changes: QueuedChange[],
	change: Pick<QueuedChange, 'sessionId' | 'clientId' | 'kind' | 'values'>,
	now: number
): QueuedChange[] {
	const old = changes.find((c) => c.clientId === change.clientId);
	const rest = changes.filter((c) => c.clientId !== change.clientId);
	if (old?.kind === 'delete') return changes; // gone already
	const values = change.kind === 'edit' ? { ...(old?.values ?? {}), ...change.values } : {};
	return [...rest, { ...change, values, attempts: 0, nextAt: now }];
}

export function changeFailed(
	changes: QueuedChange[],
	clientId: string,
	now: number
): QueuedChange[] {
	return changes.map((c) =>
		c.clientId === clientId
			? { ...c, attempts: c.attempts + 1, nextAt: now + backoff(c.attempts + 1) }
			: c
	);
}
