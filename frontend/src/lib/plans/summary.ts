// TASK-022: the Plan sheet's summary line (footer) and main button. It reads the whole form,
// so it reflects every tab, opened or not.

import type { GoalRead, MobilityOnlyPreview } from '../api/types.js';
import { label, message } from '../i18n.js';
import { m } from '../paraglide/messages.js';
import { sortDays } from './form.js';
import type { SheetForm } from './sheet.js';

export interface Summary {
	title: string;
	line: string;
}

const days = (list: SheetForm['days']) =>
	sortDays(list)
		.map((d) => label('weekday', d))
		.join(', ');

const WEEK: SheetForm['days'] = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];

/** The weekday of an ISO date ("2026-12-15" → "tue"). */
export function weekdayOf(iso: string): SheetForm['days'][number] {
	const [y, mo, d] = iso.split('-').map(Number);
	return WEEK[(new Date(Date.UTC(y, mo - 1, d)).getUTCDay() + 6) % 7];
}

function goalName(goal: GoalRead | undefined): string {
	return goal ? message(goal.label_key.replaceAll('.', '_')) : '';
}

/** "Mobility off" / "Mobility on · 2 rest days × 10 min" (the strength plan's mobility). */
export function mobilityText(form: SheetForm): string {
	if (!form.mobilityOn) return m.summary_mobility_off();
	const min = String(form.mobilityRestMin);
	const rest = form.mobilityRestDays;
	const parts = [m.summary_mobility_on()];
	if (rest === null) parts.push(m.summary_rest_auto({ min }));
	else if (rest.length === 1) parts.push(m.summary_rest_day_one({ min }));
	else if (rest.length) parts.push(m.summary_rest_days({ n: String(rest.length), min }));
	else parts.push(m.summary_rest_none());
	if (!form.mobilityInSessions && rest?.length !== 0) parts.push(m.summary_part_off());
	return parts.join(' · ');
}

/** "Mobility only": the sessions it adds, and what it replaces on a planned week. */
function mobilityOnlyText(form: SheetForm, preview: MobilityOnlyPreview | null): string {
	const min = String(form.mobilityRestMin);
	const n = preview ? preview.adds.length : form.mobilityDays.length;
	if (preview && n === 0) return m.summary_no_free_days();
	const parts: string[] = [
		n === 1
			? m.summary_mobility_session_one({ min })
			: m.summary_mobility_sessions({ n: String(n), min })
	];
	parts.push(days(preview ? preview.adds.map(weekdayOf) : form.mobilityDays));
	if (preview?.replaces === 1) parts.push(m.summary_replaces_one());
	else if (preview?.replaces) parts.push(m.summary_replaces({ n: String(preview.replaces) }));
	if (preview?.planned) parts.push(m.summary_added_to_plan());
	return parts.join(' · ');
}

/** Sessions that plan this much shorter than the chosen length say "about N min". */
export const ABOUT_GAP = 5;

export function summaryOf(
	form: SheetForm,
	goal: GoalRead | undefined,
	mode: 'plan' | 'change' = 'plan',
	preview: MobilityOnlyPreview | null = null,
	about: number | null = null,
	setup: string | null = null
): Summary {
	if (mode === 'plan' && form.length === 'mobility') {
		return {
			title: `${m.sheet_length_mobility()} · ${m.sheet_length_week()}`,
			line: mobilityOnlyText(form, preview)
		};
	}
	const lengthText =
		mode === 'change'
			? m.summary_change()
			: form.length === 'block'
				? m.sheet_length_block()
				: m.sheet_length_week();
	const params = { sessions: String(form.sessions), min: String(form.minutes) };
	// TASK-022: a goal that stays shorter (back after a break) says how long it really is
	const frame =
		about !== null && about <= form.minutes - ABOUT_GAP
			? m.summary_frame_about({ ...params, about: String(about) })
			: m.summary_frame(params);
	return {
		title: [goalName(goal), lengthText].filter(Boolean).join(' · '),
		line: [frame, days(form.days), mobilityText(form), setup].filter(Boolean).join(' · ')
	};
}

/** The main button: "Plan this week", "Plan 4 weeks", "Plan mobility" (or "Save"). */
export function buttonLabel(form: SheetForm, mode: 'plan' | 'change' = 'plan'): string {
	if (mode === 'change') return m.sheet_save_change();
	if (form.length === 'mobility') return m.sheet_plan_mobility();
	return form.length === 'block' ? m.sheet_plan_block() : m.sheet_plan_week();
}
