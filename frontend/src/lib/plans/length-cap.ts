// TASK-024: the note of a length the session count doesn't allow (4 × 75) said how long such
// sessions really are with a fixed "about 50 min". It's now the estimate: a week at the longest
// length the rules allow for that many sessions, planned in memory (nothing stored), rounded to
// 5 min. Until it's known (or when it can't be planned), the note gives the cap instead.
import { api } from '../api/client.js';
import type { GenerateRequest, WeeklyLayout } from '../api/types.js';
import { message } from '../i18n.js';
import { layoutDays } from './form.js';
import { maxMinutes, type LengthNote } from './sheet.js';

type Inputs = Parameters<typeof maxMinutes>[0];
type Estimate = (body: GenerateRequest) => Promise<{ about_5: number }>;

const cache = new Map<string, Promise<number | null>>();

/** The request: the goal, the session count and its longest length, the usual layout, a
 * normal week. */
export function capRequest(
	goalId: string,
	sessions: number,
	inputs: Inputs,
	layouts: Record<string, WeeklyLayout>,
	setupId: number | null = null
): GenerateRequest {
	return {
		goal_id: goalId,
		sessions_per_week: sessions,
		max_session_min: maxMinutes(inputs, sessions),
		days: layoutDays(layouts, sessions),
		// a normal week (not the lighter week after a break): the note is about weekly volume
		days_since_last_session: 0,
		...(setupId === null ? {} : { setup_id: setupId }) // TASK-026: the sheet's setup
	};
}

/** "About N min" at the cap (null: the week can't be planned). Asked once per goal, count and
 * setup. */
export function aboutAtCap(
	goalId: string,
	sessions: number,
	inputs: Inputs,
	layouts: Record<string, WeeklyLayout>,
	estimate: Estimate = (b) => api.estimatePlan(b),
	setupId: number | null = null
): Promise<number | null> {
	const body = capRequest(goalId, sessions, inputs, layouts, setupId);
	const key = `${goalId}:${sessions}:${body.max_session_min}:${setupId ?? ''}`;
	let answer = cache.get(key);
	if (!answer) {
		answer = estimate(body).then(
			(e) => e.about_5,
			() => {
				cache.delete(key); // try again next time
				return null;
			}
		);
		cache.set(key, answer);
	}
	return answer;
}

export function clearCapCache(): void {
	cache.clear();
}

/** The note's text: "With 4 sessions, about 50 min covers your weekly volume." (the estimate),
 * "With 4 sessions, sessions are at most 60 min." until it's known. */
export function lengthNoteText(note: LengthNote, about: number | null): string {
	if (note.key === 'sheet_length_max_sessions') {
		return about === null
			? message('sheet_length_max_sessions_cap', note.params)
			: message(note.key, { ...note.params, about: String(about) });
	}
	return message(note.key, note.params);
}
