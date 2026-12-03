import { error } from '@sveltejs/kit';
import { api, attempt } from '#lib/api/client.js';
import { m } from '#lib/paraglide/messages.js';
import { compareColumns } from '#lib/plans/strategy.js';
import type { PageLoad } from './$types';

// Compare mode (TASK-011, 3 columns since TASK-012): Rules, Strategist and the assistant LLM
// plan the same week; the job result says which columns were asked for.
export const load: PageLoad = async ({ fetch, params, depends }) => {
	depends('app:plans');
	const id = Number(params.job);
	if (!Number.isInteger(id)) error(404, m.compare_not_found());
	const job = await attempt(api.job(id, fetch));
	if (!job.ok) {
		if (job.error.status === 404) error(404, m.compare_not_found());
		return { id, job, columns: [] };
	}
	const columns = await Promise.all(
		compareColumns(job.data).map(async (c) => ({
			column: c.column,
			plan: await attempt(api.plan(c.planId, fetch))
		}))
	);
	return { id, job, columns };
};
