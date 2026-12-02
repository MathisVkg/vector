// Navigation model (pure): which links exist and which one is active for a path.

export type NavId = 'today' | 'plan' | 'exercises' | 'setups' | 'profile' | 'admin' | 'system';

/** App routes the navigation links to (typed so resolve() accepts them). */
export type NavHref = '/' | '/plan' | '/exercises' | '/setups' | '/profile' | '/admin';

export interface NavLink {
	id: NavId;
	href: NavHref;
}

/** Desktop top bar: Today · Plan · Exercises · Setups · Profile (+ Admin). System is separate. */
export function topLinks(isAdmin: boolean): NavLink[] {
	const links: NavLink[] = [
		{ id: 'today', href: '/' },
		{ id: 'plan', href: '/plan' },
		{ id: 'exercises', href: '/exercises' },
		{ id: 'setups', href: '/setups' },
		{ id: 'profile', href: '/profile' }
	];
	if (isAdmin) links.push({ id: 'admin', href: '/admin' });
	return links;
}

/** Phone bottom tabs. Setups, System and Admin are reached from Profile. */
export const TAB_LINKS: readonly NavLink[] = [
	{ id: 'today', href: '/' },
	{ id: 'plan', href: '/plan' },
	{ id: 'exercises', href: '/exercises' },
	{ id: 'profile', href: '/profile' }
];

/** The section a path belongs to (top bar). */
export function sectionOf(pathname: string): NavId {
	const p = pathname.replace(/\/+$/, '') || '/';
	if (p === '/') return 'today';
	if (p === '/history' || p.startsWith('/history/')) return 'plan'; // reached from Plan
	for (const id of ['plan', 'exercises', 'setups', 'profile', 'admin', 'system'] as const) {
		if (p === `/${id}` || p.startsWith(`/${id}/`)) return id;
	}
	return 'today';
}

/** The bottom tab for a path: pages reached from Profile light up the Profile tab. */
export function tabOf(pathname: string): NavId {
	const section = sectionOf(pathname);
	return section === 'setups' || section === 'system' || section === 'admin' ? 'profile' : section;
}

/** Old routes that moved in TASK-008 (bookmarks keep working). */
const MOVED: Record<string, string> = {
	'/rules': '/system/rules'
};

export function movedTo(pathname: string): string | null {
	return MOVED[pathname.replace(/\/+$/, '') || '/'] ?? null;
}
