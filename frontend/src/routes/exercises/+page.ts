import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

// The whole list (about 150 items) is fetched once and filtered in the browser, so changing a
// filter only rewrites the URL query and never waits for the network.
export const load: PageLoad = async ({ fetch }) => {
	const [exercises, catalogue, active] = await Promise.all([
		attempt(api.exercises(fetch)),
		attempt(api.catalogue(fetch)),
		attempt(api.activeCapabilities(fetch))
	]);
	// No setup yet (404) just means the "My active setup" preset is not available.
	const caps = active.ok ? active.data : null;
	return { exercises, catalogue, caps };
};
