import { error } from '@sveltejs/kit';
import { api, attempt } from '#lib/api/client.js';
import { m } from '#lib/paraglide/messages.js';
import type { PageLoad } from './$types';

export const load: PageLoad = async ({ fetch, params, depends }) => {
	depends('app:plans');
	const id = Number(params.id);
	if (!Number.isInteger(id)) error(404, m.block_not_found());
	const [block, jobs, goals, rules, me, llm] = await Promise.all([
		attempt(api.block(id, fetch)),
		attempt(api.jobs(5, fetch)),
		attempt(api.goals(fetch)),
		attempt(api.rulesContent(fetch)),
		attempt(api.me(fetch)),
		attempt(api.llmStatus(fetch))
	]);
	if (!block.ok && block.error.status === 404) error(404, m.block_not_found());
	return {
		id,
		block,
		goals: goals.ok ? goals.data : null,
		rules: rules.ok ? rules.data : null,
		profile: me.ok ? me.data.profile : null,
		assistant: llm.ok && llm.data.enabled && llm.data.reachable,
		latestJob: jobs.ok ? (jobs.data.find((j) => j.kind === 'block_next_week') ?? null) : null
	};
};
