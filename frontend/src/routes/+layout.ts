// Single-page app: everything renders in the browser, data comes from the API at runtime.
import { redirect } from '@sveltejs/kit';
import { ApiError, api } from '#lib/api/client.js';
import type { Me } from '#lib/api/types.js';
import { authRedirect, onboardingRedirect } from '#lib/auth.js';
import type { LayoutLoad } from './$types';

export const ssr = false;
export const prerender = false;

// Runs on the first page load and again after `invalidate('app:auth')` (login, logout). The URL
// is read untracked, so typing in a filter (query change) doesn't refetch /me.
export const load: LayoutLoad = async ({ fetch, url, depends, untrack }) => {
	depends('app:auth');
	let me: Me | null = null;
	let authError: ApiError | null = null;
	try {
		me = await api.me(fetch);
	} catch (error) {
		if (!(error instanceof ApiError)) throw error;
		// 401 = not logged in; anything else (backend down) is shown on the page.
		if (!error.unauthorized) authError = error;
	}
	if (!authError) {
		const target = untrack(
			() =>
				authRedirect(url, me !== null) ??
				(me ? onboardingRedirect(url, me.profile.onboarding_done) : null)
		);
		if (target) redirect(307, target);
	}
	return { me, authError };
};
