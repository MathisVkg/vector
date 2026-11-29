import { error } from '@sveltejs/kit';
import { api, attempt } from '#lib/api/client.js';
import { m } from '#lib/paraglide/messages.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params }) => {
	const [exercise, list] = await Promise.all([
		attempt(api.exercise(params.id, fetch)),
		// For the ladder and substitute names; the cached list makes this free after /exercises.
		attempt(api.exercises(fetch))
	]);
	if (!exercise.ok && exercise.error.status === 404) {
		error(404, m.error_exercise_not_found({ id: params.id }));
	}
	return { id: params.id, exercise, list };
};
