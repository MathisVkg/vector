<script lang="ts">
	// Compare mode (TASK-011): the two drafts side by side (columns on desktop, tabs on phone),
	// the assistant report, "Use this plan" and a rating.
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ChevronLeft } from '@lucide/svelte';
	import { MediaQuery } from 'svelte/reactivity';
	import { ApiError, api } from '#lib/api/client.js';
	import type { PlanRead } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import JobProgress from '#lib/components/plan/JobProgress.svelte';
	import VolumeBars from '#lib/components/plan/VolumeBars.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import Chip from '#lib/components/ui/Chip.svelte';
	import SegmentedControl from '#lib/components/ui/SegmentedControl.svelte';
	import Toast from '#lib/components/ui/Toast.svelte';
	import { label } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { compareSide, jobActive, type CompareSide } from '#lib/plans/assistant.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const wide = new MediaQuery('min-width: 800px');
	let tab = $state<'rule' | 'llm'>('llm');
	let error = $state<string | null>(null);
	let toast = $state<string | null>(null);

	const rule = $derived(data.rule?.ok ? data.rule.data : null);
	const llm = $derived(data.llm?.ok ? data.llm.data : null);
	const sides = $derived(
		rule && llm
			? ([
					['rule', rule, compareSide(rule)],
					['llm', llm, compareSide(llm)]
				] as const)
			: []
	);

	async function use(which: 'rule' | 'llm') {
		if (!rule || !llm) return;
		const keep = which === 'rule' ? rule : llm;
		const drop = which === 'rule' ? llm : rule;
		error = null;
		try {
			await api.activatePlan(keep.id);
			if (drop.status === 'draft') await api.deletePlan(drop.id);
			await invalidate('app:plans');
			await goto(resolve('/plan/[id]', { id: String(keep.id) }));
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		}
	}

	// rating
	let preferred = $state<'rule' | 'llm' | 'none'>('none');
	let ruleRating = $state<number | null>(null);
	let llmRating = $state<number | null>(null);
	let note = $state('');
	let rated = $state(false);
	async function rate(event: SubmitEvent) {
		event.preventDefault();
		try {
			await api.rate({
				job_id: data.id,
				rule_plan_id: rule?.id ?? null,
				llm_plan_id: llm?.id ?? null,
				preferred,
				rule_rating: ruleRating,
				llm_rating: llmRating,
				note: note.trim() || null
			});
			rated = true;
			toast = m.compare_rated();
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		}
	}

	function dayLabel(day: string) {
		return label('weekday', day);
	}
</script>

<a class="back" href={resolve('/plan')}><ChevronLeft aria-hidden="true" />{m.plan_title()}</a>
<div class="page-head"><h1>{m.compare_title()}</h1></div>

