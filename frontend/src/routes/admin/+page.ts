import { error } from '@sveltejs/kit';
import { api, attempt } from '#lib/api/client.js';
import { m } from '#lib/paraglide/messages.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, parent, depends }) => {
	depends('app:admin');
	const { me } = await parent();
	if (!me?.is_superuser) error(403, m.admin_only());
	const [invites, users] = await Promise.all([
		attempt(api.invites(fetch)),
		attempt(api.users(fetch))
	]);
	return { invites, users };
};
