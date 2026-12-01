import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:plans');
	const [current, plans, me, rules] = await Promise.all([
		attempt(api.currentPlan(fetch)),
		attempt(api.plans({}, fetch)),
		attempt(api.me(fetch)),
		attempt(api.rulesContent(fetch))
	]);
	return { current, plans, me, rules };
};
