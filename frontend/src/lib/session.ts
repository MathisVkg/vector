// Logout used by the top bar (desktop) and the Profile page (phone).
import { goto, invalidate } from '$app/navigation';
import { resolve } from '$app/paths';
import { api, clearCaches } from './api/client.js';

export async function logout(): Promise<void> {
	try {
		await api.logout();
	} catch {
		// already logged out (e.g. the session expired): continue to the login page
	}
	clearCaches();
	await invalidate('app:auth');
	await goto(resolve('/login'));
}
