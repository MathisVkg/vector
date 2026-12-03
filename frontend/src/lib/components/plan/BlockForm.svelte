<script lang="ts">
	// "Plan a block (assistant)" and "Compare planners" (TASK-011): a goal plus the usual
	// options, pre-filled from the profile; "Fill in" uses the TASK-009 parse on the goal text.
	// TASK-012 / 013: blocks and "goal" use the strategist (the assistant planner was removed).
	// They first ask for the strategy (a job), show the review card, and plan on "Confirm and
	// plan". Compare mode picks its columns (Rules, Strategist). Admins can plan "as if trained
	// recently" (test plans).
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { Sparkles } from '@lucide/svelte';
	import { ApiError, api } from '../../api/client.js';
	import type {
		CompareColumn,
		JobRead,
		PlanStrategy,
		Profile,
		RulesContent,
		Weekday
	} from '../../api/types.js';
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
	import { COMPARE_COLUMNS, toggleColumn } from '../../plans/strategy.js';
	import Button from '../ui/Button.svelte';
	import Chip from '../ui/Chip.svelte';
	import JobProgress from './JobProgress.svelte';
	import StrategyReview from './StrategyReview.svelte';

	let {
		mode,
		rules,
		profile,
		admin = false,
		onstarted
	}: {
		mode: 'block' | 'compare' | 'goal';
		rules: RulesContent;
		profile: Profile | null;
		admin?: boolean;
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
	// TASK-012
	let columns = $state<CompareColumn[]>([...COMPARE_COLUMNS]);
	let testSkip = $state(false);
	let strategyJob = $state<JobRead | null>(null);
	let strategy = $state<PlanStrategy | null>(null);
	// TASK-013: the review waits with its job (24 h); closing the sheet keeps it
	let pendingId = $state<number | null>(null);
	let saveTimer: ReturnType<typeof setTimeout> | undefined;
	const usesStrategy = $derived(mode !== 'compare');

	/** Show a strategy job's review, with the goal and the options it was asked with. */
	function showPending(job: JobRead) {
		const s = job.result?.strategy;
		if (!s) return;
		const r = job.request;
		if (typeof r.goal === 'string') goal = r.goal;
		if (typeof r.week_start === 'string') form.weekStart = r.week_start;
		if (typeof r.sessions_per_week === 'number') form.sessions = r.sessions_per_week;
		if (typeof r.max_session_min === 'number') form.minutes = r.max_session_min;
		if (Array.isArray(r.days)) form.days = r.days as Weekday[];
		if (typeof r.days_since_last_session === 'number') {
			form.daysSince = String(r.days_since_last_session);
			form.unknownBreak = false;
		}
		testSkip = Boolean(r.test_skip_break);
		pendingId = job.id;
		strategy = s;
	}

	onMount(async () => {
		if (!usesStrategy) return;
		try {
			const job = await api.pendingStrategy();
			if (job && !strategy && !strategyJob) showPending(job);
		} catch {
			// no pending review shown; the form works as usual
		}
	});

	/** Card edits are kept with the pending review (debounced). */
	function keepEdits(s: PlanStrategy) {
		const id = pendingId;
		if (id === null) return;
		clearTimeout(saveTimer);
		saveTimer = setTimeout(() => {
			api.saveStrategyEdits(id, s).catch(() => {
				// the edits still apply on confirm; only a reload would lose them
			});
		}, 500);
	}

	async function discard() {
		const id = pendingId;
		clearTimeout(saveTimer);
		strategy = null;
		pendingId = null;
		if (id !== null) {
			try {
				await api.discardStrategy(id);
			} catch (err) {
				failed(err);
			}
		}
	}

	function columnLabel(c: CompareColumn): string {
		return c === 'rules' ? m.compare_rule() : m.compare_strategist();
	}

	function body() {
		return {
			...generateBody(form),
			...(admin && testSkip ? { test_skip_break: true } : {})
		};
	}

	function failed(err: unknown) {
		error =
			err instanceof ApiError && err.detail?.includes('JOB_RUNNING')
				? m.block_job_running()
				: err instanceof ApiError
					? (err.detail ?? err.message)
					: String(err);
	}

	function strategyDone(job: JobRead) {
		strategyJob = null;
		if (job.status === 'done' && job.result?.strategy) {
			strategy = job.result.strategy;
			pendingId = job.id;
		} else error = m.job_failed({ error: job.error ?? '' });
	}

	async function confirm(confirmed: PlanStrategy) {
		busy = true;
		error = null;
		clearTimeout(saveTimer);
		const strategy_job_id = pendingId;
		try {
			if (mode === 'goal') {
				const plan = await api.generatePlan({ ...body(), strategy: confirmed, strategy_job_id });
				await goto(resolve('/plan/[id]', { id: String(plan.id) }));
			} else {
				onstarted(
					await api.startBlock({
						...body(),
						goal: goal.trim(),
						planner: 'strategist',
						strategy: confirmed,
						strategy_job_id
					})
				);
			}
			strategy = null;
			pendingId = null;
		} catch (err) {
			failed(err);
		} finally {
			busy = false;
		}
	}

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
		if (mode !== 'compare' && goal.trim().length < 3) {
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
			if (usesStrategy) {
				strategy = null;
				pendingId = null;
				strategyJob = await api.planStrategy({ ...body(), goal: goal.trim() });
			} else {
				onstarted(await api.comparePlans({ ...body(), goal: goal.trim() || null, columns }));
			}
		} catch (err) {
			failed(err);
		} finally {
			busy = false;
		}
	}
