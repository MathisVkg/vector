import { error } from '@sveltejs/kit';
import { api, attempt } from '#lib/api/client.js';
import { m } from '#lib/paraglide/messages.js';
import type { PageLoad } from './$types';

// Compare mode (TASK-011): the rule draft and the assistant's draft of the same week.
export const load: PageLoad = async ({ fetch, params, depends }) => {
	depends('app:plans');
	const id = Number(params.job);
	if (!Number.isInteger(id)) error(404, m.compare_not_found());
	const job = await attempt(api.job(id, fetch));
	if (!job.ok) {
		if (job.error.status === 404) error(404, m.compare_not_found());
		return { id, job, rule: null, llm: null };
	}
	const r = job.data.result;
	const [rule, llm] = await Promise.all([
		r?.rule_plan_id ? attempt(api.plan(r.rule_plan_id, fetch)) : Promise.resolve(null),
		r?.llm_plan_id ? attempt(api.plan(r.llm_plan_id, fetch)) : Promise.resolve(null)
	]);
	return { id, job, rule, llm };
};
