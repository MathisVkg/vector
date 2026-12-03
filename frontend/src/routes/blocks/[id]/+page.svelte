<script lang="ts">
	// A 4-week assistant block (TASK-011): title, summary, the four week cards (focus, intent,
	// volume, deload), links to the generated weeks, "Plan week N", and an assistant report.
	// TASK-012: strategist blocks show their strategy line and "Edit strategy" (applies from the
	// next unplanned week).
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ChevronLeft, Trash2 } from '@lucide/svelte';
	import { ApiError, api } from '#lib/api/client.js';
	import type { JobRead, PlanStrategy } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import JobProgress from '#lib/components/plan/JobProgress.svelte';
	import StrategyReview from '#lib/components/plan/StrategyReview.svelte';
	import Badge from '#lib/components/ui/Badge.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import Sheet from '#lib/components/ui/Sheet.svelte';
	import { label } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { blockView, jobActive, type Report } from '#lib/plans/assistant.js';
	import { deleteInfo } from '#lib/plans/delete.js';
	import type { ModifierMessage } from '#lib/plans/modifier.js';
	import { strategyLine } from '#lib/plans/strategy.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const view = $derived(data.block.ok ? blockView(data.block.data) : null);
	let job = $state<JobRead | null>(null);
	let error = $state<string | null>(null);
	$effect(() => {
		const j = data.latestJob;
		if (!job && j && jobActive(j) && j.kind === 'block_next_week') job = j;
	});

	async function planNext() {
		if (!data.block.ok) return;
		error = null;
		try {
			job = await api.nextBlockWeek(data.block.data.id);
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		}
	}

	function modifierText(mod: ModifierMessage): string {
		if (mod.key === 'plan_modifier_deload') return m.plan_modifier_deload(mod.params);
		if (mod.key === 'plan_modifier_break') return m.plan_modifier_break(mod.params);
		if (mod.key === 'plan_modifier_light') return m.plan_modifier_light(mod.params);
		return m.plan_modifier_break_sets(mod.params);
	}

	function reportText(r: Report): string {
		if (r.byRules) return m.block_report_rules({ reason: r.fallbackReason ?? '' });
		return m.block_report({
			model: r.model ?? '',
			seconds: String(r.seconds ?? 0),
			issues: String(r.issues),
			rounds: String(r.repairRounds),
			fixes: String(r.fixes)
		});
	}

	// delete the block (and its weeks; with logged sessions the sheet shows the counts)
	// TASK-012: the strategy of a strategist block
	const focus = $derived(data.block.ok ? strategyLine(data.block.data.strategy) : null);
	let editOpen = $state(false);
	let editing = $state<PlanStrategy | null>(null);
	let saving = $state(false);
	function openEdit() {
		if (!data.block.ok || !data.block.data.strategy) return;
		editing = structuredClone($state.snapshot(data.block.data.strategy));
		editOpen = true;
	}
	async function saveStrategy(s: PlanStrategy) {
		if (!data.block.ok) return;
		saving = true;
		error = null;
		try {
			await api.editBlockStrategy(data.block.data.id, s);
			editOpen = false;
			await invalidate('app:plans');
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		} finally {
			saving = false;
		}
	}

	let deleteOpen = $state(false);
	const del = $derived(data.block.ok ? deleteInfo(data.block.data) : null);
	async function remove() {
		if (!data.block.ok || !del) return;
		try {
			await api.deleteBlock(data.block.data.id, del.confirm);
			deleteOpen = false;
			await invalidate('app:plans');
			await goto(resolve('/plan'));
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		}
	}
</script>

<a class="back" href={resolve('/plan')}><ChevronLeft aria-hidden="true" />{m.plan_title()}</a>

