// Where to send the user depending on login state. Pure, so it can be unit tested.

/** Pages reachable without a login. */
export const PUBLIC_PATHS: readonly string[] = ['/login', '/register'];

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
 * - logged in on login/register -> the `next` page (or home).
 */
export function authRedirect(url: URL, loggedIn: boolean): string | null {
	const publicPage = isPublic(url.pathname);
	if (!loggedIn && !publicPage) return loginUrl(url.pathname, url.search);
	if (loggedIn && publicPage) return safeNext(url.searchParams.get('next'));
	return null;
}
