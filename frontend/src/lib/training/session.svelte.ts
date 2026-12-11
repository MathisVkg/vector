// TASK-017: the open session and its rest timer for the whole app (not only Today). It holds the
// rest's end time, never a countdown, and is kept in localStorage, so another page, a reload or a
// closed tab shows the right time left. Rules (phases, −15 / +15) live in `logic.ts`.

import {
	type RestTimer,
	OPEN_SESSION_KEY,
	changeRest,
	holdSwitched,
	parseOpenSession,
	remaining,
	restPhase,
	startRest,
	type OpenSession,
	type RestPhase
} from './logic.js';

function storage(): Storage | null {
	try {
		return typeof localStorage === 'undefined' ? null : localStorage;
	} catch {
		return null;
	}
}

class SessionStore {
	open = $state<OpenSession | null>(null);
	now = $state(Date.now());
	private ticker: ReturnType<typeof setInterval> | null = null;
	private buzzed: number | null = null; // the rest end already signalled
	private switched: number | null = null; // TASK-021: the hold's "Switch sides" signalled
	/** TASK-021: Today's controller logs the round when a hold ends (none elsewhere: the hold
	 * stays stored and Today logs it when it opens). */
	onHoldEnd: ((planItemId: number) => void) | null = null;

	constructor() {
		this.open = parseOpenSession(storage()?.getItem(OPEN_SESSION_KEY) ?? null);
		if (typeof window !== 'undefined') {
			document.addEventListener('visibilitychange', () => (this.now = Date.now()));
			// another tab of the app changed it
			window.addEventListener('storage', (e) => {
				if (e.key === OPEN_SESSION_KEY) {
					this.open = parseOpenSession(e.newValue);
					this.startTicker();
				}
			});
		}
		this.startTicker();
	}

	get rest() {
		return this.open?.rest ?? null;
	}

	get phase(): RestPhase {
		return restPhase(this.rest, this.now);
	}

	get left(): number {
		return remaining(this.rest, this.now);
	}

	/** A session is in progress (from the server: Today, or the layout's check). */
	begin(id: number, planSessionId: number | null): void {
		if (this.open?.id === id) return;
		this.save({ id, planSessionId, rest: null });
	}

	/** The session ended (finished, stopped, or no longer in progress on the server). */
	end(): void {
		this.save(null);
	}

	startRest(planItemId: number, seconds: number): void {
		if (!this.open || seconds <= 0) return;
		this.save({ ...this.open, rest: startRest(planItemId, seconds, Date.now()) });
	}

	change(seconds: number): void {
		if (!this.open?.rest) return;
		this.save({ ...this.open, rest: changeRest(this.open.rest, seconds, Date.now()) });
	}

	skip(): void {
		if (this.open) this.save({ ...this.open, rest: null });
	}

	/** TASK-021: a mobility hold on the same timer (one timer at a time). */
	startHold(timer: RestTimer): void {
		if (!this.open || timer.total <= 0) return;
		this.save({ ...this.open, rest: timer });
	}

	get switchSides(): boolean {
		return holdSwitched(this.rest, this.now);
	}

	private save(next: OpenSession | null): void {
		this.open = next;
		this.now = Date.now();
		const s = storage();
		try {
			if (next) s?.setItem(OPEN_SESSION_KEY, JSON.stringify(next));
			else s?.removeItem(OPEN_SESSION_KEY);
		} catch {
			// storage full or blocked: the timer still works in this tab
		}
		this.startTicker();
	}

	private startTicker(): void {
		if (typeof window === 'undefined' || this.ticker || !this.rest) return;
		this.ticker = setInterval(() => this.tick(), 250);
	}

	private buzz(pattern: number | number[]): void {
		if (document.visibilityState !== 'visible') return;
		try {
			navigator.vibrate?.(pattern);
		} catch {
			// not allowed: the visual cue is enough
		}
	}

	private tick(): void {
		this.now = Date.now();
		const rest = this.rest;
		if (rest?.kind === 'hold') {
			if (this.switchSides && this.switched !== rest.endsAt) {
				this.switched = rest.endsAt;
				this.buzz([120, 80, 120]); // "Switch sides"
			}
			if (this.now >= rest.endsAt && this.onHoldEnd) {
				if (this.buzzed !== rest.endsAt) this.buzz(200);
				this.buzzed = rest.endsAt;
				const id = rest.planItemId;
				this.skip(); // the timer is free again
				this.onHoldEnd(id); // the round is logged
			}
			if (!this.rest && this.ticker) {
				clearInterval(this.ticker);
				this.ticker = null;
			}
			return;
		}
		if (rest && this.phase === 'done' && this.buzzed !== rest.endsAt) {
			this.buzzed = rest.endsAt;
			// a short vibration where supported, only when the page is visible; no sound
			if (document.visibilityState === 'visible') {
				try {
					navigator.vibrate?.(200);
				} catch {
					// not allowed: the visual cue is enough
				}
			}
		}
		if (rest && this.phase === 'none') this.skip(); // "Rest done" shown, now hidden
		if (!this.rest && this.ticker) {
			clearInterval(this.ticker);
			this.ticker = null;
		}
	}
}

export const openSession = new SessionStore();