{#if !data.block.ok}
	<ErrorBox error={data.block.error} />
{:else if view}
	{@const b = data.block.data}
	<header class="head">
		<p class="eyebrow">
			{b.planner === 'strategist'
				? m.block_eyebrow_strategist({ date: b.start_week })
				: m.block_eyebrow({ date: b.start_week })}
		</p>
		<h1>{b.outline.title}</h1>
		{#if b.outline.summary}<p class="summary">{b.outline.summary}</p>{/if}
		<p class="muted small goal">{m.block_goal_line({ goal: b.goal })}</p>
		{#if b.outline.session_pattern}<p class="muted small">{b.outline.session_pattern}</p>{/if}
		{#if b.planner === 'strategist' && b.strategy}
			<div class="strategy">
				<p class="small">
					{m.strategy_line({
						emphasis:
							focus?.emphasis.map((e) => label('emphasis', e)).join(', ') || m.strategy_none(),
						required:
							focus?.required.map((p) => label('pattern', p)).join(', ') || m.strategy_none()
					})}
				</p>
				{#if view.next !== null}
					<Button variant="ghost" onclick={openEdit}>{m.strategy_edit_block()}</Button>
				{/if}
			</div>
		{/if}
	</header>

	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{#if job}
		<div class="job-wrap">
			<JobProgress {job} onfinish={() => invalidate('app:plans')} />
		</div>
	{/if}

	<ol class="weeks">
		{#each view.weeks as w (w.index)}
			<li class={w.state}>
				<div class="week-head">
					<span class="n">{m.block_week({ n: String(w.index) })}</span>
					<Badge tone={w.volume === 'high' ? 'warn' : w.volume === 'low' ? 'accent' : 'neutral'}>
						{label('volume_level', w.volume)}
					</Badge>
					{#if w.deload}<Badge tone="accent">{m.block_deload()}</Badge>{/if}
				</div>
				<h2>{w.focus}</h2>
				{#if w.intent}<p class="intent">{w.intent}</p>{/if}
				{#if w.planId !== null}
					<div class="row">
						<Button href={resolve('/plan/[id]', { id: String(w.planId) })}>
							{m.block_open_week()}
						</Button>
						<span class="muted small">{label('plan_status', w.planStatus ?? 'draft')}</span>
					</div>
					{#if w.modifier}
						<p class="muted small">{modifierText(w.modifier)}</p>
					{/if}
					{#if w.report}
						<p class="report small" class:rules={w.report.byRules}>{reportText(w.report)}</p>
					{/if}
				{:else if w.state === 'next'}
					<Button variant="primary" onclick={planNext} disabled={jobActive(job)}>
						{m.block_plan_week({ n: String(w.index) })}
					</Button>
					<p class="muted small">{m.block_next_help()}</p>
				{:else}
					<p class="muted small">{m.block_later()}</p>
				{/if}
			</li>
		{/each}
	</ol>

	<div class="foot">
		<Button variant="danger" onclick={() => (deleteOpen = true)}>
			<Trash2 aria-hidden="true" />{m.block_delete()}
		</Button>
	</div>

	<Sheet bind:open={editOpen} title={m.strategy_edit_block()}>
		{#if editing}
			<p class="muted small">{m.strategy_edit_block_help()}</p>
			<StrategyReview
				bind:strategy={editing}
				busy={saving}
				confirmLabel={m.strategy_save()}
				onconfirm={saveStrategy}
				oncancel={() => (editOpen = false)}
			/>
		{/if}
	</Sheet>

	<Sheet bind:open={deleteOpen} title={m.block_delete()}>
		<p>{m.block_delete_text({ n: String(b.plans.length) })}</p>
		{#if del?.notice}
			<p class="warn">
				{m.plan_delete_logs({ sessions: del.notice.sessions, sets: del.notice.sets })}
			</p>
		{/if}
		{#snippet footer()}
			<Button onclick={() => (deleteOpen = false)}>{m.common_cancel()}</Button>
			<Button variant="danger" onclick={remove}>{m.block_delete()}</Button>
		{/snippet}
	</Sheet>
{/if}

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

	.head {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-bottom: var(--space-5);
	}

	.head h1,
	.head p {
		margin: 0;
	}

	.summary {
		color: var(--text-2);
		max-width: 60ch;
	}

	.strategy {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.job-wrap {
		margin-bottom: var(--space-4);
	}

	.weeks {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: var(--space-3);
		grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr));
	}

	.weeks li {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		padding: var(--space-4);
		border-radius: var(--radius-card);
		background: var(--surface);
		border: 1px solid var(--border);
	}

	.weeks li.next {
		border-color: var(--accent);
	}

	.weeks li.later {
		opacity: 0.75;
	}

	.week-head {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		flex-wrap: wrap;
	}

	.n {
		font-weight: 700;
		font-family: var(--font-display);
	}

	h2 {
		margin: 0;
		font-size: 18px;
	}

	.intent,
	.report {
		margin: 0;
		color: var(--text-2);
	}

	.report.rules {
		color: var(--warn);
	}

	.row {
		display: flex;
		align-items: center;
		gap: var(--space-3);
	}

	.foot {
		margin-top: var(--space-6);
	}

	.warn {
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-control);
		background: var(--danger-soft);
	}
</style>
