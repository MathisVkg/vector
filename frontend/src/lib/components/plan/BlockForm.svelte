<script lang="ts">
	// "Plan a block (assistant)" and "Compare planners" (TASK-011): a goal plus the usual
	// options, pre-filled from the profile; "Fill in" uses the TASK-009 parse on the goal text.
	import { Sparkles } from '@lucide/svelte';
	import { ApiError, api } from '../../api/client.js';
	import type { JobRead, Profile, RulesContent, Weekday } from '../../api/types.js';
	import { label, modeLabel } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import {
		defaultWeekStart,
		generateBody,
		isMonday,
		layoutDays,
		type GenerateForm
	} from '../../plans/form.js';
	import { applyParsed } from '../../plans/parse.js';
	import { WEEKDAYS } from '../../plans/view.js';
	import Button from '../ui/Button.svelte';
	import Chip from '../ui/Chip.svelte';

	let {
		mode,
		rules,
		profile,
		onstarted
	}: {
		mode: 'block' | 'compare';
		rules: RulesContent;
		profile: Profile | null;
		onstarted: (job: JobRead) => void;
	} = $props();

	function initial(): GenerateForm {
		const sessions = profile?.sessions_per_week ?? 3;
		return {
			weekStart: defaultWeekStart(new Date()),
			sessions,
			minutes: profile?.max_session_min ?? 60,
			goalMode: profile?.goal_mode ?? 'general_fitness',
			days: layoutDays(rules.templates.weekly_layouts, sessions),
			daysSince: '',
			unknownBreak: true
		};
	}

	let form = $state<GenerateForm>(initial());
	let goal = $state('');
	let busy = $state(false);
	let filling = $state(false);
	let error = $state<string | null>(null);

	function range(min: number, max: number, step = 1): number[] {
		const out = [];
		for (let n = min; n <= max; n += step) out.push(n);
		return out;
	}

	function toggleDay(day: Weekday) {
		form.days = form.days.includes(day) ? form.days.filter((d) => d !== day) : [...form.days, day];
	}

	async function fillIn() {
		if (!goal.trim()) return;
		filling = true;
		try {
			const res = await api.parseRequest(goal.trim(), form.weekStart);
			if (res.source === 'llm') {
				form = applyParsed($state.snapshot(form), res.options, rules.templates.weekly_layouts).form;
			}
		} catch {
			// the options stay as they are
		} finally {
			filling = false;
		}
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		error = null;
		if (mode === 'block' && goal.trim().length < 3) {
			error = m.block_goal_needed();
			return;
		}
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
			const body = { ...generateBody(form), goal: goal.trim() || null };
			const job =
				mode === 'block'
					? await api.startBlock({ ...body, goal: goal.trim() })
					: await api.comparePlans(body);
			onstarted(job);
		} catch (err) {
			error =
				err instanceof ApiError && err.detail?.includes('JOB_RUNNING')
					? m.block_job_running()
					: err instanceof ApiError
						? (err.detail ?? err.message)
						: String(err);
		} finally {
			busy = false;
		}
	}
</script>

<form class="block-form" onsubmit={submit}>
	<label>
		<span>{mode === 'block' ? m.block_goal() : m.compare_goal()}</span>
		<textarea rows="3" maxlength="1000" placeholder={m.block_goal_placeholder()} bind:value={goal}
		></textarea>
	</label>
	<div>
		<Button onclick={fillIn} disabled={filling || !goal.trim()}>
			<Sparkles aria-hidden="true" />{filling ? m.parse_filling() : m.block_fill()}
		</Button>
	</div>
	<label>
		<span>{m.plan_week_start()}</span>
		<input type="date" bind:value={form.weekStart} required />
	</label>
	<div class="two">
		<label>
			<span>{m.profile_sessions_per_week()}</span>
			<select
				value={form.sessions}
				onchange={(e) => {
					form.sessions = Number(e.currentTarget.value);
					form.days = layoutDays(rules.templates.weekly_layouts, form.sessions);
				}}
			>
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
			{#each rules.rule_set.goal_modes as gm (gm)}
				<option value={gm}>{modeLabel(gm)}</option>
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
	<p class="muted small">{mode === 'block' ? m.block_help() : m.compare_help()}</p>
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	<Button type="submit" variant="primary" block disabled={busy}>
		{mode === 'block' ? m.block_start() : m.compare_start()}
	</Button>
</form>

<style>
	.block-form {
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

	textarea {
		resize: vertical;
	}

	p {
		margin: 0;
	}
</style>