{#if !data.job.ok}
	<ErrorBox error={data.job.error} />
{:else if jobActive(data.job.data) || data.job.data.status === 'failed'}
	<JobProgress job={data.job.data} onfinish={() => invalidate('app:plans')} />
{:else if !rule || !llm}
	<p class="muted">{m.compare_missing()}</p>
{:else}
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{#if data.job.data.result?.fallback}
		<p class="fallback">{m.job_fallback()}</p>
	{/if}

	{#if !wide.current}
		<SegmentedControl
			options={[
				{ value: 'llm', label: m.compare_llm() },
				{ value: 'rule', label: m.compare_rule() }
			]}
			bind:value={tab}
			label={m.compare_title()}
		/>
	{/if}

	<div class="sides" class:tabs={!wide.current}>
		{#each sides as [which, plan, side] (which)}
			{#if wide.current || tab === which}
				{@render column(which, plan, side)}
			{/if}
		{/each}
	</div>

	<form class="rate" onsubmit={rate}>
		<h2>{m.compare_rate()}</h2>
		<fieldset>
			<legend>{m.compare_preferred()}</legend>
			<SegmentedControl
				options={[
					{ value: 'llm', label: m.compare_llm() },
					{ value: 'rule', label: m.compare_rule() },
					{ value: 'none', label: m.compare_none() }
				]}
				bind:value={preferred}
				label={m.compare_preferred()}
			/>
		</fieldset>
		{#each [['llm', m.compare_llm()], ['rule', m.compare_rule()]] as [which, name] (which)}
			<fieldset>
				<legend>{m.compare_score({ name })}</legend>
				<div class="stars">
					{#each [1, 2, 3, 4, 5] as n (n)}
						<Chip
							selected={(which === 'llm' ? llmRating : ruleRating) === n}
							onclick={() => (which === 'llm' ? (llmRating = n) : (ruleRating = n))}
						>
							{n}
						</Chip>
					{/each}
				</div>
			</fieldset>
		{/each}
		<label>
			<span>{m.compare_note()}</span>
			<textarea rows="2" maxlength="1000" bind:value={note}></textarea>
		</label>
		<div><Button type="submit" disabled={rated}>{m.compare_save_rating()}</Button></div>
	</form>
{/if}

<Toast bind:message={toast} />

{#snippet column(which: 'rule' | 'llm', plan: PlanRead, side: CompareSide)}
	<section class="side" aria-label={which === 'llm' ? m.compare_llm() : m.compare_rule()}>
		<header>
			<h2>{which === 'llm' ? m.compare_llm() : m.compare_rule()}</h2>
			<p class="muted small">
				{m.compare_totals({
					sets: String(side.totalSets),
					minutes: String(side.avgMinutes),
					exercises: String(side.exercises)
				})}
			</p>
			{#if side.report}
				<p class="small report" class:rules={side.report.byRules}>
					{side.report.byRules
						? m.block_report_rules({ reason: side.report.fallbackReason ?? '' })
						: m.block_report({
								model: side.report.model ?? '',
								seconds: String(side.report.seconds ?? 0),
								issues: String(side.report.issues),
								rounds: String(side.report.repairRounds),
								fixes: String(side.report.fixes)
							})}
				</p>
			{/if}
		</header>
		{#each side.sessions as s, i (i)}
			<div class="session">
				<h3>
					{dayLabel(s.day)} · {s.title ?? m.plan_session({ name: plan.sessions[i].template })}
					<span class="muted small">≈ {s.minutes} min</span>
				</h3>
				<ul>
					{#each s.items as it, k (k)}
						<li><span>{it.name}</span><span class="dose">{it.dose}</span></li>
					{/each}
				</ul>
			</div>
		{/each}
		<VolumeBars volume={plan.volume} />
		<Button variant="primary" onclick={() => use(which)}>{m.compare_use()}</Button>
	</section>
{/snippet}

<style>
	.back {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		min-height: var(--touch);
		color: var(--text-2);
		text-decoration: none;
		font-size: 14px;
	}

	.back :global(svg) {
		width: 16px;
		height: 16px;
	}

	.sides {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: var(--space-4);
		margin: var(--space-4) 0;
	}

	.sides.tabs {
		grid-template-columns: 1fr;
	}

	.side {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		padding: var(--space-4);
		border-radius: var(--radius-card);
		background: var(--surface);
		border: 1px solid var(--border);
	}

	.side h2,
	.side h3,
	.side p {
		margin: 0;
	}

	.session ul {
		list-style: none;
		margin: var(--space-2) 0 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 4px;
		font-size: 14px;
	}

	.session li {
		display: flex;
		justify-content: space-between;
		gap: var(--space-3);
		color: var(--text-2);
	}

	.dose {
		white-space: nowrap;
		font-variant-numeric: tabular-nums;
	}

	.report {
		color: var(--text-2);
	}

	.report.rules,
	.fallback {
		color: var(--warn);
	}

	.rate {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		max-width: 36rem;
	}

	.rate h2 {
		margin: 0;
	}

	fieldset {
		border: none;
		margin: 0;
		padding: 0;
	}

	legend {
		font-weight: 600;
		font-size: 0.85rem;
		color: var(--text-2);
		margin-bottom: var(--space-2);
	}

	.stars {
		display: flex;
		gap: 6px;
	}

	label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}
</style>
