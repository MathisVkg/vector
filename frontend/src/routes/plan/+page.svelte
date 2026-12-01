<script lang="ts">
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ApiError, api } from '#lib/api/client.js';
	import type { PlanRead, Weekday } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import PlanView from '#lib/components/PlanView.svelte';
	import { label, modeLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import {
		defaultWeekStart,
		generateBody,
		isMonday,
		layoutDays,
		type GenerateForm
	} from '#lib/plans/form.js';
	import { WEEKDAYS } from '#lib/plans/view.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	let current = $state<PlanRead | null>(null);
	const shown = $derived(current ?? (data.current.ok ? data.current.data : null));
	const rules = $derived(data.rules.ok ? data.rules.data : null);

	function initialForm(): GenerateForm {
		const p = data.me.ok ? data.me.data.profile : null;
		const sessions = p?.sessions_per_week ?? 3;
		const layouts = data.rules.ok ? data.rules.data.templates.weekly_layouts : {};
		return {
			weekStart: defaultWeekStart(new Date()),
			sessions,
			minutes: p?.max_session_min ?? 60,
			goalMode: p?.goal_mode ?? 'general_fitness',
			days: layoutDays(layouts, sessions),
			daysSince: '',
			unknownBreak: true
		};
	}

	let form = $state<GenerateForm>(initialForm());
	let busy = $state(false);
	let error = $state<string | null>(null);

	function range(min: number, max: number, step = 1): number[] {
		const out = [];
		for (let n = min; n <= max; n += step) out.push(n);
		return out;
	}

	function setSessions(n: number) {
		form.sessions = n;
		if (rules) form.days = layoutDays(rules.templates.weekly_layouts, n);
	}

	function toggleDay(day: Weekday) {
		form.days = form.days.includes(day) ? form.days.filter((d) => d !== day) : [...form.days, day];
	}

	function explain(err: unknown): string {
		if (!(err instanceof ApiError)) return String(err);
		if (err.detail?.includes('PLAN_REJECTED')) {
			return err.detail.includes('time_budget') ? m.plan_rejected_time() : m.plan_rejected_volume();
		}
		return err.detail ?? err.message;
	}

	async function generate(event: SubmitEvent) {
		event.preventDefault();
		error = null;
		if (!isMonday(form.weekStart)) {
			error = m.plan_week_not_monday();
			return;
		}
		if (form.days.length !== form.sessions) {
			error = m.plan_pick_days({ n: String(form.sessions) });
			return;
		}
		busy = true;
		try {
			const plan = await api.generatePlan(generateBody(form));
			await invalidate('app:plans');
			await goto(resolve('/plan/[id]', { id: String(plan.id) }));
		} catch (err) {
			error = explain(err);
		} finally {
			busy = false;
		}
	}
</script>

<h1>{m.plan_title()}</h1>

<section>
	<h2>{m.plan_this_week()}</h2>
	{#if shown}
		<p class="muted small">
			{m.plan_week_of({ date: shown.week_start })} · {modeLabel(shown.inputs.goal_mode)}
			· <a href={resolve('/plan/[id]', { id: String(shown.id) })}>{m.plan_open()}</a>
		</p>
		<PlanView plan={shown} onchange={(p: PlanRead) => (current = p)} />
	{:else if !data.current.ok && data.current.error.status !== 404}
		<ErrorBox error={data.current.error} />
	{:else}
		<p class="card muted">{m.plan_none_active()}</p>
	{/if}
</section>

<section class="card">
	<h2>{m.plan_generate()}</h2>
	{#if !rules && !data.rules.ok}<ErrorBox error={data.rules.error} />{/if}
	{#if rules}
		<form class="gen" onsubmit={generate}>
			<label>
				<span>{m.plan_week_start()}</span>
				<input type="date" bind:value={form.weekStart} required />
			</label>
			<label>
				<span>{m.profile_sessions_per_week()}</span>
				<select value={form.sessions} onchange={(e) => setSessions(Number(e.currentTarget.value))}>
					{#each range(rules.rule_set.inputs.sessions_per_week.min, rules.rule_set.inputs.sessions_per_week.max) as n (n)}
						<option value={n}>{n}</option>
					{/each}
				</select>
			</label>
			<label>
				<span>{m.profile_max_session_min()}</span>
				<select bind:value={form.minutes}>
					{#each range(rules.rule_set.inputs.max_session_min.min, rules.rule_set.inputs.max_session_min.max, 5) as n (n)}
						<option value={n}>{m.profile_minutes({ n: String(n) })}</option>
					{/each}
				</select>
			</label>
			<label>
				<span>{m.profile_goal_mode()}</span>
				<select bind:value={form.goalMode}>
					{#each rules.rule_set.goal_modes as mode (mode)}
						<option value={mode}>{modeLabel(mode)}</option>
					{/each}
				</select>
			</label>
			<fieldset class="days">
				<legend>{m.plan_days({ n: String(form.sessions) })}</legend>
				{#each WEEKDAYS as day (day)}
					<label class="day">
						<input
							type="checkbox"
							checked={form.days.includes(day)}
							onchange={() => toggleDay(day)}
						/>
						{label('weekday', day)}
					</label>
				{/each}
			</fieldset>
			<fieldset>
				<legend>{m.plan_days_since()}</legend>
				<label class="check">
					<input type="checkbox" bind:checked={form.unknownBreak} />
					{m.plan_days_since_unknown()}
				</label>
				{#if !form.unknownBreak}
					<input type="text" inputmode="numeric" placeholder="3" bind:value={form.daysSince} />
				{/if}
				<small class="muted">{m.plan_days_since_help()}</small>
			</fieldset>
			{#if error}<p class="form-error" role="alert">{error}</p>{/if}
			<div>
				<button type="submit" class="primary" disabled={busy}>{m.plan_generate_submit()}</button>
			</div>
		</form>
	{/if}
</section>

<section class="card">
	<h2>{m.plan_list()}</h2>
	{#if !data.plans.ok}
		<ErrorBox error={data.plans.error} />
	{:else if data.plans.data.length === 0}
		<p class="muted">{m.plan_list_empty()}</p>
	{:else}
		<ul class="plans">
			{#each data.plans.data as p (p.id)}
				<li>
					<a href={resolve('/plan/[id]', { id: String(p.id) })}>
						{m.plan_week_of({ date: p.week_start })}
					</a>
					<span class="badge {p.status === 'active' ? 'ok' : p.status === 'draft' ? 'warn' : ''}">
						{label('plan_status', p.status)}
					</span>
					<span class="muted small">{modeLabel(p.goal_mode)} · {p.sessions}×</span>
				</li>
			{/each}
		</ul>
	{/if}
</section>

<style>
	.gen {
		display: grid;
		gap: 0.8rem;
		max-width: 32rem;
	}

	.gen label {
		display: flex;
		flex-direction: column;
		gap: 0.2rem;
	}

	fieldset {
		border: none;
		padding: 0;
		margin: 0;
	}

	legend {
		font-weight: 600;
		font-size: 0.9rem;
		margin-bottom: 0.3rem;
	}

	.days {
		display: flex;
		flex-wrap: wrap;
		gap: 0.25rem 0.75rem;
	}

	.gen .day,
	.gen .check {
		flex-direction: row;
		align-items: center;
		gap: 0.35rem;
	}

	.plans {
		list-style: none;
		padding: 0;
		margin: 0;
	}

	.plans li {
		display: flex;
		flex-wrap: wrap;
		gap: 0.25rem 0.75rem;
		align-items: center;
		padding: 0.4rem 0;
		border-bottom: 1px solid var(--border);
	}
</style>
