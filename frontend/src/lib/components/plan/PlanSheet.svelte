<script lang="ts">
	import { errorMessage } from '../../api/errors.js';
	// The Plan sheet (TASK-014): one form for a week or a 4-week block. What the form shows is
	// what gets planned: the goal's profile + these fields (no review card). "Suggest" fills
	// fields from the goal text; each suggested field shows a chip with its quote. Notes from
	// the rules (compatibility, relaxation) appear on the plan page after planning.
	// mode "change": "Change goal or focus" of a block (no length, start week or days since).
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ChevronDown, Sparkles, X } from '@lucide/svelte';
	import { onMount, untrack } from 'svelte';
	import MobilityFields from '../MobilityFields.svelte';
	import { ApiError, api } from '../../api/client.js';
	import type { BlockRead, GoalsRead, JobRead, Profile, RulesContent } from '../../api/types.js';
	import { label, message } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import {
		checkWeek,
		daysSince,
		defaultWeekStart,
		layoutDays,
		weekRange
	} from '../../plans/form.js';
	import {
		applySuggestion,
		asksSportDays,
		changeOf,
		emptySuggest,
		formFromBlock,
		formProblems,
		minMinutes,
		goalById,
		groupedGoals,
		markEdited,
		mobilityFields,
		requestOf,
		toggle,
		type SheetField,
		type SheetForm
	} from '../../plans/sheet.js';
	import { assistantStatus } from '../../plans/assistant-status.svelte.js';
	import { WEEKDAYS } from '../../plans/view.js';
	import Button from '../ui/Button.svelte';
	import Chip from '../ui/Chip.svelte';
	import SegmentedControl from '../ui/SegmentedControl.svelte';

	let {
		rules,
		profile,
		goals,
		lastSession = null,
		admin = false,
		mode = 'plan',
		block = null,
		weekStart,
		onstarted,
		onchanged
	}: {
		rules: RulesContent;
		profile: Profile | null;
		goals: GoalsRead;
		lastSession?: string | null;
		admin?: boolean;
		mode?: 'plan' | 'change';
		block?: BlockRead | null;
		weekStart?: string;
		onstarted?: (job: JobRead) => void;
		onchanged?: (block: BlockRead) => void;
	} = $props();

	const layouts = $derived(rules.templates.weekly_layouts);

	function initial(): SheetForm {
		const sessions = profile?.sessions_per_week ?? 3;
		const days = layoutDays(rules.templates.weekly_layouts, sessions);
		const base: SheetForm = {
			goalId: goals.profile_goal,
			goalText: '',
			length: 'block',
			// TASK-016: this week only when at least 2 of the days are still ahead
			weekStart: weekStart ?? defaultWeekStart(new Date(), days),
			sessions,
			minutes: profile?.max_session_min ?? 60,
			days,
			otherSportDays: [],
			daysSince: '',
			unknownBreak: true, // "I don't know" by default
			extraFocus: null,
			prefer: [],
			avoid: [],
			testSkip: false,
			...mobilityFields(profile?.mobility) // TASK-021
		};
		if (mode === 'change' && block) {
			return formFromBlock(block.options, block.goal_id ?? goals.default_goal, base);
		}
		return base;
	}

	let form = $state<SheetForm>(untrack(() => initial()));
	let sug = $state(emptySuggest());
	const goal = $derived(goalById(goals.goals, form.goalId));
	const quote = (f: SheetField) => sug.quotes[f];

	function edit(field: SheetField) {
		sug = markEdited(sug, field);
	}

	function pickGoal(id: string) {
		form.goalId = id;
		edit('goalId');
		// 0.5.0: a goal with a minimum session length (Preparing for skiing: 45 min)
		const least = minMinutes(goalById(goals.goals, id));
		if (form.minutes < least) form.minutes = least;
	}

	function setSessions(n: number) {
		form.sessions = n;
		form.days = layoutDays(layouts, n);
		edit('sessions');
	}

	function range(min: number, max: number, step = 1): number[] {
		const out = [];
		for (let n = min; n <= max; n += step) out.push(n);
		return out;
	}

	// --- Suggest ---------------------------------------------------------------------------------
	// TASK-018: "Suggest" needs the model on and reachable (asked after the sheet renders;
	// planning never needs it). A CPU model takes about 30 s: the form stays usable, Stop ends
	// the wait, and fields changed meanwhile keep their values.
	onMount(() => {
		if (mode === 'plan') void assistantStatus.load();
	});
	const assistant = $derived(assistantStatus.state);
	let suggesting = $state(false);
	let suggestNote = $state<string | null>(null);
	let stopper: AbortController | null = null;
	function stopSuggest() {
		stopper?.abort();
	}
	async function suggest() {
		const text = form.goalText.trim();
		if (!text || assistant !== 'on') return;
		suggesting = true;
		suggestNote = null;
		const ctrl = (stopper = new AbortController());
		try {
			const res = await api.suggestGoal(
				text,
				{
					goal_id: form.goalId,
					sessions_per_week: form.sessions,
					max_session_min: form.minutes,
					days: form.days,
					other_sport_days: form.otherSportDays
				},
				ctrl.signal
			);
			if (ctrl.signal.aborted) return;
			if (res.source === 'unavailable') {
				suggestNote = m.sheet_suggest_failed();
				return;
			}
			const out = applySuggestion(
				$state.snapshot(form),
				$state.snapshot(sug),
				res,
				goals.goals,
				layouts
			);
			form = out.form;
			sug = out.state;
			if (!Object.keys(out.state.quotes).length) suggestNote = m.sheet_suggest_nothing();
		} catch {
			if (!ctrl.signal.aborted) suggestNote = m.sheet_suggest_failed();
		} finally {
			if (stopper === ctrl) stopper = null;
			suggesting = false;
		}
	}

	// TASK-016: the start week follows the days until the user picks a date; a started week
	// keeps only the days from today, and moves to next Monday when fewer than 2 are left.
	let weekEdited = $state(untrack(() => weekStart !== undefined));
	let moved = $state(false);
	$effect(() => {
		if (weekEdited || mode !== 'plan') return;
		form.weekStart = defaultWeekStart(new Date(), form.days);
	});
	const week = $derived(checkWeek(form.weekStart, new Date(), form.days));
	$effect(() => {
		if (mode !== 'plan' || !week.moveTo || form.days.length !== form.sessions) return;
		form.weekStart = week.moveTo;
		moved = true;
	});
	const weekSpan = $derived(weekRange(form.weekStart));

	// Days since the last session follow the week and days until the user types a number.
	let sinceEdited = $state(false);
	$effect(() => {
		if (lastSession === null || sinceEdited || mode === 'change') return;
		const n = daysSince(lastSession, form.weekStart, form.days);
		if (n !== null) form.daysSince = String(n);
	});

	// --- prefer / avoid ----------------------------------------------------------------------------
	let exerciseNames = $state<Record<string, string>>({});
	let pickPrefer = $state('');
	let pickAvoid = $state('');
	async function loadExercises() {
		if (Object.keys(exerciseNames).length) return;
		try {
			const list = await api.exercises();
			exerciseNames = Object.fromEntries(list.map((e) => [e.id, e.name]));
		} catch {
			// the pickers stay empty; planning works without them
		}
	}
	const byName = $derived(
		Object.fromEntries(Object.entries(exerciseNames).map(([id, name]) => [name.toLowerCase(), id]))
	);
	function add(list: 'prefer' | 'avoid', text: string) {
		const id =
			byName[text.trim().toLowerCase()] ?? (exerciseNames[text.trim()] ? text.trim() : null);
		if (!id || form[list].includes(id)) return;
		const max = list === 'prefer' ? 10 : 20;
		if (form[list].length >= max) return;
		form[list] = [...form[list], id];
		const other = list === 'prefer' ? 'avoid' : 'prefer';
		form[other] = form[other].filter((x) => x !== id);
		if (list === 'prefer') pickPrefer = '';
		else pickAvoid = '';
	}

	// --- submit ------------------------------------------------------------------------------------
	let busy = $state(false);
	let error = $state<string | null>(null);

	function explain(err: unknown): string {
		const d = err instanceof ApiError ? (err.detail ?? '') : '';
		if (d.includes('JOB_RUNNING')) return m.block_job_running();
		if (d.includes('PLAN_REJECTED')) {
			return d.includes('time_budget') ? m.plan_rejected_time() : m.plan_rejected_volume();
		}
		return errorMessage(err); // TASK-017: never the raw code
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		error = null;
		const problems = formProblems(form, goal);
		if (
			problems.length &&
			!(mode === 'change' && problems.every((p) => p.key === 'plan_week_not_monday'))
		) {
			error = message(problems[0].key, problems[0].params);
			return;
		}
		busy = true;
		try {
			if (mode === 'change' && block) {
				const updated = await api.changeBlockGoal(block.id, changeOf(form, goal));
				await invalidate('app:plans');
				onchanged?.(updated);
			} else if (form.length === 'block') {
				const job = await api.startBlock(requestOf(form, goal, admin));
				onstarted?.(job);
			} else {
				const plan = await api.generatePlan(requestOf(form, goal, admin));
				await invalidate('app:plans');
				await goto(resolve('/plan/[id]', { id: String(plan.id) }));
			}
		} catch (err) {
			error = explain(err);
		} finally {
			busy = false;
		}
	}
