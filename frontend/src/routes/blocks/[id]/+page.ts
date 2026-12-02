import { error } from '@sveltejs/kit';
import { api, attempt } from '#lib/api/client.js';
import { m } from '#lib/paraglide/messages.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, depends }) => {
	depends('app:plans');
	const id = Number(params.id);
	if (!Number.isInteger(id)) error(404, m.block_not_found());
	const [block, jobs] = await Promise.all([
		attempt(api.block(id, fetch)),
		attempt(api.jobs(1, fetch))
	]);
	if (!block.ok && block.error.status === 404) error(404, m.block_not_found());
	return { id, block, latestJob: jobs.ok && jobs.data.length ? jobs.data[0] : null };
};
