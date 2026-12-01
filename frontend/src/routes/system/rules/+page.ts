import { api, attempt } from '#lib/api/client.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch }) => ({
	rules: await attempt(api.rulesContent(fetch))
});
