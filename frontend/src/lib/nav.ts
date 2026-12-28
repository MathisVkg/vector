// Navigation model (pure): which links exist and which one is active for a path.
// TASK-014: Setups moved into Profile, Admin into System; System is reached from Profile only
// (admins), never from the top bar.

export type NavId = 'today' | 'plan' | 'exercises' | 'history' | 'profile';

/** App routes the navigation links to (typed so resolve() accepts them). */
export type NavHref = '/' | '/plan' | '/exercises' | '/history' | '/profile';

/** Icon names (components/ui/navIcons.ts maps them to Lucide icons). */
export type NavIcon = 'zap' | 'calendar' | 'dumbbell' | 'history' | 'user';

export interface NavLink {
	id: NavId;
	href: NavHref;
	icon: NavIcon;
	/** Translation key of the label. */
	labelKey: `nav_${NavId}`;
}

const LINKS: readonly NavLink[] = [
	{ id: 'today', href: '/', icon: 'zap', labelKey: 'nav_today' },
	{ id: 'plan', href: '/plan', icon: 'calendar', labelKey: 'nav_plan' },
	{ id: 'exercises', href: '/exercises', icon: 'dumbbell', labelKey: 'nav_exercises' },
	{ id: 'history', href: '/history', icon: 'history', labelKey: 'nav_history' },
	{ id: 'profile', href: '/profile', icon: 'user', labelKey: 'nav_profile' }
];

/** Desktop top bar: Today · Plan · Exercises · History · Profile. */
export function topLinks(): NavLink[] {
	return [...LINKS];
}

/** Phone bottom tabs: the same five. */
export const TAB_LINKS: readonly NavLink[] = LINKS;

/** The section a path belongs to: Setups, System (and its rules) light up Profile.
 * TASK-024: the onboarding (/welcome) lights up nothing. */
export function sectionOf(pathname: string): NavId | null {
	const p = pathname.replace(/\/+$/, '') || '/';
	const under = (id: string) => p === `/${id}` || p.startsWith(`/${id}/`);
	if (p === '/') return 'today';
	if (under('welcome')) return null;
	for (const id of ['plan', 'exercises', 'history', 'profile'] as const) {
		if (under(id)) return id;
	}
	if (under('blocks')) return 'plan';
	if (under('setups') || under('system') || under('admin')) return 'profile';
	return 'today';
}

/** The bottom tab for a path (the same sections as the top bar). */
export function tabOf(pathname: string): NavId | null {
	return sectionOf(pathname);
}

/** Old routes that moved (bookmarks keep working): TASK-008 rules, TASK-014 admin, TASK-026
 * setups (a section of Profile; the editor stays at /setups/<id>). */
const MOVED: Record<string, string> = {
	'/rules': '/system/rules',
	'/admin': '/system',
	'/setups': '/profile?section=setups'
};

export function movedTo(pathname: string): string | null {
	return MOVED[pathname.replace(/\/+$/, '') || '/'] ?? null;
}
