import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:profile');
	const [me, rules, limitations, catalogue, goals, mobility] = await Promise.all([
		attempt(api.me(fetch)),
		attempt(api.rulesContent(fetch)),
		attempt(api.limitations(fetch)),
		attempt(api.catalogue(fetch)),
		attempt(api.goals(fetch)),
		attempt(api.mobility(fetch)) // TASK-021
	]);
	return {
		me,
		rules,
		limitations,
		catalogue,
		goals: goals.ok ? goals.data : null,
		mobility: mobility.ok ? mobility.data : null
	};
};
