<script lang="ts">
	// The generate form (shown in a Sheet from "Plan next week"). Defaults come from the profile.
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { Sparkles } from '@lucide/svelte';
	import { ApiError, api } from '../../api/client.js';
	import type { ParseNote, Profile, RulesContent, Weekday } from '../../api/types.js';
	import { label, labelWith, modeLabel } from '../../i18n.js';
	import { applyParsed, noteKey, type FormField } from '../../plans/parse.js';
	import { m } from '../../paraglide/messages.js';
	import {
		defaultWeekStart,
		generateBody,
		isMonday,
		layoutDays,
		daysSince,
		type GenerateForm
	} from '../../plans/form.js';
	import { WEEKDAYS } from '../../plans/view.js';
	import Button from '../ui/Button.svelte';
	import Chip from '../ui/Chip.svelte';

	let {
		rules,
		profile,
		weekStart,
		lastSession = null,
		admin = false,
		ondone
	}: {
		rules: RulesContent;
		profile: Profile | null;
		weekStart?: string;
		/** Date of the last completed session (TASK-010): pre-fills "days since". */
		lastSession?: string | null;
		/** TASK-012: admins see the "plan as if trained recently" test toggle. */
		admin?: boolean;
		ondone?: () => void;
	} = $props();

	let testSkip = $state(false);

	function initial(): GenerateForm {
		const sessions = profile?.sessions_per_week ?? 3;
		return {
			weekStart: weekStart ?? defaultWeekStart(new Date()),
			sessions,
			minutes: profile?.max_session_min ?? 60,
			goalMode: profile?.goal_mode ?? 'general_fitness',
			days: layoutDays(rules.templates.weekly_layouts, sessions),
			daysSince: '',
			unknownBreak: lastSession === null // "I don't know" only without any log
		};
	}

	let form = $state<GenerateForm>(initial());

	// Days since the last session = the first training day of the planned week minus the last
	// completed session; follows the week and days until the user types a number.
	let sinceEdited = $state(false);
	$effect(() => {
		if (lastSession === null || sinceEdited) return;
		const n = daysSince(lastSession, form.weekStart, form.days);
		if (n !== null) {
			form.daysSince = String(n);
			form.unknownBreak = false;
		}
	});
	let busy = $state(false);
	let error = $state<string | null>(null);

	// "Describe your week": the assistant pre-fills the form; the user still presses Generate.
	let describe = $state('');
	let filling = $state(false);
	let offline = $state(false);
	let notes = $state<ParseNote[]>([]);
	let changed = $state<FormField[]>([]);
	const isChanged = (f: FormField) => changed.includes(f);

	async function fillIn() {
		const text = describe.trim();
		if (!text) return;
		filling = true;
		offline = false;
		notes = [];
		changed = [];
		try {
			const res = await api.parseRequest(
				text,
				isMonday(form.weekStart) ? form.weekStart : undefined
			);
			if (res.source === 'unavailable') {
				offline = true;
				return;
			}
			const pre = applyParsed($state.snapshot(form), res.options, rules.templates.weekly_layouts);
			form = pre.form;
			changed = pre.changed;
			notes = res.notes;
		} catch {
			offline = true;
		} finally {
			filling = false;
		}
	}

	function noteText(n: ParseNote): string {
		return labelWith('parse_note', noteKey(n), n.params) ?? n.message;
	}

	function range(min: number, max: number, step = 1): number[] {
		const out = [];
		for (let n = min; n <= max; n += step) out.push(n);
		return out;
	}

	function setSessions(n: number) {
		form.sessions = n;
		form.days = layoutDays(rules.templates.weekly_layouts, n);
		changed = changed.filter((f) => f !== 'sessions' && f !== 'days');
	}

	function toggleDay(day: Weekday) {
		form.days = form.days.includes(day) ? form.days.filter((d) => d !== day) : [...form.days, day];
		changed = changed.filter((f) => f !== 'days');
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
			const plan = await api.generatePlan({
				...generateBody(form),
				...(admin && testSkip ? { test_skip_break: true } : {})
			});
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

<div class="describe">
	<label for="describe-week">{m.parse_label()}</label>
	<textarea
		id="describe-week"
		rows="2"
		maxlength="500"
		placeholder={m.parse_placeholder()}
		bind:value={describe}></textarea>
	<div class="describe-row">
		<Button
			onclick={fillIn}
			disabled={filling || !describe.trim()}
			aria-describedby="describe-help"
		>
			<Sparkles aria-hidden="true" />{filling ? m.parse_filling() : m.parse_fill()}
		</Button>
		<small id="describe-help" class="muted">{m.parse_help()}</small>
	</div>
	<div aria-live="polite">
		{#if offline}
			<p class="offline">{m.parse_offline()}</p>
		{:else if changed.length || notes.length}
			{#if changed.length}<p class="filled">{m.parse_filled()}</p>{/if}
			{#if notes.length}
				<ul class="notes">
					{#each notes as n, i (i)}<li>{noteText(n)}</li>{/each}
				</ul>
			{/if}
		{/if}
	</div>
</div>

<form class="gen" onsubmit={submit}>
	<label>
		<span>{m.plan_week_start()}</span>
		<input type="date" bind:value={form.weekStart} required />
	</label>
	<div class="two">
		<label class:changed={isChanged('sessions')}>
			<span>{m.profile_sessions_per_week()}</span>
			<select value={form.sessions} onchange={(e) => setSessions(Number(e.currentTarget.value))}>
				{#each range(rules.rule_set.inputs.sessions_per_week.min, rules.rule_set.inputs.sessions_per_week.max) as n (n)}
					<option value={n}>{n}</option>
				{/each}
			</select>
		</label>
		<label class:changed={isChanged('minutes')}>
			<span>{m.profile_max_session_min()}</span>
			<select bind:value={form.minutes}>
				{#each range(rules.rule_set.inputs.max_session_min.min, rules.rule_set.inputs.max_session_min.max, 5) as n (n)}
					<option value={n}>{m.profile_minutes({ n: String(n) })}</option>
				{/each}
			</select>
		</label>
	</div>
	<label class:changed={isChanged('goalMode')}>
		<span>{m.profile_goal_mode()}</span>
		<select bind:value={form.goalMode}>
			{#each rules.rule_set.goal_modes as mode (mode)}
				<option value={mode}>{modeLabel(mode)}</option>
			{/each}
		</select>
	</label>
	<fieldset class:changed={isChanged('days')}>
		<legend>{m.plan_days({ n: String(form.sessions) })}</legend>
		<div class="days">
			{#each WEEKDAYS as day (day)}
				<Chip shape="pill" selected={form.days.includes(day)} onclick={() => toggleDay(day)}>
					{label('weekday', day)}
				</Chip>
			{/each}
		</div>
	</fieldset>
	<fieldset class:changed={isChanged('daysSince')}>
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
				oninput={() => (sinceEdited = true)}
			/>
		{/if}
		<small class="muted">{m.plan_days_since_help()}</small>
	</fieldset>
	{#if admin}
		<label class="check">
			<input type="checkbox" bind:checked={testSkip} />
			{m.plan_test_skip_break()}
		</label>
		{#if testSkip}<small class="muted">{m.plan_test_skip_break_help()}</small>{/if}
	{/if}
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	<Button type="submit" variant="primary" block disabled={busy}>{m.plan_generate_submit()}</Button>
</form>

<style>
	.describe {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		padding-bottom: var(--space-4);
		margin-bottom: var(--space-4);
		border-bottom: 1px solid var(--border);
	}

	.describe label {
		font-weight: 600;
		font-size: 0.85rem;
		color: var(--text-2);
	}

	textarea {
		resize: vertical;
		min-height: 64px;
	}

	.describe-row {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-3);
	}

	.offline,
	.filled {
		margin: 0;
		font-size: 14px;
	}

	.offline {
		color: var(--muted);
	}

	.filled {
		color: var(--accent);
	}

	.notes {
		margin: 0;
		padding-left: 18px;
		font-size: 14px;
		color: var(--text-2);
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	/* a field the assistant filled in: accent bar on the left until the user changes it */
	.changed {
		box-shadow: -3px 0 0 var(--accent);
		padding-left: var(--space-2);
		border-radius: 2px;
	}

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
