// TASK-017: activating a plan when another plan of its week is active asks first ("Replace this
// week's active plan?"); the old plan goes back to draft, or to Ended when it has logs.

import { ApiError, api } from '../api/client.js';
import type { PlanRead } from '../api/types.js';
import { errorCode, errorMessage } from '../api/errors.js';
import { m } from '../paraglide/messages.js';

/** The backend answered "another plan of this week is active". */
export function needsReplace(err: unknown): boolean {
	return err instanceof ApiError && errorCode(err.detail) === 'ACTIVE_PLAN_EXISTS';
}

export class Activation {
	busy = $state(false);
	error = $state<string | null>(null);
	/** The plan waiting for "Replace" (the prompt is open). */
	pending = $state<number | null>(null);
	/** TASK-022: a one-line notice after activation (a mobility-only week was replaced). */
	notice = $state<string | null>(null);

	constructor(private readonly done: (plan: PlanRead) => void | Promise<void>) {}

	async run(planId: number, replace = false): Promise<void> {
		this.busy = true;
		this.error = null;
		this.notice = null;
		try {
			const plan = await api.activatePlan(planId, replace);
			this.pending = null;
			if (plan.replaced_mobility_only) this.notice = m.plan_mobility_week_replaced();
			await this.done(plan);
		} catch (err) {
			if (!replace && needsReplace(err)) this.pending = planId;
			else {
				this.pending = null;
				this.error = errorMessage(err);
			}
		} finally {
			this.busy = false;
		}
	}

	replace(): Promise<void> {
		return this.pending === null ? Promise.resolve() : this.run(this.pending, true);
	}

	cancel(): void {
		this.pending = null;
	}
}
