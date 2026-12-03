import { redirect } from '@sveltejs/kit';
import type { LayoutLoad } from './$types';

// TASK-014: System (and its rules page) is for admins only; everyone else goes to Profile.
export const load: LayoutLoad = async ({ parent }) => {
	const { me } = await parent();
	if (!me?.is_superuser) redirect(307, '/profile');
	return {};
};
