<script lang="ts">
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ApiError, api } from '#lib/api/client.js';
	import type { PlanRead } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import PlanView from '#lib/components/PlanView.svelte';
	import { label, levelLabel, modeLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	let updated = $state<PlanRead | null>(null);
	const plan = $derived(
		updated && data.plan.ok && updated.id === data.plan.data.id
			? updated
			: data.plan.ok
				? data.plan.data
				: null
	);
	let error = $state<string | null>(null);

	async function activate() {
		if (!plan) return;
		error = null;
		try {
			updated = await api.activatePlan(plan.id);
			await invalidate('app:plans');
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		}
	}

	async function remove() {
		if (!plan || !confirm(m.plan_delete_confirm())) return;
		error = null;
		try {
			await api.deletePlan(plan.id);
			await invalidate('app:plans');
			await goto(resolve('/plan'));
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		}
	}
</script>

<p><a href={resolve('/plan')}>← {m.plan_title()}</a></p>

{#if !data.plan.ok}
	<ErrorBox error={data.plan.error} />
{:else if plan}
	<header class="head">
		<h1>{m.plan_week_of({ date: plan.week_start })}</h1>
		<span class="badge {plan.status === 'active' ? 'ok' : plan.status === 'draft' ? 'warn' : ''}">
			{label('plan_status', plan.status)}
		</span>
	</header>
	<p class="muted small">
		{modeLabel(plan.inputs.goal_mode)} · {levelLabel(plan.inputs.level)} ·
		{m.plan_sessions_minutes({
			n: String(plan.inputs.sessions_per_week),
			min: String(plan.inputs.max_session_min)
		})} · {m.plan_rules({ version: plan.rules_version })}
	</p>
	<div class="actions">
		{#if plan.status !== 'active'}
			<button type="button" class="primary" onclick={activate}>{m.plan_activate()}</button>
		{/if}
		{#if plan.status === 'draft'}
			<button type="button" class="danger" onclick={remove}>{m.plan_delete()}</button>
		{/if}
	</div>
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	<PlanView {plan} onchange={(p: PlanRead) => (updated = p)} />
{/if}

<style>
	.head {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		flex-wrap: wrap;
	}

	.head h1 {
		margin: 0;
	}

	.actions {
		display: flex;
		gap: 0.5rem;
		margin-bottom: var(--gap);
	}
</style>
