import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => {
	const [health, rules, catalogue] = await Promise.all([
		attempt(api.health(fetch)),
		attempt(api.rules(fetch)),
		attempt(api.catalogue(fetch))
	]);
	return { health, rules, catalogue };
};
