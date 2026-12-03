import { api, attempt } from '#lib/api/client.js';
import { localIsoDate } from '#lib/today.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:plans');
	const from = new Date();
	from.setDate(from.getDate() - 13); // §7 climbing suggestion window: the last 14 days
	const [current, plans, me, rules, activities, summary, llm, jobs, goals, blocks] =
		await Promise.all([
			attempt(api.currentPlan(fetch)),
			attempt(api.plans({}, fetch)),
			attempt(api.me(fetch)),
			attempt(api.rulesContent(fetch)),
			attempt(api.activities({ from: localIsoDate(from), to: localIsoDate(new Date()) }, fetch)),
			attempt(api.historySummary(fetch)),
			attempt(api.llmStatus(fetch)),
			attempt(api.jobs(5, fetch)),
			attempt(api.goals(fetch)),
			attempt(api.blocks(fetch))
		]);
	return {
		current,
		plans,
		me,
		rules,
		goals,
		activities: activities.ok ? activities.data : [],
		lastSession: summary.ok ? summary.data.last_completed_date : null,
		// TASK-014: "Suggest" needs the model on and reachable; planning never does
		assistant: llm.ok && llm.data.enabled && llm.data.reachable,
		// the goal tester's jobs live on the System page
		latestJob: jobs.ok ? (jobs.data.find((j) => j.kind !== 'goal_test') ?? null) : null,
		activeBlock: blocks.ok ? (blocks.data.find((b) => b.status === 'active') ?? null) : null
	};
};