</script>

{#snippet chip(field: SheetField)}
	{#if quote(field)}
		<span class="suggested" title={m.sheet_suggested_quote({ quote: quote(field) ?? '' })}>
			<Sparkles aria-hidden="true" />{m.sheet_suggested()}
			<span class="sr-only">{m.sheet_suggested_quote({ quote: quote(field) ?? '' })}</span>
		</span>
	{/if}
{/snippet}

<form class="sheet" onsubmit={submit}>
	<!-- TASK-015 (B2): on desktop the goals on the left, the rest on the right -->
	<fieldset class="left">
		<legend>{m.sheet_goal()} {@render chip('goalId')}</legend>
		{#each groupedGoals(goals.goals) as g (g.group)}
			<div class="group" role="radiogroup" aria-label={label('goal_group', g.group)}>
				<p class="group-name">{label('goal_group', g.group)}</p>
				{#each g.goals as goalItem (goalItem.id)}
					<label class="goal" class:selected={form.goalId === goalItem.id}>
						<input
							type="radio"
							name="goal"
							value={goalItem.id}
							checked={form.goalId === goalItem.id}
							onchange={() => pickGoal(goalItem.id)}
						/>
						<span>
							<strong>{message(goalItem.label_key.replaceAll('.', '_'))}</strong>
							<small class="muted">{message(goalItem.description_key.replaceAll('.', '_'))}</small>
						</span>
					</label>
				{/each}
			</div>
		{/each}
		{#if mode === 'change' && block && !block.goal_id}
			<p class="muted small">{m.sheet_old_block()}</p>
		{/if}
	</fieldset>

	<div class="right">
		{#if mode === 'plan'}
			<div class="describe">
				<label for="goal-text">{m.sheet_describe()}</label>
				<textarea
					id="goal-text"
					rows="2"
					maxlength="1000"
					placeholder={m.sheet_describe_placeholder()}
					bind:value={form.goalText}></textarea>
				<div class="row">
					{#if suggesting}
						<Button onclick={stopSuggest}>{m.sheet_suggest_stop()}</Button>
						<small class="muted" role="status">{m.sheet_suggesting()}</small>
					{:else}
						<Button
							onclick={suggest}
							disabled={assistant !== 'on' || form.goalText.trim().length < 3}
						>
							<Sparkles aria-hidden="true" />{m.sheet_suggest()}
						</Button>
						<small class="muted">
							{assistant === 'checking'
								? m.sheet_suggest_checking()
								: assistant === 'on'
									? m.sheet_suggest_help()
									: m.sheet_suggest_off()}
						</small>
					{/if}
				</div>
				{#if suggestNote}<p class="muted small" aria-live="polite">{suggestNote}</p>{/if}
			</div>

			<SegmentedControl
				label={m.sheet_length()}
				bind:value={form.length}
				options={[
					{ value: 'week', label: m.sheet_length_week() },
					{ value: 'block', label: m.sheet_length_block() }
				]}
			/>

			<div class="week">
				<label>
					<span>{m.plan_week_start()}</span>
					<input
						type="date"
						bind:value={form.weekStart}
						required
						oninput={() => {
							weekEdited = true;
							moved = false;
						}}
					/>
				</label>
				{#if weekSpan}
					<p class="muted small range">
						{m.sheet_week_range({
							from: `${label('weekday', weekSpan.fromDay)} ${weekSpan.from}`,
							to: `${label('weekday', weekSpan.toDay)} ${weekSpan.to}`
						})}
					</p>
				{/if}
				{#if week.started}
					<p class="notice" role="status">
						{m.sheet_week_started()}
						{#if week.left.length < form.days.length && week.left.length}
							{m.sheet_week_started_days({
								days: week.left.map((d) => label('weekday', d)).join(', '),
								n: String(week.left.length)
							})}
						{/if}
					</p>
				{:else if moved}
					<p class="notice" role="status">{m.sheet_week_moved()}</p>
				{/if}
			</div>
		{/if}

		<div class="two">
			<label>
				<span>{m.profile_sessions_per_week()} {@render chip('sessions')}</span>
				<select value={form.sessions} onchange={(e) => setSessions(Number(e.currentTarget.value))}>
					{#each range(rules.rule_set.inputs.sessions_per_week.min, rules.rule_set.inputs.sessions_per_week.max) as n (n)}
						<option value={n}>{n}</option>
					{/each}
				</select>
			</label>
			<label>
				<span>{m.profile_max_session_min()} {@render chip('minutes')}</span>
				<select bind:value={form.minutes} onchange={() => edit('minutes')}>
					{#each range(rules.rule_set.inputs.max_session_min.min, rules.rule_set.inputs.max_session_min.max, 5) as n (n)}
						<option value={n} disabled={n < minMinutes(goal)}>
							{m.profile_minutes({ n: String(n) })}
						</option>
					{/each}
				</select>
				{#if minMinutes(goal)}
					<small class="muted">{m.sheet_min_minutes({ n: String(minMinutes(goal)) })}</small>
				{/if}
			</label>
		</div>

		<fieldset>
			<legend>{m.plan_days({ n: String(form.sessions) })} {@render chip('days')}</legend>
			<div class="days">
				{#each WEEKDAYS as day (day)}
					<Chip
						shape="pill"
						selected={form.days.includes(day)}
						onclick={() => {
							form.days = toggle(form.days, day);
							edit('days');
						}}
					>
						{label('weekday', day)}
					</Chip>
				{/each}
			</div>
		</fieldset>

		{#if asksSportDays(goal)}
			<fieldset>
				<legend>
					{label('sheet_sport_days', goal?.other_sport.type ?? 'none')}
					{@render chip('otherSportDays')}
				</legend>
				<div class="days">
					{#each WEEKDAYS as day (day)}
						<Chip
							shape="pill"
							selected={form.otherSportDays.includes(day)}
							onclick={() => {
								form.otherSportDays = toggle(form.otherSportDays, day);
								edit('otherSportDays');
							}}
						>
							{label('weekday', day)}
						</Chip>
					{/each}
				</div>
				<small class="muted">{m.sheet_sport_days_help()}</small>
			</fieldset>
		{/if}

		<details
			class="advanced"
			ontoggle={loadExercises}
			open={form.mobilityOn && !!quote('mobilityOn')}
		>
			<summary><ChevronDown aria-hidden="true" />{m.sheet_advanced()}</summary>
			<div class="advanced-body">
				<!-- TASK-021: mobility (the profile's settings; planning saves them there too) -->
				<MobilityFields
					bind:on={form.mobilityOn}
					bind:areas={form.mobilityAreas}
					bind:inSessions={form.mobilityInSessions}
					bind:restDays={form.mobilityRestDays}
					bind:restMin={form.mobilityRestMin}
					trainingDays={form.days}
					onedit={(f: 'mobilityOn' | 'mobilityAreas' | 'other') => {
						if (f !== 'other') edit(f);
					}}
					{chip}
				/>
				{#if mode === 'change'}<small class="muted">{m.mobility_from_next_week()}</small>{/if}
				{#if mode === 'plan'}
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
								oninput={() => (sinceEdited = true)}
							/>
						{/if}
					</fieldset>
				{/if}
				<label>
					<span>{m.sheet_extra_focus()} {@render chip('extraFocus')}</span>
					<select
						bind:value={form.extraFocus}
						disabled={!goal?.extra_focus_allowed}
						onchange={() => edit('extraFocus')}
					>
						<option value={null}>{m.strategy_none()}</option>
						{#each goals.presets.filter((p) => !goal?.presets.includes(p)) as p (p)}
							<option value={p}>{label('emphasis', p)}</option>
						{/each}
					</select>
					<small class="muted">
						{goal?.extra_focus_allowed ? m.sheet_extra_focus_help() : m.sheet_extra_focus_full()}
					</small>
				</label>
				{#each [{ list: 'prefer', max: 10 }, { list: 'avoid', max: 20 }] as const as row (row.list)}
					<div class="ids">
						<label>
							<span>{row.list === 'prefer' ? m.sheet_prefer() : m.sheet_avoid()}</span>
							<div class="row">
								<input
									type="text"
									list="sheet-exercises"
									placeholder={m.sheet_exercise_placeholder()}
									value={row.list === 'prefer' ? pickPrefer : pickAvoid}
									oninput={(e) =>
										row.list === 'prefer'
											? (pickPrefer = e.currentTarget.value)
											: (pickAvoid = e.currentTarget.value)}
									disabled={form[row.list].length >= row.max}
								/>
								<Button
									onclick={() => add(row.list, row.list === 'prefer' ? pickPrefer : pickAvoid)}
								>
									{m.strategy_add()}
								</Button>
							</div>
						</label>
						{#if form[row.list].length}
							<ul class="chips">
								{#each form[row.list] as id (id)}
									<li>
										<span>{exerciseNames[id] ?? id}</span>
										<button
											type="button"
											aria-label={m.strategy_remove({ name: exerciseNames[id] ?? id })}
											onclick={() => (form[row.list] = form[row.list].filter((x) => x !== id))}
										>
											<X aria-hidden="true" />
										</button>
									</li>
								{/each}
							</ul>
						{/if}
					</div>
				{/each}
				<datalist id="sheet-exercises">
					{#each Object.values(exerciseNames) as name (name)}<option value={name}></option>{/each}
				</datalist>
			</div>
		</details>

		{#if admin && mode === 'plan'}
			<label class="check">
				<input type="checkbox" bind:checked={form.testSkip} />
				{m.plan_test_skip_break()}
			</label>
			{#if form.testSkip}<small class="muted">{m.plan_test_skip_break_help()}</small>{/if}
		{/if}

		{#if mode === 'change'}<p class="muted small">{m.strategy_edit_block_help()}</p>{/if}
	</div>

	<div class="foot">
		{#if error}<p class="form-error" role="alert">{error}</p>{/if}
		<Button type="submit" variant="primary" block disabled={busy}>
			{mode === 'change' ? m.strategy_save() : m.sheet_plan()}
		</Button>
	</div>
</form>

<style>
	.sheet,
	.right {
		display: grid;
		gap: var(--space-4);
		min-width: 0;
	}

	.foot {
		display: grid;
		gap: var(--space-2);
	}

	.week {
		display: grid;
		gap: 6px;
	}

	.week p {
		margin: 0;
	}

	.notice {
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-control);
		background: var(--accent-soft);
		font-size: 14px;
	}

	/* TASK-015 (B2): two columns in the wide desktop sheet, the Plan button always in view */
	@media (min-width: 1000px) {
		.sheet {
			grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
			column-gap: var(--space-6);
			align-items: start;
		}

		.foot {
			grid-column: 1 / -1;
			position: sticky;
			bottom: calc(-1 * var(--space-4));
			padding: var(--space-3) 0 var(--space-4);
			margin-bottom: calc(-1 * var(--space-4));
			background: var(--surface);
			border-top: 1px solid var(--border-subtle);
			z-index: 1;
		}

		.goal {
			padding: 6px var(--space-3);
		}

		/* TASK-019: 12 goals – the goal list scrolls inside its column, so the sheet fits a
		   1080p screen without scrolling (Sheet.svelte wide: max-height min(94vh, 64rem);
		   minus its header and the sticky Plan button) */
		.left {
			max-height: calc(min(94vh, 64rem) - 11.5rem);
			overflow-y: auto;
			overscroll-behavior: contain;
			padding-right: var(--space-2);
			scrollbar-gutter: stable;
		}

		.left legend {
			position: sticky;
			top: 0;
			z-index: 1;
			width: 100%;
			background: var(--surface);
			padding-bottom: var(--space-1);
		}

		.goal small {
			display: -webkit-box;
			-webkit-line-clamp: 2;
			line-clamp: 2;
			-webkit-box-orient: vertical;
			overflow: hidden;
		}
	}

	fieldset {
		border: none;
		padding: 0;
		margin: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	legend,
	label > span,
	.describe > label {
		font-weight: 600;
		font-size: 0.85rem;
		color: var(--text-2);
	}

	legend {
		margin-bottom: var(--space-2);
	}

	label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.group {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.group-name {
		margin: var(--space-2) 0 0;
		font-size: 12px;
		text-transform: uppercase;
		letter-spacing: 0.04em;
		color: var(--muted);
	}

	.goal {
		flex-direction: row;
		align-items: flex-start;
		gap: var(--space-3);
		padding: var(--space-2) var(--space-3);
		border: 1px solid var(--border);
		border-radius: var(--radius-control);
		cursor: pointer;
	}

	.goal.selected {
		border-color: var(--accent);
		background: var(--accent-soft);
	}

	.goal input {
		margin-top: 4px;
		flex-shrink: 0; /* TASK-019: a two-line description must not squeeze the radio */
	}

	.goal span {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}

	.describe {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	textarea {
		resize: vertical;
		min-height: 64px;
	}

	.row {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
	}

	.row input {
		flex: 1;
		min-width: 10rem;
	}

	.two {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: var(--space-3);
	}

	.days {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.suggested {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		margin-left: var(--space-2);
		padding: 1px 8px;
		border-radius: 999px;
		background: var(--accent-soft);
		color: var(--accent);
		font-size: 12px;
		font-weight: 600;
		cursor: help;
	}

	.suggested :global(svg) {
		width: 12px;
		height: 12px;
	}

	.advanced summary {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-height: var(--touch);
		cursor: pointer;
		font-weight: 600;
		list-style: none;
	}

	.advanced summary :global(svg) {
		width: 16px;
		height: 16px;
		transition: transform 0.15s;
	}

	.advanced[open] summary :global(svg) {
		transform: rotate(180deg);
	}

	.advanced-body {
		display: grid;
		gap: var(--space-4);
		padding-top: var(--space-2);
	}

	.check {
		flex-direction: row;
		align-items: center;
		gap: var(--space-2);
		min-height: var(--touch);
	}

	.chips {
		list-style: none;
		margin: var(--space-2) 0 0;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.chips li {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		padding: 2px 4px 2px 10px;
		border-radius: 999px;
		border: 1px solid var(--border);
		font-size: 14px;
	}

	.chips button {
		display: inline-flex;
		border: none;
		background: none;
		padding: 6px;
		cursor: pointer;
		color: var(--text-2);
	}

	.chips :global(svg) {
		width: 14px;
		height: 14px;
	}
</style>
