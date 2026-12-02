import { api, attempt } from '#lib/api/client.js';
import { localIsoDate } from '#lib/today.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:plans');
	const from = new Date();
	from.setDate(from.getDate() - 13); // §7 climbing suggestion window: the last 14 days
	const [current, plans, me, rules, activities, summary, llm, jobs] = await Promise.all([
		attempt(api.currentPlan(fetch)),
		attempt(api.plans({}, fetch)),
		attempt(api.me(fetch)),
		attempt(api.rulesContent(fetch)),
		attempt(api.activities({ from: localIsoDate(from), to: localIsoDate(new Date()) }, fetch)),
		attempt(api.historySummary(fetch)),
		attempt(api.llmStatus(fetch)),
		attempt(api.jobs(1, fetch))
	]);
	return {
		current,
		plans,
		me,
		rules,
		activities: activities.ok ? activities.data : [],
		lastSession: summary.ok ? summary.data.last_completed_date : null,
		// TASK-011: the assistant actions need the assistant on and reachable
		assistant: llm.ok && llm.data.enabled && llm.data.reachable,
		latestJob: jobs.ok && jobs.data.length ? jobs.data[0] : null
	};
};
