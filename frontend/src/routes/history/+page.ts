import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:training');
	return { sessions: await attempt(api.historySessions(50, fetch)) };
};
