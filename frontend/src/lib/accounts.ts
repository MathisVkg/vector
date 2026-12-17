// TASK-023: invite and reset links. Pure helpers, unit tested.

/** The token in a link's fragment (`#invite=<token>` / `#token=<token>`), or ''. */
export function linkToken(hash: string, key: 'invite' | 'token'): string {
	const params = new URLSearchParams(hash.replace(/^#/, ''));
	return (params.get(key) ?? '').trim();
}

/** The full link to copy: the server's (from PUBLIC_URL), else this page's origin + path. */
export function fullLink(link: { url: string | null; path: string }, origin: string): string {
	return link.url ?? `${origin.replace(/\/+$/, '')}${link.path}`;
}
