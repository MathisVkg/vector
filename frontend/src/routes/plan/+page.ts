import { api, attempt } from '#lib/api/client.js';
import { localIsoDate } from '#lib/today.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:plans');
	const from = new Date();
	from.setDate(from.getDate() - 13); // §7 climbing suggestion window: the last 14 days
	const [current, plans, me, rules, activities, summary] = await Promise.all([
		attempt(api.currentPlan(fetch)),
		attempt(api.plans({}, fetch)),
		attempt(api.me(fetch)),
		attempt(api.rulesContent(fetch)),
		attempt(api.activities({ from: localIsoDate(from), to: localIsoDate(new Date()) }, fetch)),
		attempt(api.historySummary(fetch))
	]);
	return {
		current,
		plans,
		me,
		rules,
		activities: activities.ok ? activities.data : [],
		lastSession: summary.ok ? summary.data.last_completed_date : null
	};
};
