import { error } from '@sveltejs/kit';
import { api, attempt } from '#lib/api/client.js';
import { m } from '#lib/paraglide/messages.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, depends }) => {
	depends('app:setups');
	const id = Number(params.id);
	if (!Number.isInteger(id)) error(404, m.setups_not_found());
	const [setup, capabilities, catalogue, exercises] = await Promise.all([
		attempt(api.setup(id, fetch)),
		attempt(api.capabilities(id, fetch)),
		attempt(api.catalogue(fetch)),
		attempt(api.exercises(fetch)) // for "N exercises possible with this setup"
	]);
	if (!setup.ok && setup.error.status === 404) error(404, m.setups_not_found());
	return { id, setup, capabilities, catalogue, exercises };
};
