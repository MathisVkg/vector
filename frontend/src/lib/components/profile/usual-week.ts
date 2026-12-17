// TASK-024: Profile → Training → Usual week: the Plan sheet's choices (2 / 3 / 4 sessions,
// 30 / 45 / 60 / 75 min) with the same goal caps and clamps (TASK-022b).
import type { GoalRead } from '../../api/types.js';
import { fitLength, maxSessions, maxMinutes, nearestMinutes } from '../../plans/sheet.js';

type Inputs = Parameters<typeof maxMinutes>[0];

/** The stored values as the controls show them: the goal's session cap, a length that is an
 * option (50 → 45), then the length the count allows (4 × 75 → 60). */
export function usualWeek(
	goal: GoalRead | undefined,
	inputs: Inputs & { sessions_per_week?: { min: number; max: number } },
	sessions: number,
	minutes: number
): { sessions: number; minutes: number } {
	let n = sessions;
	const most = maxSessions(goal);
	if (most !== null && n > most) n = most;
	if (inputs.sessions_per_week) {
		n = Math.min(Math.max(n, inputs.sessions_per_week.min), inputs.sessions_per_week.max);
	}
	const fit = fitLength(nearestMinutes(minutes), goal, inputs, n);
	return { sessions: n, minutes: fit.minutes };
}
