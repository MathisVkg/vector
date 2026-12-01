// The Rules page moved to /system/rules (TASK-008).
import { redirect } from '@sveltejs/kit';
import { movedTo } from '#lib/nav.js';
import type { PageLoad } from './$types';

// SvelteKit does not expose url.hash in load: the query is kept, a section anchor is not.
export const load: PageLoad = ({ url }) => {
	redirect(308, (movedTo(url.pathname) ?? '/system/rules') + url.search);
};
