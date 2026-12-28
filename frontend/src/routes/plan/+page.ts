import { api, attempt } from '#lib/api/client.js';
import { localIsoDate } from '#lib/today.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:plans');
	const from = new Date();
	from.setDate(from.getDate() - 13); // §7 climbing suggestion window: the last 14 days
	// TASK-018: no assistant status here: the Plan sheet asks for it when it opens.
	const [current, plans, me, rules, activities, summary, jobs, goals, blocks, setups] =
		await Promise.all([
			attempt(api.currentPlan(fetch)),
			attempt(api.plans({}, fetch)),
			attempt(api.me(fetch)),
			attempt(api.rulesContent(fetch)),
			attempt(api.activities({ from: localIsoDate(from), to: localIsoDate(new Date()) }, fetch)),
			attempt(api.historySummary(fetch)),
			attempt(api.jobs(5, fetch)),
			attempt(api.goals(fetch)),
			attempt(api.blocks(fetch)),
			attempt(api.setups(fetch)) // TASK-026: the sheet's setup selector
		]);
	return {
		current,
		plans,
		me,
		rules,
		goals,
		activities: activities.ok ? activities.data : [],
		lastSession: summary.ok ? summary.data.last_completed_date : null,
		// the goal tester's jobs live on the System page
		latestJob: jobs.ok ? (jobs.data.find((j) => j.kind !== 'goal_test') ?? null) : null,
		blocks: blocks.ok ? blocks.data : [],
		setups: setups.ok ? setups.data : []
	};
};
