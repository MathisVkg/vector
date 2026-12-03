<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { CalendarDays, ChevronRight, History, Mountain, Sparkles, Trash2 } from '@lucide/svelte';
	import type { JobRead, PlanListItem } from '#lib/api/types.js';
	import BlockForm from '#lib/components/plan/BlockForm.svelte';
	import JobProgress from '#lib/components/plan/JobProgress.svelte';
	import { jobActive } from '#lib/plans/assistant.js';
	import DeletePlanSheet from '#lib/components/plan/DeletePlanSheet.svelte';
	import IconButton from '#lib/components/ui/IconButton.svelte';
	import { suggestClimbingMode } from '#lib/plans/delete.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import GenerateForm from '#lib/components/plan/GenerateForm.svelte';
	import PlanColumns from '#lib/components/plan/PlanColumns.svelte';
	import PlanHeader from '#lib/components/plan/PlanHeader.svelte';
	import VolumeBars from '#lib/components/plan/VolumeBars.svelte';
	import Badge from '#lib/components/ui/Badge.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import EmptyState from '#lib/components/ui/EmptyState.svelte';
	import Sheet from '#lib/components/ui/Sheet.svelte';
	import { label, modeLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { localIsoDate } from '#lib/today.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	let generating = $state(false);
	const current = $derived(data.current.ok ? data.current.data : null);
	const rules = $derived(data.rules.ok ? data.rules.data : null);
	const profile = $derived(data.me.ok ? data.me.data.profile : null);
	// TASK-012: the admin-only test toggle ("plan as if trained recently")
	const admin = $derived(data.me.ok && data.me.data.is_superuser);
	const today = localIsoDate(new Date());

	// §7: never switched automatically, only suggested
	const suggestClimbing = $derived(
		suggestClimbingMode(profile?.goal_mode ?? null, data.activities, today)
	);

	// TASK-011: assistant blocks and compare mode run as background jobs
	let blockOpen = $state(false);
	let compareOpen = $state(false);
	let goalOpen = $state(false); // TASK-012: one week with the strategist
	let job = $state<JobRead | null>(null);
	// show the latest job while it runs, or for 10 minutes after it finished
	$effect(() => {
		const j = data.latestJob;
		if (!j || job) return;
		const recent = j.finished_at && Date.now() - Date.parse(j.finished_at) < 10 * 60_000;
		if (jobActive(j) || recent) job = j;
	});
	function started(j: JobRead) {
		blockOpen = false;
		compareOpen = false;
		goalOpen = false;
		job = j;
	}

	let deleting = $state<PlanListItem | null>(null);
	let deleteOpen = $state(false);
	function askDelete(p: PlanListItem) {
		deleting = p;
		deleteOpen = true;
	}
</script>

{#snippet planNext()}
	<Button variant="primary" onclick={() => (generating = true)} disabled={!rules}>
		{m.plan_next_week()}
	</Button>
	{#if data.assistant}
		<Button onclick={() => (goalOpen = true)} disabled={!rules || jobActive(job)}>
			<Sparkles aria-hidden="true" />{m.goal_action()}
		</Button>
		<Button onclick={() => (blockOpen = true)} disabled={!rules || jobActive(job)}>
			<Sparkles aria-hidden="true" />{m.block_action()}
		</Button>
		<Button
			variant="ghost"
			onclick={() => (compareOpen = true)}
			disabled={!rules || jobActive(job)}
		>
			{m.compare_action()}
		</Button>
	{/if}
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

{#if !data.assistant}
	<p class="muted small assistant-off">{m.block_assistant_off()}</p>
{/if}

{#if job}
	<div class="job-wrap">
		<JobProgress {job} onfinish={() => invalidate('app:plans')} />
	</div>
{/if}

{#if current}
	<PlanHeader plan={current}>
		{#snippet actions()}
			<Button href={resolve('/plan/[id]', { id: String(current.id) })}>
				{m.plan_open_cards()}
			</Button>
			{@render planNext()}
		{/snippet}
	</PlanHeader>
	<div class="stack">
		<PlanColumns plan={current} {today} />
		<VolumeBars volume={current.volume} />
	</div>
{:else}
	<div class="page-head">
		<h1>{m.plan_title()}</h1>
		<div class="row">{@render planNext()}</div>
	</div>
	{#if !data.current.ok && data.current.error.status !== 404}
		<ErrorBox error={data.current.error} />
	{:else}
		<EmptyState title={m.plan_none_title()} text={m.plan_none_active()}>
			{#snippet icon()}<CalendarDays />{/snippet}
		</EmptyState>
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
						<span class="when">{m.plan_week_of({ date: p.week_start })}</span>
						<Badge
							tone={p.status === 'active' ? 'accent' : p.status === 'draft' ? 'warn' : 'neutral'}
						>
							{label('plan_status', p.status)}
						</Badge>
						<span class="muted small meta">{modeLabel(p.goal_mode)} · {p.sessions}×</span>
						{#if p.logged_sessions}
							<span class="muted small">{m.plan_logged({ n: String(p.logged_sessions) })}</span>
						{/if}
						<ChevronRight aria-hidden="true" class="chev" />
					</a>
					<IconButton
						label={m.plan_delete_named({ date: p.week_start })}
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
{#if rules}
	<Sheet bind:open={generating} title={m.plan_generate()}>
		<GenerateForm
			{rules}
			{profile}
			lastSession={data.lastSession}
			{admin}
			ondone={() => (generating = false)}
		/>
	</Sheet>
{/if}

{#if rules}
	<Sheet bind:open={blockOpen} title={m.block_title()}>
		<BlockForm mode="block" {rules} {profile} {admin} onstarted={started} />
	</Sheet>
	<Sheet bind:open={compareOpen} title={m.compare_title()}>
		<BlockForm mode="compare" {rules} {profile} {admin} onstarted={started} />
	</Sheet>
	<Sheet bind:open={goalOpen} title={m.goal_title()}>
		<BlockForm mode="goal" {rules} {profile} {admin} onstarted={started} />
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

	.assistant-off {
		margin: 0 0 var(--space-3);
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
