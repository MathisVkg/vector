<script lang="ts">
	import { errorMessage, jobErrorText } from '../../api/errors.js';
	// The goal tester (admin, TASK-014 E): pick several goals and one frame, plan a test week
	// per goal (break rule skipped, never in the plan list), compare them side by side
	// (columns on desktop, tabs on a phone) with the weekly volume and warnings, and rate each.
	import { untrack } from 'svelte';
	import { MediaQuery } from 'svelte/reactivity';
	import { api } from '../../api/client.js';
	import type { GoalsRead, JobRead, Level, PlanRead, RulesContent } from '../../api/types.js';
	import { goalLabel, label, message, warningText } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import { defaultWeekStart, layoutDays } from '../../plans/form.js';
	import {
		ratingsByGoal,
		testerColumns,
		testerProblems,
		testerRequest,
		toggleGoal,
		type TesterForm
	} from '../../plans/goaltest.js';
	import { toggle } from '../../plans/sheet.js';
	import { doseText, WEEKDAYS } from '../../plans/view.js';
	import JobProgress from '../plan/JobProgress.svelte';
	import VolumeBars from '../plan/VolumeBars.svelte';
	import Button from '../ui/Button.svelte';
	import Chip from '../ui/Chip.svelte';

	let {
		goals,
		rules,
		latestJob = null
	}: { goals: GoalsRead; rules: RulesContent; latestJob?: JobRead | null } = $props();

	const layouts = $derived(rules.templates.weekly_layouts);
	const wide = new MediaQuery('min-width: 800px');

	let form = $state<TesterForm>(
		untrack(() => ({
			goals: [goals.default_goal],
			weekStart: defaultWeekStart(new Date()),
			sessions: 3,
			minutes: 60,
			days: layoutDays(rules.templates.weekly_layouts, 3),
			otherSportDays: [],
			level: null,
			mobility: false
		}))
	);
	let job = $state<JobRead | null>(untrack(() => latestJob));
	let error = $state<string | null>(null);
	let busy = $state(false);

	function setSessions(n: number) {
		form.sessions = n;
		form.days = layoutDays(layouts, n);
	}

	async function start(event: SubmitEvent) {
		event.preventDefault();
		error = null;
		const problems = testerProblems(form);
		if (problems.length) {
			error = message(problems[0].key, problems[0].params);
			return;
		}
		busy = true;
		try {
			job = await api.goalTest(testerRequest(form));
			plans = {};
		} catch (err) {
			error = errorMessage(err);
		} finally {
			busy = false;
		}
	}

	// --- results ---------------------------------------------------------------------------------
	const columns = $derived(testerColumns(job));
	let plans = $state<Record<string, PlanRead>>({});
	let ratings = $state<Record<string, { rating: number; note: string; saved: boolean }>>({});
	let tab = $state<string | null>(null);

	async function loadResults(j: JobRead) {
		const cols = testerColumns(j);
		const loaded: Record<string, PlanRead> = {};
		await Promise.all(
			cols.map(async (c) => {
				if (c.plan_id === undefined) return;
				try {
					loaded[c.goal_id] = await api.plan(c.plan_id);
				} catch {
					// the column shows "not planned"
				}
			})
		);
		plans = loaded;
		tab = cols[0]?.goal_id ?? null;
		try {
			const saved = ratingsByGoal(await api.ratings(j.id), j.id);
			ratings = Object.fromEntries(
				cols.map((c) => [
					c.goal_id,
					{
						rating: saved[c.goal_id]?.rating ?? 0,
						note: saved[c.goal_id]?.note ?? '',
						saved: Boolean(saved[c.goal_id])
					}
				])
			);
		} catch {
			ratings = Object.fromEntries(
				cols.map((c) => [c.goal_id, { rating: 0, note: '', saved: false }])
			);
		}
	}

	$effect(() => {
		const j = job;
		if (j && j.status === 'done' && j.kind === 'goal_test') void untrack(() => loadResults(j));
	});

	async function rate(goalId: string, planId: number | undefined) {
		const r = ratings[goalId];
		if (!job || !r || r.rating < 1) return;
		try {
			await api.rate({
				job_id: job.id,
				goal_id: goalId,
				plan_id: planId ?? null,
				rating: r.rating,
				note: r.note.trim() || null
			});
			ratings[goalId] = { ...r, saved: true };
		} catch (err) {
			error = errorMessage(err);
		}
	}

	const sportGoals = $derived(
		form.goals.some((id) => goals.goals.find((g) => g.id === id)?.other_sport.ask_days)
	);
