import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

// The whole list (150 items) is fetched once and filtered in the browser, so changing a
// filter only rewrites the URL query and never waits for the network.
export const load: PageLoad = async ({ fetch }) => {
	const [exercises, catalogue] = await Promise.all([
		attempt(api.exercises(fetch)),
		attempt(api.catalogue(fetch))
	]);
	return { exercises, catalogue };
};
