<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { CalendarDays, ChevronRight, History, Layers, Mountain, Trash2 } from '@lucide/svelte';
	import { api, ApiError } from '#lib/api/client.js';
	import type { JobRead, PlanListItem } from '#lib/api/types.js';
	import JobProgress from '#lib/components/plan/JobProgress.svelte';
	import PlanSheet from '#lib/components/plan/PlanSheet.svelte';
	import { blockView, jobActive, shownJob } from '#lib/plans/assistant.js';
	import DeletePlanSheet from '#lib/components/plan/DeletePlanSheet.svelte';
	import IconButton from '#lib/components/ui/IconButton.svelte';
	import { suggestClimbingMode } from '#lib/plans/delete.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import PlanColumns from '#lib/components/plan/PlanColumns.svelte';
	import PlanHeader from '#lib/components/plan/PlanHeader.svelte';
	import VolumeBars from '#lib/components/plan/VolumeBars.svelte';
	import Badge from '#lib/components/ui/Badge.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import EmptyState from '#lib/components/ui/EmptyState.svelte';
	import Sheet from '#lib/components/ui/Sheet.svelte';
	import { goalLabel, goalOrModeLabel, label } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { localIsoDate } from '#lib/today.js';
	import { dayMonth, readyBlockWeek } from '#lib/plans/view.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const current = $derived(data.current.ok ? data.current.data : null);
	const rules = $derived(data.rules.ok ? data.rules.data : null);
	const goals = $derived(data.goals.ok ? data.goals.data : null);
	const profile = $derived(data.me.ok ? data.me.data.profile : null);
	// TASK-012: the admin-only test toggle ("plan as if trained recently")
	const admin = $derived(data.me.ok && data.me.data.is_superuser);
	const today = localIsoDate(new Date());

	// §7: never switched automatically, only suggested
	const suggestClimbing = $derived(
		suggestClimbingMode(profile?.goal_mode ?? null, data.activities, today)
	);

	// TASK-014: one "Plan" button (week or block); an active block plans its next week on its card
	let sheetOpen = $state(false);
	let job = $state<JobRead | null>(null);
	let dismissed = $state<number[]>([]);
	$effect(() => {
		const j = shownJob(data.latestJob);
		if (!j || job || dismissed.includes(j.id)) return;
		job = j;
	});
	function started(j: JobRead) {
		sheetOpen = false;
		job = j;
	}
	function closed(j: JobRead) {
		dismissed = [...dismissed, j.id];
		job = null;
	}

	const block = $derived(data.activeBlock);
	const ready = $derived(current ? null : readyBlockWeek(block));
	let activating = $state(false);
	let activateError = $state<string | null>(null);
	async function activateReady() {
		if (!ready) return;
		activating = true;
		activateError = null;
		try {
			await api.activatePlan(ready.plan_id);
			await invalidate('app:plans');
		} catch (err) {
			activateError = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		} finally {
			activating = false;
		}
	}
	const blockNext = $derived(block ? blockView(block).next : null);
	const blockGoal = $derived(
		block ? goalLabel(block.goal_id ?? goals?.default_goal ?? 'general_fitness') : ''
	);
	let weekError = $state<string | null>(null);
	let weekBusy = $state(false);
	async function planBlockWeek() {
		if (!block) return;
		weekBusy = true;
		weekError = null;
		try {
			started(await api.nextBlockWeek(block.id));
		} catch (err) {
			weekError =
				err instanceof ApiError && (err.detail ?? '').includes('JOB_RUNNING')
					? m.block_job_running()
					: String(err instanceof ApiError ? err.detail || err.message : err);
		} finally {
			weekBusy = false;
		}
	}

	let deleting = $state<PlanListItem | null>(null);
	let deleteOpen = $state(false);
	function askDelete(p: PlanListItem) {
		deleting = p;
		deleteOpen = true;
	}
</script>

