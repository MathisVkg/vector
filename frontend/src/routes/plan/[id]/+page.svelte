<script lang="ts">
	import { Activation } from '#lib/plans/activate.svelte.js';
	import ReplacePlanSheet from '#lib/components/plan/ReplacePlanSheet.svelte';
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { MediaQuery } from 'svelte/reactivity';
	import type { PlanRead, PlanStrategy } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import ExerciseCard from '#lib/components/ExerciseCard.svelte';
	import DeletePlanSheet from '#lib/components/plan/DeletePlanSheet.svelte';
	import { report } from '#lib/plans/assistant.js';
	import { blockWeekKey, isTestPlan, strategyNotes, weekFocusLine } from '#lib/plans/strategy.js';
	import PlanColumns from '#lib/components/plan/PlanColumns.svelte';
	import PlanHeader from '#lib/components/plan/PlanHeader.svelte';
	import VolumeBars from '#lib/components/plan/VolumeBars.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import Toast from '#lib/components/ui/Toast.svelte';
	import { goalLabel, label, message, modeLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { dateParts } from '#lib/plans/view.js';
	import { localIsoDate, orderedItems } from '#lib/today.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const wide = new MediaQuery('min-width: 800px');
	let updated = $state<PlanRead | null>(null);
	const plan = $derived(
		updated && data.plan.ok && updated.id === data.plan.data.id
			? updated
			: data.plan.ok
				? data.plan.data
				: null
	);
	let error = $state<string | null>(null);
	// TASK-012: the strategy summary of a strategist plan
	const summary = $derived(
		((plan?.inputs.strategy as { summary?: string } | null | undefined)?.summary ?? '').trim()
	);
	// TASK-014: the goal and the strategy's notes (translation keys with params)
	const strategy = $derived(
		(plan?.planner_meta?.strategy ?? plan?.inputs.strategy ?? null) as PlanStrategy | null
	);
	const notes = $derived(
		strategyNotes(strategy).map((n) =>
			message(n.key, {
				...n.params,
				preset: n.params.preset ? label('emphasis', n.params.preset) : '',
				rule: n.params.rule ? label('emphasis', n.params.rule) : '',
				pattern: n.params.pattern ? label('pattern', n.params.pattern) : '',
				mode: n.params.mode ? modeLabel(n.params.mode) : ''
			})
		)
	);
	let toast = $state<string | null>(null);
	// TASK-013 (F): the week focus and the break-rule note of a strategist block week
	const focusLine = $derived.by(() => {
		const meta = plan?.planner_meta;
		const line = weekFocusLine(meta, label('emphasis', meta?.week_focus_view?.preset ?? ''));
		return line ? message(line.key, line.params) : null;
	});

	const activation = new Activation(async (p) => {
		updated = p;
		await invalidate('app:plans');
		toast = m.plan_activated();
	});
	async function activate() {
		if (!plan) return;
		error = null;
		await activation.run(plan.id);
		error = activation.error;
	}

	// Any status can be deleted (TASK-010); the sheet shows the logs that go with it.
	let deleteOpen = $state(false);
	async function deleted() {
		await invalidate('app:plans');
		await goto(resolve('/plan'));
	}

	function swapped(p: PlanRead) {
		updated = p;
		toast = m.plan_swapped();
	}
</script>

<p class="back"><a href={resolve('/plan')}>← {m.plan_title()}</a></p>

{#if !data.plan.ok}
	<ErrorBox error={data.plan.error} />
{:else if plan}
	<PlanHeader {plan}>
		{#snippet actions()}
			<Button variant="danger" onclick={() => (deleteOpen = true)}>
				{plan.status === 'draft' ? m.plan_delete() : m.plan_delete_title()}
			</Button>
			{#if plan.status !== 'active' && plan.status !== 'done' && !isTestPlan(plan)}
				<Button variant="primary" onclick={activate}>{m.plan_activate()}</Button>
			{/if}
		{/snippet}
	</PlanHeader>
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{#if activation.notice}<p class="muted small" role="status">{activation.notice}</p>{/if}
	{#if plan.planner_meta && plan.planner_meta.planner !== 'rule'}
		{@const r = report(plan.planner_meta)}
		<aside class="assistant">
			{#if plan.block_id}
				<a href={resolve('/blocks/[id]', { id: String(plan.block_id) })}>
					{message(blockWeekKey(plan.planner_meta), { n: String(plan.week_index ?? '') })}
				</a>
			{/if}
			{#if plan.planner_meta.planner === 'mobility_only'}
				<p>{m.sheet_mobility_only_panel()}</p>
			{/if}
			{#if plan.planner_meta.week_note}<p>{plan.planner_meta.week_note}</p>{/if}
			{#if focusLine}<p class="small">{focusLine}</p>{/if}
			{#if plan.planner_meta.no_logs_last_week}
				<p class="small">{m.plan_no_logs_last_week()}</p>
			{/if}
			{#if plan.planner_meta.planner === 'strategist' && summary}
				<p class="small">{m.plan_strategist_summary({ summary })}</p>
			{/if}
			{#if strategy?.goal_id}
				<p class="small">{m.plan_goal_line({ goal: goalLabel(strategy.goal_id) })}</p>
			{/if}
			{#if notes.length}
				<ul class="notes small">
					{#each notes as note, i (i)}<li>{note}</li>{/each}
				</ul>
			{/if}
			{#if r}
				<p class="small" class:rules={r.byRules}>
					{r.byRules
						? m.block_report_rules({ reason: r.fallbackReason ?? '' })
						: m.block_report({
								model: r.model ?? '',
								seconds: String(r.seconds ?? 0),
								issues: String(r.issues),
								rounds: String(r.repairRounds),
								fixes: String(r.fixes)
							})}
				</p>
			{/if}
		</aside>
	{/if}

	<div class="stack">
		<PlanColumns {plan} today={localIsoDate(new Date())} />

		{#each plan.sessions as s (s.id)}
			<section aria-labelledby="s-{s.id}">
				<h2 id="s-{s.id}" class="session-title">
					{label('weekday', s.weekday)}
					{dateParts(s.date).day} · {m.plan_session({ name: s.template })}
				</h2>
				<ol class="cards" class:grid={wide.current}>
					{#each orderedItems(s) as item, i (item.id)}
						<li>
							<ExerciseCard
								{item}
								index={i}
								planId={plan.id}
								compact={!wide.current}
								canSwap={plan.status !== 'archived'}
								onswapped={swapped}
								weekSessions={plan.sessions}
								sessionId={s.id}
							/>
						</li>
					{/each}
				</ol>
				{#if s.removed.length}
					<p class="muted small">
						{m.plan_removed()}
						{s.removed.map((r) => `${r.slot_id} (${label('plan_removed', r.reason)})`).join(', ')}
					</p>
				{/if}
			</section>
		{/each}

		<VolumeBars volume={plan.volume} />
	</div>
{/if}

<Toast bind:message={toast} />

<DeletePlanSheet bind:open={deleteOpen} {plan} ondeleted={deleted} />

<ReplacePlanSheet {activation} />

<style>
	.assistant {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0 0 var(--space-4);
		padding: var(--space-3) var(--space-4);
		border-radius: var(--radius-control);
		background: var(--surface);
		border: 1px solid var(--border);
	}

	.notes {
		margin: 0;
		padding-left: 1.1rem;
		color: var(--text-2);
	}

	.assistant p {
		margin: 0;
		color: var(--text-2);
	}

	.assistant .rules {
		color: var(--warn);
	}

	.back {
		margin: 0 0 var(--space-3);
	}

	.back a {
		color: var(--text-2);
		text-decoration: none;
	}

	.session-title {
		margin: var(--space-4) 0 var(--space-3);
	}

	.cards {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 10px;
	}

	.cards.grid {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(264px, 1fr));
		gap: 14px;
	}

	.cards.grid > li {
		display: flex;
	}

	.cards.grid > li > :global(*) {
		flex: 1;
	}
</style>
