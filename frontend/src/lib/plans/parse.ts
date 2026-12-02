// "Describe your week" -> pre-fill the generate form (pure). The user still presses Generate.

import type { ParseNote, ParsedOptions } from '../api/types.js';

/** Notes whose text depends on a count, and the parameter holding it. */
const PLURAL_PARAM: Record<string, string> = {
	sessions_range: 'value',
	minutes_range: 'value',
	days_count: 'count'
};

/** Message key suffix for a note: `<code>_one` when its count is 1 ("1 session a week…"). */
export function noteKey(note: ParseNote): string {
	const param = PLURAL_PARAM[note.code];
	return param && note.params[param] === '1' ? `${note.code}_one` : note.code;
}
import { layoutDays, sortDays, type GenerateForm } from './form.js';

export type FormField = 'sessions' | 'minutes' | 'goalMode' | 'days' | 'daysSince';

export interface Prefill {
	form: GenerateForm;
	/** Fields whose value changed (highlighted in the form). */
	changed: FormField[];
}

function sameDays(a: string[], b: string[]): boolean {
	return a.length === b.length && [...a].sort().join() === [...b].sort().join();
}

/**
 * Apply the parsed options to a copy of the form. Only filled-in options are applied; a new
 * session count without days resets the days to the layout's example days (like the select does).
 */
export function applyParsed(
	form: GenerateForm,
	options: ParsedOptions,
	layouts: Record<string, { example_days: string[] }>
): Prefill {
	const next: GenerateForm = { ...form, days: [...form.days] };
	if (options.sessions_per_week !== null) {
		next.sessions = options.sessions_per_week;
		if (options.days === null && options.sessions_per_week !== form.sessions) {
			next.days = layoutDays(layouts, options.sessions_per_week);
		}
	}
	if (options.days !== null) next.days = sortDays(options.days);
	if (options.max_session_min !== null) next.minutes = options.max_session_min;
	if (options.goal_mode !== null) next.goalMode = options.goal_mode;
	if (options.days_since_last_session !== null) {
		next.unknownBreak = false;
		next.daysSince = String(options.days_since_last_session);
	}
	const changed: FormField[] = [];
	if (next.sessions !== form.sessions) changed.push('sessions');
	if (next.minutes !== form.minutes) changed.push('minutes');
	if (next.goalMode !== form.goalMode) changed.push('goalMode');
	if (!sameDays(next.days, form.days)) changed.push('days');
	if (next.unknownBreak !== form.unknownBreak || next.daysSince !== form.daysSince) {
		changed.push('daysSince');
	}
	return { form: next, changed };
}
