<script lang="ts">
	// The generate form (shown in a Sheet from "Plan next week"). Defaults come from the profile.
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ApiError, api } from '../../api/client.js';
	import type { Profile, RulesContent, Weekday } from '../../api/types.js';
	import { label, modeLabel } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import {
		defaultWeekStart,
		generateBody,
		isMonday,
		layoutDays,
		type GenerateForm
	} from '../../plans/form.js';
	import { WEEKDAYS } from '../../plans/view.js';
	import Button from '../ui/Button.svelte';
	import Chip from '../ui/Chip.svelte';

	let {
		rules,
		profile,
		weekStart,
		ondone
	}: {
		rules: RulesContent;
		profile: Profile | null;
		weekStart?: string;
		ondone?: () => void;
	} = $props();

	function initial(): GenerateForm {
		const sessions = profile?.sessions_per_week ?? 3;
		return {
			weekStart: weekStart ?? defaultWeekStart(new Date()),
			sessions,
			minutes: profile?.max_session_min ?? 60,
			goalMode: profile?.goal_mode ?? 'general_fitness',
			days: layoutDays(rules.templates.weekly_layouts, sessions),
			daysSince: '',
			unknownBreak: true
		};
	}

	let form = $state<GenerateForm>(initial());
	let busy = $state(false);
	let error = $state<string | null>(null);

	function range(min: number, max: number, step = 1): number[] {
		const out = [];
		for (let n = min; n <= max; n += step) out.push(n);
		return out;
	}

	function setSessions(n: number) {
		form.sessions = n;
		form.days = layoutDays(rules.templates.weekly_layouts, n);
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

	async function submit(event: SubmitEvent) {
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
			ondone?.();
			await goto(resolve('/plan/[id]', { id: String(plan.id) }));
		} catch (err) {
			error = explain(err);
		} finally {
			busy = false;
		}
	}
</script>

<form class="gen" onsubmit={submit}>
	<label>
		<span>{m.plan_week_start()}</span>
		<input type="date" bind:value={form.weekStart} required />
	</label>
	<div class="two">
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
	</div>
	<label>
		<span>{m.profile_goal_mode()}</span>
		<select bind:value={form.goalMode}>
			{#each rules.rule_set.goal_modes as mode (mode)}
				<option value={mode}>{modeLabel(mode)}</option>
			{/each}
		</select>
	</label>
	<fieldset>
		<legend>{m.plan_days({ n: String(form.sessions) })}</legend>
		<div class="days">
			{#each WEEKDAYS as day (day)}
				<Chip shape="pill" selected={form.days.includes(day)} onclick={() => toggleDay(day)}>
					{label('weekday', day)}
				</Chip>
			{/each}
		</div>
	</fieldset>
	<fieldset>
		<legend>{m.plan_days_since()}</legend>
		<label class="check">
			<input type="checkbox" bind:checked={form.unknownBreak} />
			{m.plan_days_since_unknown()}
		</label>
		{#if !form.unknownBreak}
			<input
				type="text"
				inputmode="numeric"
				placeholder="3"
				aria-label={m.plan_days_since()}
				bind:value={form.daysSince}
			/>
		{/if}
		<small class="muted">{m.plan_days_since_help()}</small>
	</fieldset>
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	<Button type="submit" variant="primary" block disabled={busy}>{m.plan_generate_submit()}</Button>
</form>

<style>
	.gen {
		display: grid;
		gap: var(--space-4);
	}

	label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.two {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: var(--space-3);
	}

	fieldset {
		border: none;
		padding: 0;
		margin: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	legend {
		font-weight: 600;
		font-size: 0.85rem;
		color: var(--text-2);
		margin-bottom: var(--space-2);
	}

	.days {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.check {
		flex-direction: row;
		align-items: center;
		gap: var(--space-2);
		min-height: var(--touch);
	}
</style>
