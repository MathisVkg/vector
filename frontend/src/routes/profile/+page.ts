import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, depends }) => {
	depends('app:profile');
	const [me, rules, limitations, catalogue] = await Promise.all([
		attempt(api.me(fetch)),
		attempt(api.rulesContent(fetch)),
		attempt(api.limitations(fetch)),
		attempt(api.catalogue(fetch))
	]);
	return { me, rules, limitations, catalogue };
};
