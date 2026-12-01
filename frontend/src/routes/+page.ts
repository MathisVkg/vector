import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

// Today: the active plan of the current week (404 = no active plan).
export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:plans');
	return { current: await attempt(api.currentPlan(fetch)) };
};
