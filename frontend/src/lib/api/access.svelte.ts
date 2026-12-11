// TASK-020: an expired Cloudflare Access session. Cloudflare then answers the app's background
// requests with a redirect to its login page (`<team>.cloudflareaccess.com`, another origin), so
// a fetch either fails (a network error), ends as an opaque redirect or lands on that host. The
// API client turns these into an `access` error: it is retried like a network error (the offline
// queue keeps every logged set) and the layout shows a banner asking for a reload, which goes
// through the Access login and back.

export const accessState = $state({ expired: false });

let lastOk = 0;

/** A request reached the backend (the session worked). */
export function noteOk(now = Date.now()): void {
	lastOk = now;
}

export function markExpired(): void {
	accessState.expired = true;
}

/** Tests only. */
export function resetAccess(): void {
	accessState.expired = false;
	lastOk = 0;
}

export function isAccessHost(url: string): boolean {
	// the host of an absolute http(s) url (no URL object: this module holds reactive state)
	const host = /^https?:\/\/(?:[^@/?#]*@)?([^/:?#]+)/i.exec(url)?.[1]?.toLowerCase() ?? '';
	return host === 'cloudflareaccess.com' || host.endsWith('.cloudflareaccess.com');
}

/** The response is Cloudflare's login instead of vector's answer. */
export function looksLikeAccess(response: Pick<Response, 'type' | 'url'>): boolean {
	return response.type === 'opaqueredirect' || isAccessHost(response.url ?? '');
}

/** A path that is always served (Caddy, same origin): the probe after a network error. */
export const PROBE_PATH = '/robots.txt';

/**
 * After a network error: was it Access? Only when the browser says it is online and a request
 * worked earlier in this page (a first request that fails is ordinary trouble). One small
 * same-origin request with `redirect: 'manual'`: Access answers it with an opaque redirect; a
 * real outage makes it fail too (then it is a network error, and the set is retried as before).
 */
export async function probeAccess(fetchFn: typeof fetch): Promise<boolean> {
	if (typeof navigator !== 'undefined' && navigator.onLine === false) return false;
	if (!lastOk) return false;
	try {
		const r = await fetchFn(`${PROBE_PATH}?access=${Date.now()}`, {
			cache: 'no-store',
			redirect: 'manual',
			credentials: 'same-origin'
		});
		return looksLikeAccess(r);
	} catch {
		return false;
	}
}