{#snippet planButton()}
	<Button
		variant="primary"
		onclick={() => (sheetOpen = true)}
		disabled={!rules || !goals || jobActive(job)}
	>
		{m.sheet_plan()}
	</Button>
{/snippet}

{#if suggestClimbing}
	<aside class="suggest" aria-label={m.climbing_suggest_title()}>
		<Mountain aria-hidden="true" />
		<div>
			<strong>{m.climbing_suggest_title()}</strong>
			<p>{m.climbing_suggest_text()}</p>
		</div>
		<Button href={resolve('/profile')}>{m.climbing_suggest_action()}</Button>
	</aside>
{/if}

{#if job}
	<div class="job-wrap">
		<JobProgress
			{job}
			onfinish={() => invalidate('app:plans')}
			onclose={closed}
			onretry={(j: JobRead) => (job = j)}
		/>
	</div>
{/if}

{#if block}
	<section class="block-card" aria-label={m.block_card_title()}>
		<Layers aria-hidden="true" />
		<div>
			<strong>{m.block_card_title()} · {blockGoal}</strong>
			<p class="muted small">
				{m.block_card_progress({ n: String(block.plans.length), total: String(block.weeks) })}
			</p>
			{#if weekError}<p class="form-error" role="alert">{weekError}</p>{/if}
		</div>
		<div class="row">
			<Button href={resolve('/blocks/[id]', { id: String(block.id) })}>{m.block_open()}</Button>
			{#if blockNext !== null}
				<Button variant="primary" onclick={planBlockWeek} disabled={weekBusy || jobActive(job)}>
					{m.block_plan_week({ n: String(blockNext) })}
				</Button>
			{/if}
		</div>
	</section>
{/if}

{#if current}
	<PlanHeader plan={current}>
		{#snippet actions()}
			<Button href={resolve('/plan/[id]', { id: String(current.id) })}>
				{m.plan_open_cards()}
			</Button>
			{@render planButton()}
		{/snippet}
	</PlanHeader>
	<div class="stack">
		<PlanColumns plan={current} {today} />
		<VolumeBars volume={current.volume} />
	</div>
{:else}
	<div class="page-head">
		<h1>{m.plan_title()}</h1>
		<div class="row">{@render planButton()}</div>
	</div>
	{#if !data.current.ok && data.current.error.status !== 404}
		<ErrorBox error={data.current.error} />
	{:else}
		{#if ready}
			<!-- TASK-015: the block's draft week instead of "no plan" -->
			<section class="ready-card" aria-labelledby="ready-title">
				<CalendarDays aria-hidden="true" />
				<div>
					<strong id="ready-title">
						{m.plan_block_week_ready({ n: String(ready.week_index) })}
					</strong>
					<p class="muted small">{m.plan_week_of({ date: dayMonth(ready.week_start) })}</p>
					{#if activateError}<p class="form-error" role="alert">{activateError}</p>{/if}
				</div>
				<div class="row">
					<Button href={resolve('/plan/[id]', { id: String(ready.plan_id) })}>
						{m.block_open_week()}
					</Button>
					<Button variant="primary" onclick={activateReady} disabled={activating}>
						{m.plan_activate()}
					</Button>
				</div>
			</section>
		{:else}
			<EmptyState title={m.plan_none_title()} text={m.plan_none_active()}>
				{#snippet icon()}<CalendarDays />{/snippet}
			</EmptyState>
		{/if}
	{/if}
{/if}

<section class="plans">
	<div class="plans-head">
		<h2>{m.plan_list()}</h2>
		<Button variant="ghost" href={resolve('/history')}>
			<History aria-hidden="true" />{m.history_title()}
		</Button>
	</div>
	{#if !data.plans.ok}
		<ErrorBox error={data.plans.error} />
	{:else if data.plans.data.length === 0}
		<p class="muted">{m.plan_list_empty()}</p>
	{:else}
		<ul>
			{#each data.plans.data as p (p.id)}
				<li class="plan-row">
					<a href={resolve('/plan/[id]', { id: String(p.id) })}>
						<span class="when">{m.plan_week_of({ date: dayMonth(p.week_start) })}</span>
						<Badge
							tone={p.status === 'active' ? 'accent' : p.status === 'draft' ? 'warn' : 'neutral'}
						>
							{label('plan_status', p.status)}
						</Badge>
						<span class="muted small meta">
							{goalOrModeLabel(p.goal_id, p.goal_mode)} · {p.sessions}×
						</span>
						{#if p.logged_sessions}
							<span class="muted small">{m.plan_logged({ n: String(p.logged_sessions) })}</span>
						{/if}
						<ChevronRight aria-hidden="true" class="chev" />
					</a>
					<IconButton
						label={m.plan_delete_named({ date: dayMonth(p.week_start) })}
						onclick={() => askDelete(p)}
					>
						<Trash2 aria-hidden="true" />
					</IconButton>
				</li>
			{/each}
		</ul>
	{/if}
</section>

{#if !data.rules.ok}<ErrorBox error={data.rules.error} />{/if}
{#if !data.goals.ok}<ErrorBox error={data.goals.error} />{/if}
{#if rules && goals}
	<Sheet bind:open={sheetOpen} title={m.sheet_title()} wide>
		{#if sheetOpen}
			<PlanSheet
				{rules}
				{profile}
				{goals}
				lastSession={data.lastSession}
				{admin}
				assistant={data.assistant}
				onstarted={started}
			/>
		{/if}
	</Sheet>
{/if}

<DeletePlanSheet bind:open={deleteOpen} plan={deleting} ondeleted={() => invalidate('app:plans')} />

<style>
	.plans {
		margin-top: var(--space-6);
	}

	.job-wrap {
		margin-bottom: var(--space-4);
	}

	.block-card,
	.ready-card {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		flex-wrap: wrap;
		padding: var(--space-3) var(--space-4);
		margin-bottom: var(--space-4);
		border-radius: var(--radius-card);
		border: 1px solid var(--border);
		background: var(--surface);
	}

	.block-card > div:first-of-type,
	.ready-card > div:first-of-type {
		flex: 1;
		min-width: 12rem;
	}

	.block-card p,
	.ready-card p {
		margin: 2px 0 0;
	}

	.block-card :global(svg),
	.ready-card > :global(svg) {
		width: 20px;
		height: 20px;
		color: var(--accent);
	}

	.plans-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
	}

	.plan-row {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.plan-row a {
		flex: 1;
	}

	.suggest {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		flex-wrap: wrap;
		padding: var(--space-3) var(--space-4);
		margin-bottom: var(--space-4);
		border-radius: var(--radius-card);
		border: 1px solid var(--accent);
		background: var(--accent-soft);
	}

	.suggest div {
		flex: 1;
		min-width: 12rem;
	}

	.suggest p {
		margin: 2px 0 0;
		color: var(--text-2);
		font-size: 14px;
	}

	.suggest :global(svg) {
		width: 20px;
		height: 20px;
		color: var(--accent);
	}

	.plans ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.plans a {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		padding: var(--space-3) 14px;
		min-height: var(--touch);
		border-radius: 14px;
		background: var(--surface);
		border: 1px solid var(--border);
		color: var(--text);
		text-decoration: none;
		flex-wrap: wrap;
	}

	.plans a:hover {
		border-color: var(--border-strong);
		color: var(--text);
	}

	.when {
		font-weight: 600;
	}

	.meta {
		margin-left: auto;
	}

	.plans :global(.chev) {
		width: 16px;
		height: 16px;
		color: var(--faint);
	}
</style>
