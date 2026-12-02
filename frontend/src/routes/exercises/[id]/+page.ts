import { error } from '@sveltejs/kit';
import { api, attempt } from '#lib/api/client.js';
import { m } from '#lib/paraglide/messages.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params }) => {
	const [exercise, list, prefs, active, history] = await Promise.all([
		attempt(api.exercise(params.id, fetch)),
		// For the ladder and substitute names; the cached list makes this free after /exercises.
		attempt(api.exercises(fetch)),
		attempt(api.prefs(fetch)),
		attempt(api.activeCapabilities(fetch)), // 404 = no setup yet
		attempt(api.exerciseHistory(params.id, fetch))
	]);
	if (!exercise.ok && exercise.error.status === 404) {
		error(404, m.error_exercise_not_found({ id: params.id }));
	}
	const pref = prefs.ok ? (prefs.data[params.id] ?? null) : null;
	const caps = active.ok ? active.data : null;
	return { id: params.id, exercise, list, pref, caps, history: history.ok ? history.data : null };
};
