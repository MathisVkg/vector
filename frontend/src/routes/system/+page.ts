import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

// The system page (admins only, see +layout.ts): system info on the left; invites, users,
// pattern coverage and the goal tester on the right (TASK-014).
export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:admin');
	const [health, rules, catalogue, invites, users, goals, rulesContent, jobs, system, email] =
		await Promise.all([
			attempt(api.health(fetch)),
			attempt(api.rules(fetch)),
			attempt(api.catalogue(fetch)),
			attempt(api.invites(fetch)),
			attempt(api.users(fetch)),
			attempt(api.goals(fetch)),
			attempt(api.rulesContent(fetch)),
			attempt(api.jobs(10, fetch)),
			attempt(api.system(fetch)),
			attempt(api.emailStatus(fetch))
		]);
	// Not awaited: the page never waits on the assistant (TASK-018: answered from memory anyway).
	const llm = attempt(api.llmStatus(fetch));
	const llmCalls = attempt(api.llmCalls(20, fetch));
	return {
		health,
		system,
		rules,
		catalogue,
		llm,
		llmCalls,
		invites,
		users,
		email,
		goals: goals.ok ? goals.data : null,
		rulesContent: rulesContent.ok ? rulesContent.data : null,
		goalTestJob: jobs.ok ? (jobs.data.find((j) => j.kind === 'goal_test') ?? null) : null
	};
};