</script>

<section class="card tester" aria-labelledby="tester-title">
	<h2 id="tester-title">{m.tester_title()}</h2>
	<p class="muted small">{m.tester_help()}</p>

	<form onsubmit={start}>
		<fieldset>
			<legend>{m.tester_goals()}</legend>
			<div class="chips">
				{#each goals.goals as g (g.id)}
					<Chip
						selected={form.goals.includes(g.id)}
						onclick={() => (form.goals = toggleGoal(form.goals, g.id))}
					>
						{goalLabel(g.id)}
					</Chip>
				{/each}
			</div>
		</fieldset>

		<div class="frame">
			<label>
				<span>{m.plan_week_start()}</span>
				<input type="date" bind:value={form.weekStart} />
			</label>
			<label>
				<span>{m.profile_sessions_per_week()}</span>
				<select value={form.sessions} onchange={(e) => setSessions(Number(e.currentTarget.value))}>
					{#each [2, 3] as n (n)}<option value={n}>{n}</option>{/each}
				</select>
			</label>
			<label>
				<span>{m.profile_max_session_min()}</span>
				<select bind:value={form.minutes}>
					{#each [30, 35, 40, 45, 50, 55, 60, 75] as n (n)}
						<option value={n}>{m.profile_minutes({ n: String(n) })}</option>
					{/each}
				</select>
			</label>
			<label>
				<span>{m.profile_level()}</span>
				<select bind:value={form.level}>
					<option value={null}>{m.tester_level_profile()}</option>
					{#each ['beginner', 'intermediate'] as Level[] as lv (lv)}
						<option value={lv}>{label('level', lv)}</option>
					{/each}
				</select>
			</label>
			<label class="check">
				<input type="checkbox" bind:checked={form.mobility} />
				{m.goaltest_mobility()}
			</label>
		</div>

		<fieldset>
			<legend>{m.plan_days({ n: String(form.sessions) })}</legend>
			<div class="chips">
				{#each WEEKDAYS as d (d)}
					<Chip
						shape="pill"
						selected={form.days.includes(d)}
						onclick={() => (form.days = toggle(form.days, d))}
					>
						{label('weekday', d)}
					</Chip>
				{/each}
			</div>
		</fieldset>

		{#if sportGoals}
			<fieldset>
				<legend>{m.tester_sport_days()}</legend>
				<div class="chips">
					{#each WEEKDAYS as d (d)}
						<Chip
							selected={form.otherSportDays.includes(d)}
							onclick={() => (form.otherSportDays = toggle(form.otherSportDays, d))}
						>
							{label('weekday', d)}
						</Chip>
					{/each}
				</div>
			</fieldset>
		{/if}

		{#if error}<p class="form-error" role="alert">{error}</p>{/if}
		<Button
			type="submit"
			variant="primary"
			disabled={busy || (job !== null && ['queued', 'running'].includes(job.status))}
		>
			{m.tester_run()}
		</Button>
	</form>

	{#if job}
		<JobProgress
			{job}
			onfinish={(j: JobRead) => (job = j)}
			onclose={() => {
				job = null;
				plans = {};
			}}
			onretry={(j: JobRead) => (job = j)}
		/>
	{/if}

	{#if columns.length}
		{#if !wide.current}
			<div class="tabs" role="tablist" aria-label={m.tester_goals()}>
				{#each columns as c (c.goal_id)}
					<button
						type="button"
						role="tab"
						aria-selected={tab === c.goal_id}
						onclick={() => (tab = c.goal_id)}
					>
						{goalLabel(c.goal_id)}
					</button>
				{/each}
			</div>
		{/if}
		<div class="columns" style:--n={columns.length}>
			{#each columns as c (c.goal_id)}
				{#if wide.current || tab === c.goal_id}
					{@const plan = plans[c.goal_id]}
					<article class="col" aria-label={goalLabel(c.goal_id)}>
						<h3>{goalLabel(c.goal_id)}</h3>
						{#if c.error}
							<p class="form-error">{jobErrorText(c.error)}</p>
						{:else if !plan}
							<p class="muted small">{m.tester_loading()}</p>
						{:else}
							{#each plan.sessions as s (s.id)}
								<div class="session">
									<strong>{label('weekday', s.weekday)} · {Math.round(s.estimated_min)} min</strong>
									<ul>
										{#each s.items as it (it.id)}
											<li>
												<span>{it.name}</span>
												<span class="muted">{doseText(it).main}</span>
											</li>
										{/each}
									</ul>
								</div>
							{/each}
							{#if plan.warnings.length}
								<ul class="warnings small">
									{#each plan.warnings as w, i (i)}
										<li class:suppressed={w.suppressed}>
											{warningText(w)}{#if w.suppressed}
												<span class="muted"> · {m.tester_warning_suppressed()}</span>
											{/if}
										</li>
									{/each}
								</ul>
							{:else}
								<p class="muted small">{m.tester_no_warnings()}</p>
							{/if}
							<VolumeBars volume={plan.volume} />
							{#if ratings[c.goal_id]}
								<div class="rate">
									<span class="lbl">{m.tester_rating()}</span>
									<div class="chips" role="radiogroup" aria-label={m.tester_rating()}>
										{#each [1, 2, 3, 4, 5] as n (n)}
											<Chip
												selected={ratings[c.goal_id].rating === n}
												onclick={() =>
													(ratings[c.goal_id] = { ...ratings[c.goal_id], rating: n, saved: false })}
											>
												{n}
											</Chip>
										{/each}
									</div>
									<input
										type="text"
										maxlength="1000"
										placeholder={m.tester_note()}
										bind:value={ratings[c.goal_id].note}
										oninput={() => (ratings[c.goal_id].saved = false)}
									/>
									<Button
										onclick={() => rate(c.goal_id, c.plan_id)}
										disabled={ratings[c.goal_id].rating < 1 || ratings[c.goal_id].saved}
									>
										{ratings[c.goal_id].saved ? m.tester_rated() : m.tester_rate()}
									</Button>
								</div>
							{/if}
						{/if}
					</article>
				{/if}
			{/each}
		</div>
	{/if}
</section>

<style>
	.tester {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	h2,
	h3 {
		margin: 0;
	}

	form {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	fieldset {
		border: 0;
		margin: 0;
		padding: 0;
	}

	legend,
	.lbl {
		font-size: 14px;
		color: var(--text-2);
		margin-bottom: var(--space-1);
		display: block;
	}

	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-1);
	}

	.frame {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-3);
		align-items: flex-end;
	}

	.frame label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		font-size: 14px;
		color: var(--text-2);
	}

	.tabs {
		display: flex;
		gap: var(--space-1);
		overflow-x: auto;
		border-bottom: 1px solid var(--border);
	}

	.tabs button {
		background: none;
		border: 0;
		padding: var(--space-2) var(--space-3);
		min-height: var(--touch);
		color: var(--text-2);
		white-space: nowrap;
		cursor: pointer;
	}

	.tabs button[aria-selected='true'] {
		color: var(--text);
		font-weight: 600;
		border-bottom: 2px solid var(--accent);
	}

	.columns {
		display: grid;
		gap: var(--space-3);
	}

	@media (min-width: 800px) {
		.columns {
			grid-template-columns: repeat(var(--n), minmax(16rem, 1fr));
			overflow-x: auto;
		}
	}

	.col {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		padding: var(--space-3);
		border: 1px solid var(--border);
		border-radius: var(--radius-control);
		min-width: 0;
	}

	.session ul {
		list-style: none;
		margin: var(--space-1) 0 0;
		padding: 0;
		font-size: 14px;
	}

	.session li {
		display: flex;
		justify-content: space-between;
		gap: var(--space-2);
	}

	.warnings {
		margin: 0;
		padding-left: 1.1rem;
		color: var(--warn);
	}

	.warnings .suppressed {
		color: var(--muted);
	}

	.rate {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}
</style>
