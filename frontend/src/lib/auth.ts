// Where to send the user depending on login state. Pure, so it can be unit tested.

/** Pages reachable without a login. */
export const PUBLIC_PATHS: readonly string[] = ['/login', '/register', '/reset', '/forgot'];

export function isPublic(pathname: string): boolean {
	return PUBLIC_PATHS.includes(pathname.replace(/\/+$/, '') || '/');
}

/**
 * A `next` target that is safe to navigate to after login: a same-site path only
 * (no `//host`, no scheme, no backslash tricks), never a public page.
 */
export function safeNext(next: string | null | undefined): string {
	if (!next || !next.startsWith('/') || next.startsWith('//') || next.includes('\\')) return '/';
	const path = next.split(/[?#]/)[0];
	return isPublic(path) ? '/' : next;
}

/** The login URL that brings the user back to `pathname + search` afterwards. */
export function loginUrl(pathname: string, search = ''): string {
	const target = pathname + search;
	if (isPublic(pathname) || target === '/') return '/login';
	return `/login?next=${encodeURIComponent(target)}`;
}

/**
 * Redirect needed for this page, or null.
 * - not logged in on a protected page -> login (and back afterwards);
 * - logged in on login / forgot -> the `next` page (or home);
 * - TASK-024: logged in on an invite or reset link (/register, /reset) -> stays: the page says
 *   who is logged in and offers "Log out and continue" (the link is in the fragment, which a
 *   redirect would lose).
 */
export const LINK_PATHS: readonly string[] = ['/register', '/reset'];

export function authRedirect(url: URL, loggedIn: boolean): string | null {
	const path = url.pathname.replace(/\/+$/, '') || '/';
	const publicPage = isPublic(path);
	if (!loggedIn && !publicPage) return loginUrl(url.pathname, url.search);
	if (loggedIn && publicPage && !LINK_PATHS.includes(path)) {
		return safeNext(url.searchParams.get('next'));
	}
	return null;
}

/** TASK-023: pages a new user may open before finishing the first-login steps (the Setups
 * screens are step 2). */
export const ONBOARDING_PATHS: readonly string[] = ['/welcome', '/setups'];

/**
 * The first-login steps for a new user (`onboarding_done` false): every other page sends them
 * to `/welcome` once. Existing users (true, or a profile without the field) never see it.
 */
export function onboardingRedirect(url: URL, onboardingDone: boolean | undefined): string | null {
	if (onboardingDone !== false) return null;
	const path = url.pathname.replace(/\/+$/, '') || '/';
	if (isPublic(path)) return null;
	if (ONBOARDING_PATHS.some((p) => path === p || path.startsWith(`${p}/`))) return null;
	return '/welcome';
}
