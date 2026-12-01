import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:setups');
	return { setups: await attempt(api.setups(fetch)) };
};
