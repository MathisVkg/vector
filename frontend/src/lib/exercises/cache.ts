// Exercise detail cache: the card back fetches `/exercises/{id}` once per page load.

import { api } from '../api/client.js';
import type { Exercise } from '../api/types.js';

const details = new Map<string, Promise<Exercise>>();

export function exerciseDetail(id: string): Promise<Exercise> {
	let p = details.get(id);
	if (!p) {
		p = api.exercise(id).catch((error: unknown) => {
			details.delete(id); // retry on the next flip
			throw error;
		});
		details.set(id, p);
	}
	return p;
}
