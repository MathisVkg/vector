// TASK-026: the setups are Profile → Setups now; the old address (bookmarks) leads there. A user
// still in the first-login steps goes back to step 2, which lists the setups. The editor stays
// at /setups/<id>.
import { redirect } from '@sveltejs/kit';
import { movedTo } from '#lib/nav.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ url, parent }) => {
	const { me } = await parent();
	if (me && !me.profile.onboarding_done) redirect(307, '/welcome?step=2');
	redirect(307, movedTo(url.pathname) ?? '/profile?section=setups');
};
