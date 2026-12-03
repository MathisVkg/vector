import { redirect } from '@sveltejs/kit';
import { movedTo } from '#lib/nav.js';
import type { PageLoad } from './$types';

// TASK-014: Admin moved into System (bookmarks keep working).
export const load: PageLoad = ({ url }) => {
	redirect(308, (movedTo(url.pathname) ?? '/system') + url.search);
};
