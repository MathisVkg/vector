import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, parent }) => {
	const { me } = await parent();
	const [health, rules, catalogue] = await Promise.all([
		attempt(api.health(fetch)),
		attempt(api.rules(fetch)),
		attempt(api.catalogue(fetch))
	]);
	// Not awaited: probing the model server can take up to 3 s; the card fills in when ready.
	const llm = attempt(api.llmStatus(fetch));
	const llmCalls = me?.is_superuser ? attempt(api.llmCalls(20, fetch)) : null;
	return { health, rules, catalogue, llm, llmCalls };
};
