import { error } from '@sveltejs/kit';
import { api, attempt } from '#lib/api/client.js';
import { m } from '#lib/paraglide/messages.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, depends }) => {
	depends('app:plans');
	const id = Number(params.id);
	if (!Number.isInteger(id)) error(404, m.plan_not_found());
	const plan = await attempt(api.plan(id, fetch));
	if (!plan.ok && plan.error.status === 404) error(404, m.plan_not_found());
	return { plan };
};
