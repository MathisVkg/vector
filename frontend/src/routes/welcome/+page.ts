import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

// TASK-023: the first-login steps (new users only, see onboardingRedirect in #lib/auth.ts)
export const load: PageLoad = async ({ fetch, depends, url }) => {
	depends('app:setups');
	const [rules, setups] = await Promise.all([
		attempt(api.rulesContent(fetch)),
		attempt(api.setups(fetch))
	]);
	const step = Number(url.searchParams.get('step') ?? '1');
	return { rules, setups, step: step >= 1 && step <= 3 ? step : 1 };
};
