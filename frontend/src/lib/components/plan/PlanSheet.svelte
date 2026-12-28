<script lang="ts">
	import { errorMessage } from '../../api/errors.js';
	// The Plan sheet (TASK-014; TASK-022 layout "B"): one form for a week, a 4-week block or
	// "Mobility only". What the form shows is what gets planned (no review card). "Suggest" fills
	// fields from the goal text; each suggested field shows a chip with its quote.
	// Desktop (≥ 800 px): a fixed-size popup, the goal list on the left (scrolls inside its own
	// box), the description and the tabs Week | Mobility | Advanced on the right. Phone: tabs
	// Goal | Week | Mobility | Advanced. The footer (error, summary line, buttons) never moves the
	// goal list: its error line is always reserved.
	// mode "change": "Change goal or focus" of a block (no length, start week or days since).
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { Sparkles, X } from '@lucide/svelte';
	import { onMount, untrack } from 'svelte';
	import MobilityFields from '../MobilityFields.svelte';
	import { ApiError, api } from '../../api/client.js';
	import type {
		BlockRead,
		GoalsRead,
		JobRead,
		MobilityOnlyPreview,
		Profile,
		RulesContent,
		Setup,
		Weekday
	} from '../../api/types.js';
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
		MINUTE_OPTIONS,
		TAB_OF,
		applySuggestion,
		asksSportDays,
		changeOf,
		defaultMobilityDays,
		emptySuggest,
		fitLength,
		formFromBlock,
		formProblems,
		goalById,
		groupedGoals,
		lengthReason,
		markEdited,
		maxSessions,
		minMinutes,
		mobilityFields,
		mobilityOnlyOf,
		nearestMinutes,
		nearestValidDays,
		needsRestDayNote,
		requestOf,
		setupOptions,
		splitRegions,
		startSetup,
		tabsFor,
		toggle,
		tooClose,
		type Length,
		type LengthNote,
		type ProblemField,
		type SheetField,
		type SheetForm,
		type SheetTab
	} from '../../plans/sheet.js';
	import { buttonLabel, summaryOf } from '../../plans/summary.js';
	import { aboutAtCap, lengthNoteText } from '../../plans/length-cap.js';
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
		mode = 'plan',
		block = null,
		from = null,
		setups = [],
		weekStart,
		days: startDays,
		onstarted,
		onchanged,
		oncancel
	}: {
		rules: RulesContent;
		profile: Profile | null;
		goals: GoalsRead;
		lastSession?: string | null;
		mode?: 'plan' | 'change';
		block?: BlockRead | null;
		/** TASK-026: "Plan next block": start from this block's choices */
		from?: BlockRead | null;
		/** TASK-026: the user's setups (the selector; archived ones are hidden) */
		setups?: Setup[];
		weekStart?: string;
		/** TASK-023: the onboarding's usual days (used when they match the session count). */
		days?: Weekday[];
		onstarted?: (job: JobRead) => void;
		onchanged?: (block: BlockRead) => void;
		oncancel?: () => void;
	} = $props();

	const layouts = $derived(rules.templates.weekly_layouts);

	function initial(): SheetForm {
		const sessions = profile?.sessions_per_week ?? 3;
		const days =
			startDays && startDays.length === sessions
				? [...startDays]
				: layoutDays(rules.templates.weekly_layouts, sessions);
		const base: SheetForm = {
			goalId: goals.profile_goal,
			goalText: '',
			length: 'block',
			// TASK-016: this week only when at least 2 of the days are still ahead
			weekStart: weekStart ?? defaultWeekStart(new Date(), days),
			sessions,
			// TASK-022: 30 / 45 / 60 / 75; a stored 50 starts at the nearest (45)
			minutes: nearestMinutes(profile?.max_session_min ?? 60),
			days,
			otherSportDays: [],
			daysSince: '',
			unknownBreak: true, // "I don't know" by default
			extraFocus: null,
			prefer: [],
			avoid: [],
			mobilityDays: defaultMobilityDays(days),
			// TASK-021/022: the user's last explicit choice; never chosen → off
			...mobilityFields(profile?.mobility),
			setupId: startSetup(setups, from?.setup_id)
		};
		if (mode === 'change' && block) {
			const f = formFromBlock(block.options, block.goal_id ?? goals.default_goal, base);
			return { ...f, minutes: nearestMinutes(f.minutes) };
		}
		if (from) {
			const f = formFromBlock(from.options, from.goal_id ?? goals.default_goal, base);
			return {
				...f,
				minutes: nearestMinutes(f.minutes),
				weekStart: weekStart ?? defaultWeekStart(new Date(), f.days),
				mobilityDays: defaultMobilityDays(f.days)
			};
		}
		return base;
	}

	// 0.7.1 (TASK-022b): a stored length the session count doesn't allow (4 × 75) starts at the
	// nearest allowed one, with the note
	const first = untrack(() => {
		const f = initial();
		const fit = fitLength(
			f.minutes,
			goalById(goals.goals, f.goalId),
			rules.rule_set.inputs,
			f.sessions
		);
		return { form: { ...f, minutes: fit.minutes }, note: fit.note };
	});
	let form = $state<SheetForm>(first.form);
	// the one-line note under Session length: why a dimmed option can't be picked, or why the
	// length was changed (`set`: the new length)
	let lengthNote = $state<{ why: LengthNote; set: number | null } | null>(
		untrack(() => (first.note ? { why: first.note, set: first.form.minutes } : null))
	);

	/** 0.7.1: fit the length to the goal and session count; a change gets the one-line note. */
	function fitMinutes() {
		const fit = fitLength(form.minutes, goal, rules.rule_set.inputs, form.sessions);
		if (fit.note) {
			form.minutes = fit.minutes;
			lengthNote = { why: fit.note, set: fit.minutes };
		}
	}

	// TASK-024: "about N min" at the session count's longest length (the estimate)
	let capAbout = $state<number | null>(null);
	$effect(() => {
		const note = lengthNote;
		capAbout = null;
		if (note?.why.key !== 'sheet_length_max_sessions') return;
		let live = true;
		const id = untrack(() => form.goalId);
		const setupId = form.setupId ?? null;
		const sessions = Number(note.why.params.sessions);
		void aboutAtCap(id, sessions, rules.rule_set.inputs, layouts, undefined, setupId).then((a) => {
			if (live) capAbout = a;
		});
		return () => {
			live = false;
		};
	});

	function lengthText(n: { why: LengthNote; set: number | null }): string {
		const why = lengthNoteText(n.why, capAbout);
		return n.set === null ? why : `${why} ${m.sheet_length_set({ n: String(n.set) })}`;
	}
	let sug = $state(emptySuggest());
	const goal = $derived(goalById(goals.goals, form.goalId));
	const quote = (f: SheetField) => sug.quotes[f];
	const only = $derived(mode === 'plan' && form.length === 'mobility');
	// TASK-026: the setup to plan for (hidden for "Mobility only": mats only)
	const choices = $derived(setupOptions(setups));
	const setupName = $derived(choices.find((s) => s.id === form.setupId)?.name ?? null);
	const storedMinutes = untrack(() => profile?.max_session_min ?? null);

	function edit(field: SheetField) {
		sug = markEdited(sug, field);
	}

	function pickGoal(id: string) {
		form.goalId = id;
		edit('goalId');
		// 0.5.0: a goal with a minimum session length (Preparing for skiing: 45 min)
		const least = minMinutes(goalById(goals.goals, id));
		if (form.minutes < least) form.minutes = nearestMinutes(least);
		lengthNote = null;
		// 0.7.0: Back after a break plans up to 3 sessions (the 4 option is dimmed)
		const most = maxSessions(goalById(goals.goals, id));
		if (most !== null && form.sessions > most) {
			form.sessions = most;
			form.days = layoutDays(layouts, most);
		}
		fitMinutes(); // 0.7.1: get_stronger / build_muscle at 4 sessions: at least 45 min
	}

	// 0.7.0 (§3.5): the split's day labels (Upper / Lower) and days too close for the layout
	const split = $derived(splitRegions(rules.templates, form.sessions, form.days));
	const close = $derived(tooClose(rules.templates, form.sessions, form.days));
	const nearest = $derived(
		close.length ? nearestValidDays(rules.templates, form.sessions, form.days) : null
	);
	const regionLabel = (r: string) =>
		r === 'upper' ? m.sheet_split_upper() : r === 'lower' ? m.sheet_split_lower() : r;

	function setSessions(n: number) {
		form.sessions = n;
		form.days = layoutDays(layouts, n);
		edit('sessions');
		lengthNote = null;
		fitMinutes(); // 0.7.1: 4 × 75 → 60, get_stronger 4 × 30 → 45
	}

	function range(min: number, max: number): number[] {
		const out = [];
		for (let n = min; n <= max; n++) out.push(n);
		return out;
	}

	// --- layout: phone or desktop, tabs ------------------------------------------------------------
	let phone = $state(false);
	onMount(() => {
		const mq = window.matchMedia('(max-width: 799px)');
		const set = () => (phone = mq.matches);
		set();
		mq.addEventListener('change', set);
		return () => mq.removeEventListener('change', set);
	});
	const tabs = $derived(tabsFor(form.length, phone));
	let tab = $state<SheetTab>('week');
	let tabTouched = false;
	$effect(() => {
		// the phone opens on Goal; a tab that's gone (Mobility only) falls back to Week
		if (!tabs.includes(tab) || (!tabTouched && phone && tabs.includes('goal'))) {
			tab = untrack(() => (phone && tabs.includes('goal') && !tabTouched ? 'goal' : 'week'));
		}
	});
	function openTab(t: SheetTab) {
		tab = t;
		tabTouched = true;
		if (t === 'advanced') void loadExercises();
	}
	const TAB_LABEL: Record<SheetTab, () => string> = {
		goal: m.sheet_tab_goal,
		week: m.sheet_tab_week,
		mobility: m.sheet_tab_mobility,
		advanced: m.sheet_tab_advanced
	};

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
			form = { ...out.form, minutes: nearestMinutes(out.form.minutes) };
			sug = out.state;
			// 0.7.1: Suggest's length clamped by the backend (its note), or here for the form's
			const clamped = res.notes?.find(
				(x) => x.key === 'sessions_max_minutes' || x.key === 'goal_min_minutes'
			);
			lengthNote = null;
			if (clamped) {
				const why: LengthNote =
					clamped.key === 'sessions_max_minutes'
						? { key: 'sheet_length_max_sessions', params: { sessions: clamped.params.sessions } }
						: {
								key: 'sheet_length_goal_min',
								params: { sessions: clamped.params.sessions, min: clamped.params.min }
							};
				lengthNote = { why, set: form.minutes };
			}
			fitMinutes();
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
		if (weekEdited || mode !== 'plan' || only) return;
		form.weekStart = defaultWeekStart(new Date(), form.days);
	});
	const week = $derived(checkWeek(form.weekStart, new Date(), form.days));
	$effect(() => {
		if (mode !== 'plan' || only || !week.moveTo || form.days.length !== form.sessions) return;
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

	// --- "Mobility only": what it would do on this week (the summary line) ------------------------
	let preview = $state<MobilityOnlyPreview | null>(null);
	$effect(() => {
		if (
			!only ||
			!form.mobilityDays.length ||
			formProblems(form, goal, rules.rule_set.inputs).length
		) {
			preview = null;
			return;
		}
		const body = mobilityOnlyOf($state.snapshot(form));
		let live = true;
		const timer = setTimeout(() => {
			api.mobilityOnlyPreview(body).then(
				(p) => {
					if (live) preview = p;
				},
				() => {
					if (live) preview = null;
				}
			);
		}, 250);
		return () => {
			live = false;
			clearTimeout(timer);
		};
	});

	// TASK-022: "about N min" — the week planned in memory (nothing stored) when it plans shorter
	let about = $state<number | null>(null);
	$effect(() => {
		if (mode !== 'plan' || only || formProblems(form, goal, rules.rule_set.inputs).length) {
			about = null;
			return;
		}
		const body = requestOf({ ...$state.snapshot(form), length: 'week' }, goal);
		let live = true;
		const timer = setTimeout(() => {
			api.estimatePlan(body).then(
				(e) => {
					if (live) about = e.about;
				},
				() => {
					if (live) about = null;
				}
			);
		}, 400);
		return () => {
			live = false;
			clearTimeout(timer);
		};
	});

	const summary = $derived(
		summaryOf(
			form,
			goal,
			mode,
			only ? preview : null,
			only ? null : about,
			mode === 'plan' && !only ? setupName : null
		)
	);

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
	let errorField = $state<ProblemField | null>(null);
	const bad = (f: ProblemField) => errorField === f;
	// an edit clears the orange border of the field it fixes
	$effect(() => {
		if (!errorField) return;
		const left = formProblems(form, goal, rules.rule_set.inputs).map((p) => p.field);
		if (!left.includes(errorField)) {
			errorField = null;
			error = null;
		}
	});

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
		errorField = null;
		const problems = formProblems(form, goal, rules.rule_set.inputs).filter(
			(p) => !(mode === 'change' && p.key === 'plan_week_not_monday')
		);
		if (problems.length) {
			error = message(problems[0].key, problems[0].params);
			errorField = problems[0].field;
			tab = TAB_OF[problems[0].field];
			return;
		}
		busy = true;
		try {
			if (mode === 'change' && block) {
				const updated = await api.changeBlockGoal(block.id, changeOf(form, goal));
				await invalidate('app:plans');
				onchanged?.(updated);
			} else if (form.length === 'mobility') {
				const plan = await api.mobilityOnly(mobilityOnlyOf(form));
				await invalidate('app:plans');
				await goto(resolve('/plan/[id]', { id: String(plan.id) }));
			} else if (form.length === 'block') {
				const job = await api.startBlock(requestOf(form, goal));
				onstarted?.(job);
			} else {
				const plan = await api.generatePlan(requestOf(form, goal));
				await invalidate('app:plans');
				await goto(resolve('/plan/[id]', { id: String(plan.id) }));
			}
		} catch (err) {
			error = explain(err);
		} finally {
			busy = false;
		}
	}

	const LENGTHS = $derived<{ value: Length; label: string }[]>([
		{ value: 'week', label: m.sheet_length_week() },
		{ value: 'block', label: m.sheet_length_block() },
		{ value: 'mobility', label: m.sheet_length_mobility() }
	]);
</script>

{#snippet chip(field: SheetField)}
	{#if quote(field)}
		<span class="suggested" title={m.sheet_suggested_quote({ quote: quote(field) ?? '' })}>
			<Sparkles aria-hidden="true" />{m.sheet_suggested()}
			<span class="visually-hidden">{m.sheet_suggested_quote({ quote: quote(field) ?? '' })}</span>
		</span>
	{/if}
{/snippet}

{#snippet describe()}
	<div class="describe">
		<label for="goal-text">{m.sheet_describe()}</label>
		<div class="describe-row">
			<textarea
				id="goal-text"
				rows="2"
				maxlength="1000"
				placeholder={m.sheet_describe_placeholder()}
				bind:value={form.goalText}></textarea>
			{#if suggesting}
				<Button onclick={stopSuggest}>{m.sheet_suggest_stop()}</Button>
			{:else}
				<Button onclick={suggest} disabled={assistant !== 'on' || form.goalText.trim().length < 3}>
					<Sparkles aria-hidden="true" />{m.sheet_suggest()}
				</Button>
			{/if}
		</div>
		<small class="muted" aria-live="polite">
			{suggesting
				? m.sheet_suggesting()
				: (suggestNote ??
					(assistant === 'checking'
						? m.sheet_suggest_checking()
						: assistant === 'on'
							? m.sheet_suggest_help()
							: m.sheet_suggest_off()))}
		</small>
	</div>
{/snippet}

{#snippet goalList()}
	<fieldset class="goals">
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
{/snippet}

{#snippet dayChips(selected: typeof form.days, onpick: (d: (typeof form.days)[number]) => void)}
	<div class="days">
		{#each WEEKDAYS as day (day)}
			<Chip shape="pill" selected={selected.includes(day)} onclick={() => onpick(day)}>
				{label('weekday', day)}
			</Chip>
		{/each}
	</div>
{/snippet}

<form class="plan-sheet" class:phone onsubmit={submit} novalidate>
	{#if mode === 'plan'}
		<div class="top">
			<!-- TASK-027: the setup next to the week (phone: under it), only with a choice -->
			{#if weekSpan || (!only && choices.length > 1)}
				<div class="top-row">
					{#if weekSpan}
						<p class="week-line">
							{m.sheet_starting_week({ date: weekSpan.from })}
						</p>
					{/if}
					{#if !only && choices.length > 1}
						<div class="setup">
							<label for="plan-setup">{m.sheet_setup()}</label>
							<select id="plan-setup" bind:value={form.setupId}>
								{#each choices as s (s.id)}
									<option value={s.id}>
										{s.is_active ? m.sheet_setup_default({ name: s.name }) : s.name}
									</option>
								{/each}
							</select>
						</div>
					{/if}
				</div>
			{/if}
			<SegmentedControl label={m.sheet_length()} bind:value={form.length} options={LENGTHS} />
		</div>
	{/if}

	<div class="main">
		{#if !phone}
			<div class="left">
				{#if only}
					<div class="only-panel">
						<p><strong>{m.sheet_length_mobility()}</strong></p>
						<p>{m.sheet_mobility_only_panel()}</p>
						<p class="muted small">{m.sheet_mobility_only_help()}</p>
					</div>
				{:else}
					{@render goalList()}
				{/if}
			</div>
		{/if}

		<div class="right">
			{#if mode === 'plan' && !phone && !only}{@render describe()}{/if}

			<div class="tabs" role="tablist" aria-label={m.sheet_tabs()}>
				{#each tabs as t (t)}
					<button
						type="button"
						role="tab"
						id="tab-{t}"
						aria-selected={tab === t}
						aria-controls="panel"
						class:on={tab === t}
						onclick={() => openTab(t)}
					>
						{TAB_LABEL[t]()}
						{#if t === 'mobility' && !only}
							{#if form.mobilityOn}
								<span class="dot" title={m.sheet_mobility_on_dot()}></span>
								<span class="visually-hidden">{m.sheet_mobility_on_dot()}</span>
							{:else}
								<span class="badge">{m.sheet_mobility_off()}</span>
							{/if}
						{/if}
					</button>
				{/each}
			</div>

			<div class="panel" id="panel" role="tabpanel" aria-labelledby="tab-{tab}">
				{#if tab === 'goal'}
					{#if mode === 'plan'}{@render describe()}{/if}
					{@render goalList()}
				{:else if tab === 'week'}
					{#if mode === 'plan'}
						<div class="field" class:invalid={bad('weekStart')}>
							<!-- TASK-022b: the date field and its range on one line -->
							<label for="plan-week-start">{m.plan_week_start()}</label>
							<div class="week-row">
								<input
									id="plan-week-start"
									type="date"
									bind:value={form.weekStart}
									required
									oninput={() => {
										weekEdited = true;
										moved = false;
									}}
								/>
								{#if weekSpan}
									<span class="muted small week-range">
										{m.sheet_week_range({
											from: `${label('weekday', weekSpan.fromDay)} ${weekSpan.from}`,
											to: `${label('weekday', weekSpan.toDay)} ${weekSpan.to}`
										})}
									</span>
								{/if}
							</div>
							{#if !only && week.started}
								<p class="notice" role="status">
									{m.sheet_week_started()}
									{#if week.left.length < form.days.length && week.left.length}
										{m.sheet_week_started_days({
											days: week.left.map((d) => label('weekday', d)).join(', '),
											n: String(week.left.length)
										})}
									{/if}
								</p>
							{:else if !only && moved}
								<p class="notice" role="status">{m.sheet_week_moved()}</p>
							{/if}
						</div>
					{/if}

					{#if only}
						<fieldset class="field" class:invalid={bad('mobilityDays')}>
							<legend>{m.sheet_mobility_days()}</legend>
							{@render dayChips(form.mobilityDays, (d) => {
								form.mobilityDays = toggle(form.mobilityDays, d);
							})}
							<small class="muted">{m.sheet_mobility_only_help()}</small>
						</fieldset>
					{:else}
						<div class="field" class:invalid={bad('sessions')}>
							<span class="field-label">
								{m.profile_sessions_per_week()}
								{@render chip('sessions')}
							</span>
							<SegmentedControl
								label={m.profile_sessions_per_week()}
								value={String(form.sessions)}
								options={range(
									rules.rule_set.inputs.sessions_per_week.min,
									rules.rule_set.inputs.sessions_per_week.max
								).map((n) => ({
									value: String(n),
									label: String(n),
									disabled: n > (maxSessions(goal) ?? n)
								}))}
								onchange={(v) => setSessions(Number(v))}
							/>
							{#if maxSessions(goal) !== null && (maxSessions(goal) ?? 0) < rules.rule_set.inputs.sessions_per_week.max}
								<small class="muted">
									{m.sheet_goal_max_sessions({ max: String(maxSessions(goal)) })}
								</small>
							{/if}
							{#if needsRestDayNote(goal, form.sessions)}
								<small class="muted" role="note">{m.sheet_four_sessions_sport()}</small>
							{/if}
						</div>
						<div class="field" class:invalid={bad('minutes')}>
							<span class="field-label">{m.sheet_session_length()} {@render chip('minutes')}</span>
							<SegmentedControl
								label={m.sheet_session_length()}
								value={String(form.minutes)}
								options={MINUTE_OPTIONS.map((n) => ({
									value: String(n),
									label: m.profile_minutes({ n: String(n) }),
									disabled: lengthReason(n, goal, rules.rule_set.inputs, form.sessions) !== null
								}))}
								onchange={(v) => {
									form.minutes = Number(v);
									edit('minutes');
									lengthNote = null;
								}}
								onblocked={(v) => {
									const why = lengthReason(Number(v), goal, rules.rule_set.inputs, form.sessions);
									lengthNote = why ? { why, set: null } : null;
								}}
							/>
							{#if lengthNote}
								<small class="muted" role="status">{lengthText(lengthNote)}</small>
							{/if}
							{#if minMinutes(goal)}
								<small class="muted">{m.sheet_min_minutes({ n: String(minMinutes(goal)) })}</small>
							{/if}
							{#if mode === 'plan' && storedMinutes !== null && !(MINUTE_OPTIONS as readonly number[]).includes(storedMinutes)}
								<small class="muted">
									{m.sheet_length_kept({
										n: String(storedMinutes),
										near: String(nearestMinutes(storedMinutes))
									})}
								</small>
							{/if}
						</div>
						<fieldset class="field" class:invalid={bad('days')}>
							<legend>{m.plan_days({ n: String(form.sessions) })} {@render chip('days')}</legend>
							{@render dayChips(form.days, (d) => {
								form.days = toggle(form.days, d);
								edit('days');
							})}
							{#if split}
								<small class="muted split-days">
									{m.sheet_split_days({
										days: split
											.map((x) => `${label('weekday', x.day)} ${regionLabel(x.region)}`)
											.join(' · ')
									})}
								</small>
							{/if}
							{#if close.length}
								<p class="small days-close" role="status">
									{m.sheet_days_too_close({
										a: label('weekday', close[0][0]),
										b: label('weekday', close[0][1])
									})}
									{#if nearest}
										<Button
											variant="ghost"
											onclick={() => {
												form.days = nearest ?? form.days;
												edit('days');
											}}
										>
											{m.sheet_days_use({
												days: nearest.map((d) => label('weekday', d)).join(', ')
											})}
										</Button>
									{/if}
								</p>
							{/if}
						</fieldset>
						{#if asksSportDays(goal)}
							<fieldset class="field">
								<legend>
									{label('sheet_sport_days', goal?.other_sport.type ?? 'none')}
									{@render chip('otherSportDays')}
								</legend>
								{@render dayChips(form.otherSportDays, (d) => {
									form.otherSportDays = toggle(form.otherSportDays, d);
									edit('otherSportDays');
								})}
								<small class="muted">{m.sheet_sport_days_help()}</small>
							</fieldset>
						{/if}
					{/if}
				{:else if tab === 'mobility'}
					<!-- TASK-022: starts from Profile → Mobility; changes here are this plan's only -->
					{#if !only}<p class="muted small from-profile">{m.sheet_mobility_from_profile()}</p>{/if}
					<MobilityFields
						bind:on={form.mobilityOn}
						bind:areas={form.mobilityAreas}
						bind:inSessions={form.mobilityInSessions}
						bind:restDays={form.mobilityRestDays}
						bind:restMin={form.mobilityRestMin}
						trainingDays={form.days}
						{only}
						onedit={(f: 'mobilityOn' | 'mobilityAreas' | 'other') => {
							if (f !== 'other') edit(f);
						}}
						{chip}
					/>
					{#if mode === 'change'}<small class="muted">{m.mobility_from_next_week()}</small>{/if}
				{:else}
					{#if mode === 'plan'}
						<fieldset class="field" class:invalid={bad('daysSince')}>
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
					<label class="field">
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
					{#if mode === 'change'}<p class="muted small">{m.strategy_edit_block_help()}</p>{/if}
				{/if}
			</div>
		</div>
	</div>

	<div class="foot">
		<!-- always reserved, so an error never changes the columns' height -->
		<p class="form-error error-line" role="alert">{error ?? ''}</p>
		<div class="foot-row">
			<div class="summary" aria-live="polite">
				<strong>{summary.title}</strong>
				<span class="muted">{summary.line}</span>
			</div>
			<div class="actions">
				{#if oncancel && !phone}<Button onclick={oncancel}>{m.common_cancel()}</Button>{/if}
				<Button type="submit" variant="primary" block={phone} disabled={busy}>
					{buttonLabel(form, mode)}
				</Button>
			</div>
		</div>
	</div>
</form>

<style>
	.plan-sheet {
		display: flex;
		flex-direction: column;
		flex: 1;
		min-height: 0;
	}

	/* TASK-022 fixes: roomier — 30 px inside (18 on a phone), 20–24 px between sections,
	   10 px between a label and its control */
	.top {
		display: grid;
		grid-template-columns: minmax(0, 1fr); /* a long setup name never widens it */
		gap: 10px;
		padding: 0 var(--sheet-pad, 18px) 20px;
	}

	.top-row {
		display: flex;
		align-items: center;
		gap: 10px var(--space-4);
	}

	.setup {
		display: flex;
		align-items: center;
		gap: 10px;
		min-width: 0;
		margin-left: auto;
	}

	.setup label {
		flex-shrink: 0;
		font-weight: 600;
		font-size: 0.85rem;
		color: var(--text-2);
	}

	.setup select {
		width: 240px;
		min-width: 0;
		text-overflow: ellipsis;
	}

	.phone .top-row {
		flex-direction: column;
		align-items: stretch;
	}

	.phone .setup {
		margin-left: 0;
	}

	.phone .setup select {
		flex: 1;
		width: auto;
	}

	.week-line {
		margin: 0;
		color: var(--text-2);
		font-size: 14px;
	}

	.main {
		flex: 1;
		min-height: 0;
		display: grid;
		grid-template-columns: 400px minmax(0, 1fr);
		gap: 28px;
		padding: 0 var(--sheet-pad, 18px);
	}

	.phone .main {
		grid-template-columns: minmax(0, 1fr);
	}

	/* both columns have the sheet's height; each scrolls inside its own box */
	.left,
	.right {
		min-height: 0;
		min-width: 0;
	}

	/* a 12 px gap between each scroll bar and the content: cards never touch it */
	.left,
	.panel {
		overflow-y: auto;
		overscroll-behavior: contain;
		scrollbar-gutter: stable;
		padding-right: 12px;
	}

	.right {
		display: flex;
		flex-direction: column;
		gap: 20px;
	}

	.panel {
		flex: 1;
		min-height: 0;
		display: grid;
		align-content: start;
		gap: 24px;
		padding-top: 4px;
		padding-bottom: 20px;
	}

	.tabs {
		display: flex;
		gap: var(--space-1);
		border-bottom: 1px solid var(--border-subtle);
		overflow-x: auto;
	}

	.tabs button {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		min-height: var(--touch);
		padding: 0 var(--space-3);
		border: none;
		border-bottom: 2px solid transparent;
		border-radius: 0;
		background: none;
		color: var(--muted);
		font: 600 14px var(--font);
		white-space: nowrap;
	}

	.tabs button.on {
		color: var(--text);
		border-bottom-color: var(--accent);
	}

	.badge {
		padding: 0 6px;
		border-radius: 999px;
		background: var(--surface-sunken);
		color: var(--muted);
		font-size: 11px;
		font-weight: 600;
	}

	.dot {
		width: 8px;
		height: 8px;
		border-radius: 50%;
		background: var(--accent);
	}

	.only-panel {
		display: grid;
		gap: var(--space-2);
		padding: var(--space-4);
		border: 1px dashed var(--border);
		border-radius: var(--radius-card);
	}

	.only-panel p {
		margin: 0;
	}

	.foot {
		flex-shrink: 0;
		display: grid;
		gap: var(--space-1);
		padding: 12px var(--sheet-pad, 18px) 22px;
		border-top: 1px solid var(--border-subtle);
		background: var(--surface);
	}

	.error-line {
		margin: 0;
		min-height: 1.4em;
		line-height: 1.4;
		overflow: hidden;
		display: -webkit-box;
		-webkit-line-clamp: 1;
		line-clamp: 1;
		-webkit-box-orient: vertical;
	}

	.foot-row {
		display: flex;
		align-items: center;
		gap: var(--space-3);
	}

	.summary {
		flex: 1;
		min-width: 0;
		display: grid;
		gap: 2px;
		font-size: 14px;
	}

	.summary span {
		font-size: 13px;
	}

	.actions {
		display: flex;
		gap: var(--space-2);
		flex-shrink: 0;
	}

	.phone .foot-row {
		flex-direction: column;
		align-items: stretch;
	}

	.phone .error-line {
		min-height: 2.8em;
		-webkit-line-clamp: 2;
		line-clamp: 2;
	}

	.field {
		display: grid;
		gap: 10px;
		border-radius: var(--radius-control);
	}

	/* TASK-022: the field an error is about */
	.field.invalid {
		outline: 2px solid var(--warn);
		outline-offset: 6px;
	}

	.field-label,
	legend,
	label > span,
	.describe > label {
		font-weight: 600;
		font-size: 0.85rem;
		color: var(--text-2);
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
		margin-bottom: 10px;
		padding: 0;
	}

	label {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}

	.goals legend {
		position: sticky;
		top: 0;
		z-index: 1;
		width: 100%;
		background: var(--surface);
		padding-bottom: var(--space-1);
	}

	.group {
		display: flex;
		flex-direction: column;
		gap: 6px;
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
		padding: 10px 14px;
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

	/* one line under a goal's name (the full text is in the goal's own page) */
	.goal small {
		display: -webkit-box;
		-webkit-line-clamp: 1;
		line-clamp: 1;
		-webkit-box-orient: vertical;
		overflow: hidden;
	}

	.goal.selected small {
		-webkit-line-clamp: 3;
		line-clamp: 3;
	}

	.describe {
		display: flex;
		flex-direction: column;
		gap: 10px;
	}

	.describe-row {
		display: flex;
		gap: var(--space-2);
		align-items: stretch;
	}

	textarea {
		flex: 1;
		resize: none;
		min-height: 56px;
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

	.days {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.notice {
		margin: 0;
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-control);
		background: var(--accent-soft);
		font-size: 14px;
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

	/* TASK-022b: the week's date field and its range on one line (wraps under on narrow phones) */
	/* one row from a 360 px screen: the field is at most 240 px and gives way first, the range
	   may take two lines beside it; narrower, the range goes under the field */
	.week-row {
		display: flex;
		align-items: center;
		gap: 6px 14px;
	}

	.week-row input {
		flex: 1 1 150px;
		max-width: 240px;
		min-width: 0;
	}

	.week-range {
		flex: 1 1 130px;
		min-width: 0;
		margin: 0;
	}

	@media (max-width: 359px) {
		.week-row {
			flex-wrap: wrap;
		}

		.week-range {
			flex-basis: 100%;
		}
	}

	.days-close {
		margin: 0;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 6px;
		color: var(--warn);
	}

	.from-profile {
		margin: 0;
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
