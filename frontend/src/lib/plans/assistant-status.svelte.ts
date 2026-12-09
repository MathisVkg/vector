// TASK-018: is the assistant usable for "Suggest"? Asked only where it is used (the Plan sheet),
// after the page has rendered: no page load waits for it. The backend answers from memory at
// once; right after a start it says `checking` until its first probe, so we ask again shortly.

import { api } from '../api/client.js';
import type { LlmStatus } from '../api/types.js';

export type AssistantState = 'checking' | 'on' | 'off';

/** The Suggest button's state from a status answer (null = not answered yet). */
export function assistantState(s: LlmStatus | null, failed = false): AssistantState {
	if (failed) return 'off';
	if (!s) return 'checking';
	if (!s.enabled) return 'off';
	if (s.checking && s.checked_at === null) return 'checking';
	return s.reachable ? 'on' : 'off';
}

export const STATUS_MAX_AGE_MS = 60_000;
export const RECHECK_MS = 1500;
const RECHECKS = 6;

export class AssistantStatus {
	state = $state<AssistantState>('checking');
	private at = 0;
	private busy = false;

	/** Ask the server unless a recent answer is known; never throws. */
	async load(now = Date.now()): Promise<void> {
		if (this.busy || (this.at && now - this.at < STATUS_MAX_AGE_MS)) return;
		this.busy = true;
		try {
			for (let i = 0; i <= RECHECKS; i++) {
				let next: AssistantState;
				try {
					next = assistantState(await api.llmStatus());
				} catch {
					next = assistantState(null, true);
				}
				this.state = next;
				if (next !== 'checking') break;
				await new Promise((r) => setTimeout(r, RECHECK_MS));
			}
			if (this.state === 'checking') this.state = 'off'; // the probe never finished
			this.at = Date.now();
		} finally {
			this.busy = false;
		}
	}
}

export const assistantStatus = new AssistantStatus();
