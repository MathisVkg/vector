// Plan deletion confirmation and the climbing-mode suggestion (pure).

import type { Activity } from '../api/types.js';

export interface DeleteInfo {
	sessions: number;
	sets: number;
	/** Message key + params for the red button: "Delete plan" / "Delete plan and 24 logged sets". */
	button: { key: 'plan_delete' | 'plan_delete_with_sets' | 'plan_delete_with_set'; n: string };
	/** The notice in the sheet when logs would be deleted too (null without logs). */
	notice: {
		key: 'plan_delete_logs' | 'plan_delete_logs_one';
		sessions: string;
		sets: string;
	} | null;
	/** The API needs `?confirm=true` when the plan has logs. */
	confirm: boolean;
}

export function deleteInfo(plan: { logged_sessions?: number; logged_sets?: number }): DeleteInfo {
	const sessions = plan.logged_sessions ?? 0;
	const sets = plan.logged_sets ?? 0;
	const button: DeleteInfo['button'] =
		sets === 0
			? { key: 'plan_delete', n: '0' }
			: { key: sets === 1 ? 'plan_delete_with_set' : 'plan_delete_with_sets', n: String(sets) };
	return {
		sessions,
		sets,
		button,
		notice:
			sessions > 0
				? {
						key: sessions === 1 ? 'plan_delete_logs_one' : 'plan_delete_logs',
						sessions: String(sessions),
						sets: String(sets)
					}
				: null,
		confirm: sessions > 0
	};
}

/** recovery.yaml climbing_suggestion: ≥ 2 climbing days in the last 14 days while in
 * general_fitness → suggest climbing_complement (never automatic). */
export const CLIMBING_SUGGESTION = { minDays: 2, windowDays: 14 };

export function suggestClimbingMode(
	mode: string | null,
	activities: Pick<Activity, 'date' | 'sport'>[],
	today: string,
	rule = CLIMBING_SUGGESTION
): boolean {
	if (mode !== 'general_fitness') return false;
	const [y, mo, d] = today.split('-').map(Number);
	const start = new Date(y, mo - 1, d - (rule.windowDays - 1));
	const from = `${start.getFullYear()}-${String(start.getMonth() + 1).padStart(2, '0')}-${String(start.getDate()).padStart(2, '0')}`;
	const days = new Set(
		activities
			.filter((a) => a.sport === 'climbing' && a.date >= from && a.date <= today)
			.map((a) => a.date)
	);
	return days.size >= rule.minDays;
}

/** TASK-015: deleting a block deletes its draft weeks; an active or logged week is kept as a
 * single week (the API needs `?confirm=true` then). */
export interface BlockDeleteInfo {
	drafts: number;
	kept: number;
	confirm: boolean;
}

export function blockDeleteInfo(block: { plans: unknown[]; kept_weeks?: number }): BlockDeleteInfo {
	const kept = block.kept_weeks ?? 0;
	return { drafts: Math.max(block.plans.length - kept, 0), kept, confirm: kept > 0 };
}
