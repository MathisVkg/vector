<script lang="ts">
	import { errorMessage } from '#lib/api/errors.js';
	// A 4-week assistant block (TASK-011): title, summary, the four week cards (focus, intent,
	// volume, deload), links to the generated weeks, "Plan week N", and an assistant report.
	// TASK-012: strategist blocks show their strategy line.
	// TASK-014: the block's goal and "Change goal or focus" (the Plan sheet; applies from the
	// next unplanned week). Old blocks (no goal) continue as General fitness with their presets.
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ChevronLeft, Trash2 } from '@lucide/svelte';
	import { api } from '#lib/api/client.js';
	import type { BlockChange, BlockRead, JobRead } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import JobProgress from '#lib/components/plan/JobProgress.svelte';
	import PlanSheet from '#lib/components/plan/PlanSheet.svelte';
	import Badge from '#lib/components/ui/Badge.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import Sheet from '#lib/components/ui/Sheet.svelte';
	import { goalLabel, label, message } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { blockChanges, blockView, jobActive, type Report } from '#lib/plans/assistant.js';
	import { blockDeleteInfo } from '#lib/plans/delete.js';
	import type { ModifierMessage } from '#lib/plans/modifier.js';
	import { strategyLine } from '#lib/plans/strategy.js';
	import { dayMonth } from '#lib/plans/view.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const view = $derived(data.block.ok ? blockView(data.block.data) : null);
	let job = $state<JobRead | null>(null);
	let error = $state<string | null>(null);
	$effect(() => {
		const j = data.latestJob;
		if (!job && j && jobActive(j) && j.request?.block_id === data.id) job = j;
	});

	async function planNext() {
		if (!data.block.ok) return;
		error = null;
		try {
			job = await api.nextBlockWeek(data.block.data.id);
		} catch (err) {
			error = errorMessage(err);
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

	// TASK-026: what this block changed after the last one (stored with its first week)
	const changes = $derived(data.block.ok ? blockChanges(data.block.data) : []);
	function changeText(c: BlockChange): string {
		const names = { name: c.name, from: c.replaces };
		if (c.reason === 'setup_change') return m.block_new_setup(names);
		return c.unused_equipment ? m.block_new_unused(names) : m.block_new_rotation(names);
	}

	// delete the block (and its weeks; with logged sessions the sheet shows the counts)
	// TASK-012: the strategy of a strategist block
	const focus = $derived(data.block.ok ? strategyLine(data.block.data.strategy) : null);
	let editOpen = $state(false);

	// TASK-015: titles from translation keys when the model wrote none; a long summary is
	// clamped to about 3 lines on desktop with "Show more"
	const SUMMARY_CLAMP = 240;
	let summaryOpen = $state(false);
	function blockTitle(b: BlockRead): string {
		const goal = goalLabel(b.goal_id ?? 'general_fitness');
		return b.outline.title || message(b.outline.title_key ?? 'block_title_default', { goal });
	}
	const summary = $derived.by(() => {
		if (!data.block.ok) return '';
		const o = data.block.data.outline;
		return o.summary || (o.summary_key ? message(o.summary_key) : '');
	});

	let deleteOpen = $state(false);
	const del = $derived(data.block.ok ? blockDeleteInfo(data.block.data) : null);
	async function remove() {
		if (!data.block.ok || !del) return;
		try {
			await api.deleteBlock(data.block.data.id, del.confirm);
			deleteOpen = false;
			await invalidate('app:plans');
			await goto(resolve('/plan'));
		} catch (err) {
			error = errorMessage(err);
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
				? m.block_eyebrow_strategist({ date: dayMonth(b.start_week) })
				: m.block_eyebrow({ date: dayMonth(b.start_week) })}
		</p>
		<h1>{blockTitle(b)}</h1>
		{#if summary}
			<p class="summary" class:clamped={!summaryOpen} id="block-summary">{summary}</p>
			{#if summary.length > SUMMARY_CLAMP}
				<button
					type="button"
					class="more"
					aria-expanded={summaryOpen}
					aria-controls="block-summary"
					onclick={() => (summaryOpen = !summaryOpen)}
				>
					{summaryOpen ? m.common_show_less() : m.common_show_more()}
				</button>
			{/if}
		{/if}
		<p class="muted small goal">
			{m.block_goal_line({
				goal: goalLabel(b.goal_id ?? data.goals?.default_goal ?? 'general_fitness')
			})}
		</p>
		{#if !b.goal_id}<p class="muted small">{m.block_no_goal()}</p>{/if}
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
				{#if view.next !== null && data.goals && data.rules}
					<Button variant="ghost" onclick={() => (editOpen = true)}>{m.block_change_goal()}</Button>
				{/if}
			</div>
		{/if}
		{#if changes.length}
			<ul class="changes small">
				{#each changes as c (c.slot)}<li>{changeText(c)}</li>{/each}
			</ul>
		{/if}
	</header>

	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{#if job}
		<div class="job-wrap">
			<JobProgress
				{job}
				onfinish={() => invalidate('app:plans')}
				onclose={() => (job = null)}
				onretry={(j: JobRead) => (job = j)}
			/>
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
				{#if !w.plainTitle}<h2>{w.focus}</h2>{/if}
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

	<Sheet bind:open={editOpen} title={m.block_change_goal()} plan>
		{#if editOpen && data.goals && data.rules}
			<PlanSheet
				mode="change"
				rules={data.rules}
				profile={data.profile}
				goals={data.goals}
				block={b}
				onchanged={() => (editOpen = false)}
				oncancel={() => (editOpen = false)}
			/>
		{/if}
	</Sheet>

	<Sheet bind:open={deleteOpen} title={m.block_delete()}>
		<p>{m.block_delete_text({ n: String(del?.drafts ?? b.plans.length) })}</p>
		{#if del?.confirm}
			<p class="warn">
				{m.block_delete_kept({ n: String(del.kept), sessions: String(b.logged_sessions) })}
			</p>
		{/if}
		{#snippet footer()}
			<Button onclick={() => (deleteOpen = false)}>{m.common_cancel()}</Button>
			<Button variant="danger" onclick={remove}>{m.block_delete()}</Button>
		{/snippet}
	</Sheet>
{/if}

<style>
	/* desktop only: the phone layout stays as it was */
	@media (min-width: 800px) {
		.summary.clamped {
			display: -webkit-box;
			-webkit-box-orient: vertical;
			-webkit-line-clamp: 3;
			line-clamp: 3;
			overflow: hidden;
		}
	}

	@media (max-width: 799px) {
		.more {
			display: none;
		}
	}

	.changes {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 4px;
		color: var(--text-2);
	}

	.more {
		border: 0;
		background: none;
		padding: 0;
		min-height: 0;
		color: var(--accent);
		font-size: 14px;
		cursor: pointer;
	}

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
