<script lang="ts">
	// Compare mode (TASK-011; up to 3 columns since TASK-012): Rules (the default strategy),
	// Strategist and the assistant LLM (experimental) side by side (columns on desktop, tabs on
	// phone), "Use this plan" and a rating stored with the strategy.
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ChevronLeft } from '@lucide/svelte';
	import { MediaQuery } from 'svelte/reactivity';
	import { ApiError, api } from '#lib/api/client.js';
	import type { CompareColumn, PlanRead } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import JobProgress from '#lib/components/plan/JobProgress.svelte';
	import VolumeBars from '#lib/components/plan/VolumeBars.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import Chip from '#lib/components/ui/Chip.svelte';
	import SegmentedControl from '#lib/components/ui/SegmentedControl.svelte';
	import Toast from '#lib/components/ui/Toast.svelte';
	import { label, labelWith } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { compareSide, jobActive, type CompareSide } from '#lib/plans/assistant.js';
	import { RATING_NAME, strategyLine } from '#lib/plans/strategy.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const wide = new MediaQuery('min-width: 800px');
	let error = $state<string | null>(null);
	let toast = $state<string | null>(null);

	const sides = $derived(
		data.columns
			.filter((c) => c.plan.ok)
			.map((c) => {
				const plan = (c.plan as { ok: true; data: PlanRead }).data;
				return { column: c.column, plan, side: compareSide(plan) };
			})
	);
	const missing = $derived(data.columns.some((c) => !c.plan.ok) || !data.columns.length);
	let tab = $state<CompareColumn | null>(null);
	const shown = $derived(tab ?? sides[sides.length - 1]?.column ?? 'rules');
	const strategy = $derived(data.job.ok ? (data.job.data.result?.strategy ?? null) : null);
	const focus = $derived(strategyLine(strategy));

	function name(c: CompareColumn): string {
		return c === 'rules'
			? m.compare_rule()
			: c === 'strategist'
				? m.compare_strategist()
				: m.compare_llm_experimental();
	}

	async function use(which: CompareColumn) {
		const keep = sides.find((s) => s.column === which)?.plan;
		if (!keep) return;
		error = null;
		try {
			await api.activatePlan(keep.id);
			for (const s of sides) {
				if (s.plan.id !== keep.id && s.plan.status === 'draft') await api.deletePlan(s.plan.id);
			}
			await invalidate('app:plans');
			await goto(resolve('/plan/[id]', { id: String(keep.id) }));
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		}
	}

	// rating: one 1–5 score per column, the preferred column and a note
	let preferred = $state<CompareColumn | 'none'>('none');
	let ratings = $state<Partial<Record<CompareColumn, number>>>({});
	let note = $state('');
	let rated = $state(false);
	async function rate(event: SubmitEvent) {
		event.preventDefault();
		const id = (c: CompareColumn) => sides.find((s) => s.column === c)?.plan.id ?? null;
		try {
			await api.rate({
				job_id: data.id,
				rule_plan_id: id('rules'),
				llm_plan_id: id('llm'),
				strategist_plan_id: id('strategist'),
				preferred: preferred === 'none' ? 'none' : RATING_NAME[preferred],
				rule_rating: ratings.rules ?? null,
				llm_rating: ratings.llm ?? null,
				strategist_rating: ratings.strategist ?? null,
				strategy,
				note: note.trim() || null
			});
			rated = true;
			toast = m.compare_rated();
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		}
	}

	function warningText(w: { code: string; params: Record<string, string> }): string {
		const params = {
			...w.params,
			day: w.params.day ? label('weekday', w.params.day) : '',
			preset: w.params.preset ? label('emphasis', w.params.preset) : ''
		};
		const text = labelWith('plan_warning', w.code, params) ?? w.code;
		return w.params.muscle ? `${text}: ${label('muscle', w.params.muscle)}` : text;
	}
</script>

<a class="back" href={resolve('/plan')}><ChevronLeft aria-hidden="true" />{m.plan_title()}</a>
<div class="page-head"><h1>{m.compare_title()}</h1></div>

{#if !data.job.ok}
	<ErrorBox error={data.job.error} />
{:else if jobActive(data.job.data) || data.job.data.status === 'failed'}
	<JobProgress job={data.job.data} onfinish={() => invalidate('app:plans')} />
{:else if !sides.length}
	<p class="muted">{m.compare_missing()}</p>
{:else}
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{#if missing}<p class="muted">{m.compare_missing()}</p>{/if}
	{#if data.job.data.result?.fallback}
		<p class="fallback">{m.job_fallback()}</p>
	{/if}
	{#if focus}
		<p class="muted small">
			{m.strategy_line({
				emphasis: focus.emphasis.map((e) => label('emphasis', e)).join(', ') || m.strategy_none(),
				required: focus.required.map((p) => label('pattern', p)).join(', ') || m.strategy_none()
			})}
		</p>
	{/if}

	{#if !wide.current && sides.length > 1}
		<SegmentedControl
			options={sides.map((s) => ({ value: s.column, label: name(s.column) }))}
			value={shown}
			onchange={(v: CompareColumn) => (tab = v)}
			label={m.compare_title()}
		/>
	{/if}

	<div class="sides" class:tabs={!wide.current} style:--cols={sides.length}>
		{#each sides as s (s.column)}
			{#if wide.current || shown === s.column}
				{@render column(s.column, s.plan, s.side)}
			{/if}
		{/each}
	</div>

	<form class="rate" onsubmit={rate}>
		<h2>{m.compare_rate()}</h2>
		<fieldset>
			<legend>{m.compare_preferred()}</legend>
			<SegmentedControl
				options={[
					...sides.map((s) => ({ value: s.column, label: name(s.column) })),
					{ value: 'none', label: m.compare_none() }
				]}
				bind:value={preferred}
				label={m.compare_preferred()}
			/>
		</fieldset>
		{#each sides as s (s.column)}
			<fieldset>
				<legend>{m.compare_score({ name: name(s.column) })}</legend>
				<div class="stars">
					{#each [1, 2, 3, 4, 5] as n (n)}
						<Chip
							selected={ratings[s.column] === n}
							onclick={() => (ratings = { ...ratings, [s.column]: n })}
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

{#snippet column(which: CompareColumn, plan: PlanRead, side: CompareSide)}
	<section class="side" aria-label={name(which)}>
		<header>
			<h2>{name(which)}</h2>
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
			{#if plan.warnings.length}
				<ul class="warnings">
					{#each plan.warnings as w, i (i)}<li>{warningText(w)}</li>{/each}
				</ul>
			{/if}
		</header>
		{#each side.sessions as s, i (i)}
			<div class="session">
				<h3>
					{label('weekday', s.day)} · {s.title ??
						m.plan_session({ name: plan.sessions[i].template })}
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
		grid-template-columns: repeat(var(--cols, 2), minmax(0, 1fr));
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
	.warnings,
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

	.warnings {
		margin: var(--space-2) 0 0;
		padding-left: 1.1rem;
		font-size: 13px;
	}
</style>
