<script lang="ts">
	import { resolve } from '$app/paths';
	import { CalendarDays, ChevronRight } from '@lucide/svelte';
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
	const today = localIsoDate(new Date());
</script>

{#snippet planNext()}
	<Button variant="primary" onclick={() => (generating = true)} disabled={!rules}>
		{m.plan_next_week()}
	</Button>
{/snippet}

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
	<h2>{m.plan_list()}</h2>
	{#if !data.plans.ok}
		<ErrorBox error={data.plans.error} />
	{:else if data.plans.data.length === 0}
		<p class="muted">{m.plan_list_empty()}</p>
	{:else}
		<ul>
			{#each data.plans.data as p (p.id)}
				<li>
					<a href={resolve('/plan/[id]', { id: String(p.id) })}>
						<span class="when">{m.plan_week_of({ date: p.week_start })}</span>
						<Badge
							tone={p.status === 'active' ? 'accent' : p.status === 'draft' ? 'warn' : 'neutral'}
						>
							{label('plan_status', p.status)}
						</Badge>
						<span class="muted small meta">{modeLabel(p.goal_mode)} · {p.sessions}×</span>
						<ChevronRight aria-hidden="true" class="chev" />
					</a>
				</li>
			{/each}
		</ul>
	{/if}
</section>

{#if !data.rules.ok}<ErrorBox error={data.rules.error} />{/if}
{#if rules}
	<Sheet bind:open={generating} title={m.plan_generate()}>
		<GenerateForm {rules} {profile} ondone={() => (generating = false)} />
	</Sheet>
{/if}

<style>
	.plans {
		margin-top: var(--space-6);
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
