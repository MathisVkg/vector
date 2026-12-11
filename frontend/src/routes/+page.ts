import { api, attempt } from '#lib/api/client.js';
import type { SessionRead } from '#lib/api/types.js';
import { localIsoDate } from '#lib/today.js';
import type { PageLoad } from './$types';

// Today: the active plan of the current week (404 = no active plan), the session in progress
// (resume after a reload), the last loads (prefill) and this week's activity days.
export const load: PageLoad = async ({ fetch, depends, parent }) => {
	depends('app:plans');
	depends('app:training');
	const today = new Date();
	const monday = new Date(today);
	monday.setDate(today.getDate() - ((today.getDay() + 6) % 7));
	const sunday = new Date(monday);
	sunday.setDate(monday.getDate() + 6);
	const [current, session, summary, activities, { me }, jobs, drafts, rests, mobility] =
		await Promise.all([
			attempt(api.currentPlan(fetch)),
			api.currentSession(fetch).catch(() => null as SessionRead | null),
			attempt(api.historySummary(fetch)),
			attempt(api.activities({ from: localIsoDate(monday), to: localIsoDate(sunday) }, fetch)),
			parent(),
			attempt(api.jobs(1, fetch)),
			// TASK-016: no active plan but a draft of this week → "Your week is ready · Activate"
			attempt(api.plans({ status: 'draft', week: localIsoDate(monday) }, fetch)),
			attempt(api.rests(fetch)), // TASK-017: the rest chosen per exercise
			attempt(api.mobility(fetch)) // TASK-021: the checks reminder
		]);
	return {
		current,
		session,
		lastLoads: summary.ok ? summary.data.last_loads : {},
		activities: activities.ok ? activities.data : [],
		consent: Boolean(me?.profile.health_consent_at),
		rests: rests.ok ? rests.data : {},
		restMode: me?.profile.rest_mode ?? 'planned',
		mobility: mobility.ok ? mobility.data : null,
		readyWeek: drafts.ok
			? ([...drafts.data].sort(
					(a, b) => Number(b.block_id != null) - Number(a.block_id != null) || b.id - a.id
				)[0] ?? null)
			: null,
		planning: jobs.ok && jobs.data.length > 0 && ['queued', 'running'].includes(jobs.data[0].status)
	};
};