</script>

{#if strategyJob}
	<JobProgress job={strategyJob} onfinish={strategyDone} />
{:else if strategy}
	{#if pendingId !== null}<p class="muted small">{m.strategy_pending()}</p>{/if}
	<StrategyReview
		bind:strategy
		{busy}
		sessionsRange={rules.rule_set.inputs.sessions_per_week}
		minutesRange={rules.rule_set.inputs.max_session_min}
		onconfirm={confirm}
		oncancel={() => (strategy = null)}
		ondiscard={pendingId !== null ? discard : undefined}
		onedit={keepEdits}
	/>
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
{:else}
	<form class="block-form" onsubmit={submit}>
		<label>
			<span>
				{mode === 'block' ? m.block_goal() : mode === 'goal' ? m.goal_goal() : m.compare_goal()}
			</span>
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
		{#if mode === 'compare'}
			<fieldset>
				<legend>{m.compare_columns()}</legend>
				<div class="days">
					{#each COMPARE_COLUMNS as c (c)}
						<label class="check">
							<input
								type="checkbox"
								checked={columns.includes(c)}
								onchange={() => (columns = toggleColumn(columns, c))}
							/>
							{columnLabel(c)}
						</label>
					{/each}
				</div>
			</fieldset>
		{/if}
		{#if admin}
			<label class="check">
				<input type="checkbox" bind:checked={testSkip} />
				<span>{m.plan_test_skip_break()}</span>
			</label>
			{#if testSkip}<p class="muted small">{m.plan_test_skip_break_help()}</p>{/if}
		{/if}
		<p class="muted small">
			{mode === 'compare'
				? m.compare_help_columns()
				: usesStrategy
					? m.strategy_help()
					: m.block_help()}
		</p>
		{#if error}<p class="form-error" role="alert">{error}</p>{/if}
		<Button type="submit" variant="primary" block disabled={busy}>
			{mode === 'compare' ? m.compare_start() : usesStrategy ? m.strategy_start() : m.block_start()}
		</Button>
	</form>
{/if}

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

	label.check {
		flex-direction: row;
		align-items: center;
		gap: var(--space-2);
	}

	p {
		margin: 0;
	}
</style>
