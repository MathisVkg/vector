<script lang="ts">
	import { Activation } from '#lib/plans/activate.svelte.js';
	import ReplacePlanSheet from '#lib/components/plan/ReplacePlanSheet.svelte';
	import { invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { CalendarDays, Mountain, Moon } from '@lucide/svelte';
	import { onDestroy, untrack } from 'svelte';
	import { MediaQuery } from 'svelte/reactivity';
	import type {
		Activity,
		PlanItemRead,
		PlanRead,
		PlanSessionRead,
		SetValues
	} from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import ExerciseCard from '#lib/components/ExerciseCard.svelte';
	import ActivitySheet from '#lib/components/training/ActivitySheet.svelte';
	import EditSetSheet from '#lib/components/training/EditSetSheet.svelte';
	import FinishSheet from '#lib/components/training/FinishSheet.svelte';
	import RestBar from '#lib/components/training/RestBar.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import EmptyState from '#lib/components/ui/EmptyState.svelte';
	import Toast from '#lib/components/ui/Toast.svelte';
	import { Training } from '#lib/training/controller.svelte.js';
	import {
		setText,
		summary as finishSummary,
		withRounds,
		type LocalSet
	} from '#lib/training/logic.js';
	import { label } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import {
		checkDue,
		isMobilityDay,
		localIsoDate,
		mobilityMinutes,
		orderedItems,
		selection,
		sessionSummary,
		todayState,
		weekStrip
	} from '#lib/today.js';
	import { planSubtitle } from '#lib/plans/subtitle.js';
	import { dayMonth } from '#lib/plans/view.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	// TASK-016: activate this week's draft from Today
	const activation = new Activation(() => invalidate('app:plans'));
	const activating = $derived(activation.busy);
	const activateError = $derived(activation.error);
	const activateReady = (id: number) => activation.run(id);

	const wide = new MediaQuery('min-width: 800px');
	const today = localIsoDate(new Date());

	let swapped = $state<PlanRead | null>(null);
	function onSwapped(p: PlanRead) {
		swapped = p;
	}
	const plan = $derived(swapped ?? (data.current.ok ? data.current.data : null));
	const view = $derived(todayState(plan, today));
	const strip = $derived(plan ? weekStrip(plan, today) : []);

	// Day tapped in the week strip (null = default: today, or the next session on a rest day).
	// A session in progress (page reload) opens on its day.
	let picked = $state<string | null>(
		untrack(() => {
			const s = data.session;
			const p = data.current.ok ? data.current.data : null;
			return p?.sessions.find((x) => x.id === s?.plan_session_id)?.date ?? null;
		})
	);

	// --- training (TASK-010) ----------------------------------------------------------------
	const training = new Training(
		untrack(() => data.session),
		untrack(() => data.lastLoads)
	);
	onDestroy(() => training.dispose());
	$effect(() => {
		training.rests = data.rests;
		training.restMode = data.restMode;
	});

	type LogState = 'active' | 'ready' | 'future' | 'done' | 'none';
	function logStateOf(ps: PlanSessionRead): LogState {
		if (training.isFor(ps.id)) return 'active';
		const finishedHere =
			training.session?.plan_session_id === ps.id && training.session.status === 'completed';
		if (finishedHere || ps.log_status === 'completed') return 'done';
		if (!plan || plan.status !== 'active') return 'none';
		if (ps.date > today) return 'future';
		return 'ready';
	}

	const trainingSession = $derived(
		plan?.sessions.find((x) => x.id === training.session?.plan_session_id) ?? null
	);
	// TASK-021: a hold that ends logs its round (the open session's items)
	$effect(() => {
		training.bindSession(trainingSession);
	});
	const mobilityOpen = $derived(Boolean(trainingSession && isMobilityDay(trainingSession)));
	const checksDue = $derived(plan ? checkDue(plan, data.mobility, today) : false);

	async function startSession(ps: PlanSessionRead) {
		await training.start(ps.id);
		if (training.isFor(ps.id)) picked = ps.date;
	}

	// edit a logged set (tap a filled segment)
	let editOpen = $state(false);
	let editItem = $state<PlanItemRead | null>(null);
	let editing = $state<LocalSet | null>(null);
	function saveEdit(values: SetValues) {
		if (editing) void training.edit(editing.clientId, values);
	}
	function openEdit(item: PlanItemRead, set: LocalSet) {
		editItem = item;
		editing = set;
		editOpen = true;
	}

	// finish
	let finishOpen = $state(false);
	let toast = $state<string | null>(null);
	const finishInfo = $derived(
		trainingSession && training.session
			? finishSummary(
					withRounds(trainingSession, training.rounds),
					training.sets,
					Date.parse(training.session.started_at),
					training.now
				)
			: null
	);
	function openFinish() {
		training.now = Date.now();
		finishOpen = true;
	}
	async function finish(body: {
		effort: number | null;
		note: string | null;
		pain: string[];
		feeling?: 'looser' | 'same' | 'tighter' | null;
	}) {
		const done = await training.finish(body);
		if (done) {
			finishOpen = false;
			toast = m.session_saved({ n: String(done.sets.length) });
			await invalidate('app:plans');
		}
	}

	// undo toast: "Set 2 logged · 15.65 kg × 10 · Undo"
	let undoMessage = $state<string | null>(null);
	$effect(() => {
		const u = training.undo;
		undoMessage = u ? m.undo_set_logged({ n: String(u.index), text: setText(u.values) }) : null;
	});

	// activities (§7): "Log activity", marks in the week strip
	let activityOpen = $state(false);
	let activities = $state<Activity[]>(untrack(() => data.activities));
	const activityDays = $derived(new Set(activities.map((a) => a.date)));
	function activityAdded(a: Activity) {
		activities = [...activities, a];
		toast = m.activity_saved({ sport: label('sport', a.sport) });
	}
	const sel = $derived(plan ? selection(plan, today, picked) : null);
	const shown = $derived(sel?.session ?? null);

	function longDate(iso: string): string {
		const [y, mo, d] = iso.split('-').map(Number);
		return new Date(y, mo - 1, d).toLocaleDateString('en-GB', {
			weekday: 'long',
			day: 'numeric',
			month: 'long'
		});
	}

	/** "Wed 2" */
	function shortDay(iso: string, weekday: string): string {
		return `${label('weekday', weekday)} ${Number(iso.slice(8, 10))}`;
	}

	const workTitle = $derived.by(() => {
		if (!sel?.session) return '';
		if (sel.mode === 'today') return m.today_work();
		const s = sel.session;
		const args = { day: shortDay(s.date, s.weekday), name: s.template };
		return sel.mode === 'next' ? m.today_up_next(args) : m.today_day_title(args);
	});

	function fixedMinutes(name: 'warmup' | 'cooldown'): number {
		const b = shown?.fixed_blocks.find((f) => f.name === name);
		return b ? Math.round(b.duration_sec / 60) : 0;
	}

	// Arrow keys move between the strip buttons; Enter / Space select, as for any button.
	function stripKey(event: KeyboardEvent) {
		if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
		const buttons = [
			...(event.currentTarget as HTMLElement).querySelectorAll<HTMLButtonElement>('button')
		];
		const i = buttons.indexOf(document.activeElement as HTMLButtonElement);
		if (i < 0) return;
		event.preventDefault();
		const step = event.key === 'ArrowRight' ? 1 : -1;
		buttons[(i + step + buttons.length) % buttons.length].focus();
	}
</script>

{#if !data.current.ok && data.current.error.status !== 404}
	<ErrorBox error={data.current.error} />
{:else if view.kind === 'no_plan'}
	<p class="overline">{longDate(today)}</p>
	{#if data.readyWeek}
		{@const ready = data.readyWeek}
		<!-- TASK-016: a draft of this week is waiting: activate it here -->
		<EmptyState
			title={m.today_week_ready()}
			text={m.today_week_ready_text({ date: dayMonth(ready.week_start) })}
		>
			{#snippet icon()}<CalendarDays />{/snippet}
			{#snippet action()}
				<div class="row">
					<Button href={resolve('/plan/[id]', { id: String(ready.id) })}>
						{m.block_open_week()}
					</Button>
					<Button variant="primary" onclick={() => activateReady(ready.id)} disabled={activating}>
						{m.plan_activate()}
					</Button>
				</div>
				{#if activateError}<p class="form-error" role="alert">{activateError}</p>{/if}
				{#if activation.notice}<p class="muted small" role="status">{activation.notice}</p>{/if}
			{/snippet}
		</EmptyState>
	{:else}
		<EmptyState title={m.today_no_plan()} text={m.today_no_plan_text()}>
			{#snippet icon()}<CalendarDays />{/snippet}
			{#snippet action()}<Button variant="primary" href={resolve('/plan')}>
					{m.today_go_plan()}
				</Button>{/snippet}
		</EmptyState>
	{/if}
{:else if plan}
	{#if view.kind === 'training'}
		{@const s = view.session}
		{@const sum = sessionSummary(s)}
		<section class="hero">
			<div class="hero-text">
				<p class="overline">{longDate(today)}</p>
				<h1>{m.plan_session({ name: s.template })}</h1>
				<p class="muted small week-line">{planSubtitle(plan)}</p>
				<div class="numbers">
					<span><b>{sum.minutes}</b> {m.today_min()}</span>
					<span><b>{sum.exercises}</b> {m.today_exercises()}</span>
					<span><b>{sum.sets}</b> {m.today_sets()}</span>
				</div>
			</div>
			<div class="hero-actions">
				<Button href={resolve('/plan/[id]', { id: String(plan.id) })}>{m.today_week_view()}</Button>
				<Button onclick={() => (activityOpen = true)}>
					<Mountain aria-hidden="true" />{m.activity_log()}
				</Button>
				{@render sessionAction(s)}
			</div>
		</section>
	{:else if view.kind === 'mobility'}
		{@const s = view.session}
		<!-- TASK-021: a rest day with a mobility session: "Mobility · 15 min" -->
		<section class="hero">
			<div class="hero-text">
				<p class="overline">{longDate(today)} · {m.today_rest()}</p>
				<h1>{m.mobility_session({ min: String(s.length_min ?? Math.round(s.estimated_min)) })}</h1>
				<p class="muted small week-line">{planSubtitle(plan)}</p>
				<div class="numbers">
					<span><b>{s.items.length}</b> {m.mobility_items()}</span>
				</div>
			</div>
			<div class="hero-actions">
				<Button href={resolve('/plan/[id]', { id: String(plan.id) })}>{m.today_week_view()}</Button>
				<Button onclick={() => (activityOpen = true)}>
					<Mountain aria-hidden="true" />{m.activity_log()}
				</Button>
				{@render sessionAction(s)}
			</div>
		</section>
	{:else}
		<section class="hero">
			<div class="hero-text">
				<p class="overline">{longDate(today)}</p>
				<h1>{m.today_rest()}</h1>
				<p class="muted small week-line">{planSubtitle(plan)}</p>
				{#if view.next}
					<p class="next">
						{m.today_next({ day: longDate(view.next.date), name: view.next.template })}
					</p>
				{:else}
					<p class="next">{m.today_week_done()}</p>
				{/if}
			</div>
			<div class="hero-actions">
				<Button href={resolve('/plan/[id]', { id: String(plan.id) })}>
					<Moon aria-hidden="true" size={16} />{m.today_week_view()}
				</Button>
				<Button onclick={() => (activityOpen = true)}>
					<Mountain aria-hidden="true" />{m.activity_log()}
				</Button>
			</div>
		</section>
	{/if}

	{#if plan.logs_changed}<p class="muted small">{m.plan_logs_changed()}</p>{/if}
	{#if checksDue}
		<p class="checks-due">
			{m.mobility_check_due()}
			<a href={resolve('/profile')}>{m.mobility_check_open()}</a>
		</p>
	{/if}

	<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
	<ol class="strip" aria-label={m.today_week()} onkeydown={stripKey}>
		{#each strip as d (d.date)}
			<li>
				<button
					type="button"
					class={d.kind}
					class:selected={sel?.date === d.date}
					aria-pressed={sel?.date === d.date}
					aria-current={d.isToday ? 'date' : undefined}
					onclick={() => (picked = d.date)}
				>
					<span class="dow" aria-hidden="true">{label('weekday', d.weekday)}</span>
					<span class="tpl" class:mob={d.mobility} aria-hidden="true">{d.template ?? '–'}</span>
					{#if activityDays.has(d.date)}<span class="act" aria-hidden="true"></span>{/if}
					<span class="visually-hidden">
						{shortDay(d.date, d.weekday)} ·
						{d.mobility
							? m.mobility_title()
							: d.template
								? m.plan_session({ name: d.template })
								: m.today_rest()}
						{activityDays.has(d.date) ? ' · ' + m.activity_day() : ''}
					</span>
				</button>
			</li>
		{/each}
	</ol>

	{#if shown}
		{@const all = orderedItems(shown)}
		{@const mobilityDay = isMobilityDay(shown)}
		{@const items = mobilityDay ? all : all.filter((i) => i.block !== 'mobility')}
		{@const part = mobilityDay ? [] : all.filter((i) => i.block === 'mobility')}
		<section class="work" aria-labelledby="work-title">
			<div class="work-head">
				<h2 id="work-title" aria-live="polite">{workTitle}</h2>
				{#if sel?.mode !== 'today'}{@render sessionAction(shown)}{/if}
				{#if mobilityDay}
					<span class="muted small">{m.mobility_safety()}</span>
				{:else if wide.current}
					<span class="muted small">
						{m.today_warmup_cooldown({
							warmup: String(fixedMinutes('warmup')),
							cooldown: String(fixedMinutes('cooldown'))
						})}
					</span>
				{/if}
			</div>
			{#if wide.current}
				<ol class="rail" aria-label={workTitle}>
					{#each items as item, i (item.id)}
						<li>
							<ExerciseCard
								{item}
								index={i}
								planId={plan.id}
								onswapped={onSwapped}
								{training}
								planSession={shown}
								logState={logStateOf(shown)}
								onedit={openEdit}
								weekSessions={plan.sessions}
								sessionId={shown.id}
							/>
						</li>
					{/each}
				</ol>
			{:else}
				{#if !mobilityDay}
					<div class="slim">{m.plan_block_warmup()} · {fixedMinutes('warmup')} min</div>
				{/if}
				<ol class="stack-list" aria-label={workTitle}>
					{#each items as item, i (item.id)}
						<li>
							<ExerciseCard
								{item}
								index={i}
								planId={plan.id}
								compact
								onswapped={onSwapped}
								{training}
								planSession={shown}
								logState={logStateOf(shown)}
								onedit={openEdit}
								weekSessions={plan.sessions}
								sessionId={shown.id}
							/>
						</li>
					{/each}
				</ol>
				{#if !mobilityDay && !part.length}
					<div class="slim">{m.plan_block_cooldown()} · {fixedMinutes('cooldown')} min</div>
				{/if}
			{/if}
			{#if part.length}
				<!-- TASK-021: the mobility part, in place of the cool-down -->
				<div class="slim mob-head">
					{m.mobility_part({ min: String(mobilityMinutes(shown)) })}
					<span class="muted small">{m.mobility_safety()}</span>
				</div>
				<ol class={wide.current ? 'rail' : 'stack-list'} aria-label={m.mobility_title()}>
					{#each part as item, i (item.id)}
						<li>
							<ExerciseCard
								{item}
								index={items.length + i}
								planId={plan.id}
								compact={!wide.current}
								onswapped={onSwapped}
								{training}
								planSession={shown}
								logState={logStateOf(shown)}
								onedit={openEdit}
								weekSessions={plan.sessions}
								sessionId={shown.id}
							/>
						</li>
					{/each}
				</ol>
			{/if}
			{#if training.isFor(shown.id)}
				<div class="finish-row">
					<Button variant="primary" onclick={openFinish}>{m.session_finish()}</Button>
					<Button variant="ghost" onclick={() => training.abandon()}>{m.session_abandon()}</Button>
				</div>
			{/if}
		</section>
	{:else}
		<section class="done">
			<h2>{m.today_no_more()}</h2>
			<Button variant="primary" href={resolve('/plan')}>{m.plan_next_week()}</Button>
		</section>
	{/if}

	{#if training.error}<p class="form-error" role="alert">{training.error}</p>{/if}

	{#if data.planning}
		<a class="planning" href={resolve('/plan')}>{m.job_planning_today()}</a>
	{/if}

	{#if training.active}
		<RestBar {training} onfinish={openFinish} />
	{/if}
	<EditSetSheet
		bind:open={editOpen}
		item={editItem}
		set={editing}
		onsave={saveEdit}
		onremove={() => editing && training.remove(editing.clientId)}
	/>
	{#if finishInfo}
		<FinishSheet
			bind:open={finishOpen}
			summary={finishInfo}
			consent={data.consent}
			busy={training.busy}
			mobility={mobilityOpen}
			onfinish={finish}
		/>
	{/if}
	<ActivitySheet bind:open={activityOpen} {today} onadded={activityAdded} />
{/if}

<Toast bind:message={undoMessage} duration={6000}>
	{#snippet action()}
		<button type="button" class="undo" onclick={() => training.undoLast()}>{m.undo()}</button>
	{/snippet}
</Toast>
<Toast bind:message={toast} />

{#snippet sessionAction(ps: PlanSessionRead | null)}
	{#if ps}
		{@const st = logStateOf(ps)}
		{#if st === 'active'}
			<Button variant="primary" onclick={openFinish}>{m.session_finish()}</Button>
		{:else if st === 'ready'}
			{#if training.active}
				<Button
					onclick={() => (picked = trainingSession?.date ?? picked)}
					disabled={!trainingSession}
				>
					{m.session_back_to_current()}
				</Button>
			{:else}
				<Button variant="primary" disabled={training.busy} onclick={() => startSession(ps)}>
					{ps.date === today ? m.today_start() : m.session_log_past()}
				</Button>
			{/if}
		{:else if st === 'done'}
			<span class="badge ok">{m.session_done()}</span>
		{:else if st === 'future'}
			<span class="muted small">{m.card_log_future()}</span>
		{/if}
	{/if}
{/snippet}

<ReplacePlanSheet {activation} />

<style>
	.hero {
		display: flex;
		align-items: flex-end;
		justify-content: space-between;
		gap: var(--space-5);
		margin-bottom: var(--space-5);
	}

	.hero-text {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.overline {
		margin: 0;
	}

	.week-line {
		margin: 0;
	}

	.checks-due {
		margin: 0 0 var(--space-3);
		color: var(--text-2);
	}

	.mob-head {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		align-items: baseline;
		margin-top: var(--space-4);
	}

	.tpl.mob {
		font-style: italic;
	}

	h1 {
		margin: 0;
		font-size: 48px;
		line-height: 1;
	}

	.numbers {
		display: flex;
		gap: 18px;
		color: var(--text-2);
	}

	.numbers b {
		color: var(--text);
		font-size: 20px;
	}

	.next {
		margin: 0;
		color: var(--text-2);
	}

	.hero-actions {
		display: flex;
		flex-wrap: wrap;
		gap: 10px;
		justify-content: flex-end;
		align-items: center;
	}

	.soon {
		flex-basis: 100%;
		margin: 0;
		font-size: 12px;
		color: var(--muted);
		text-align: right;
	}

	.strip {
		list-style: none;
		margin: 0 0 28px;
		padding: 0;
		display: grid;
		grid-template-columns: repeat(7, minmax(0, 1fr));
		gap: var(--space-2);
	}

	.strip button {
		width: 100%;
		min-height: var(--touch);
		padding: 10px 12px;
		border-radius: var(--radius-control);
		border: 1px solid transparent;
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 2px;
		font: inherit;
		text-align: left;
		cursor: pointer;
	}

	.dow {
		font-size: 12px;
		opacity: 0.85;
	}

	.tpl {
		font: 700 18px var(--font-display);
	}

	.strip .today {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--on-accent);
	}

	.strip .train {
		background: var(--surface);
		border-color: var(--border-strong);
		color: var(--text);
	}

	.strip .rest {
		background: var(--surface-nav);
		color: var(--muted);
	}

	.strip .train:hover,
	.strip .rest:hover {
		background: var(--surface-2);
	}

	/* Selected = a white ring outside the button, separate from today's accent fill,
	   so "today" and "selected" can both be seen at once. */
	.strip button.selected {
		outline: 2px solid var(--text);
		outline-offset: 2px;
	}

	.strip button:focus-visible {
		outline: var(--focus-ring);
		outline-offset: 2px;
	}

	.strip button.selected:focus-visible {
		outline: 2px solid var(--text);
		box-shadow: 0 0 0 6px var(--accent);
	}

	.done {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: var(--space-3);
		padding: var(--space-5);
		border: 1px dashed var(--border-strong);
		border-radius: var(--radius-card);
	}

	.done h2 {
		margin: 0;
	}

	.work {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}

	.work-head {
		display: flex;
		justify-content: space-between;
		align-items: baseline;
		gap: var(--space-3);
	}

	.work-head h2 {
		margin: 0;
		flex: 1;
	}

	.planning {
		display: inline-block;
		margin-top: var(--space-4);
		padding: 6px 12px;
		border-radius: var(--radius-pill);
		border: 1px solid var(--accent);
		color: var(--accent);
		font-size: 13px;
		text-decoration: none;
	}

	.finish-row {
		display: flex;
		gap: var(--space-3);
		justify-content: center;
		padding: var(--space-3) 0 var(--space-6);
	}

	.undo {
		min-height: 36px;
		padding: 0 12px;
		background: none;
		border: none;
		color: var(--accent);
		font-weight: 700;
	}

	.strip button {
		position: relative;
	}

	/* activity day (§7): a small dot in the corner */
	.act {
		position: absolute;
		top: 6px;
		right: 8px;
		width: 7px;
		height: 7px;
		border-radius: 50%;
		background: var(--warn);
	}

	.rail {
		list-style: none;
		margin: 0;
		padding: 0 0 12px;
		display: flex;
		gap: 14px;
		overflow-x: auto;
		scroll-snap-type: x mandatory;
		scrollbar-color: var(--border-strong) transparent;
	}

	.rail::-webkit-scrollbar {
		height: 8px;
	}

	.rail::-webkit-scrollbar-thumb {
		background: var(--border-strong);
		border-radius: 8px;
	}

	.rail > li {
		flex: none;
		width: 264px;
		scroll-snap-align: start;
		display: flex;
	}

	.rail > li > :global(*) {
		flex: 1;
	}

	/* TASK-016: from about 1000 px the cards wrap in a grid, so the whole session is in view */
	@media (min-width: 1000px) {
		.rail {
			display: grid;
			grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
			overflow-x: visible;
			scroll-snap-type: none;
			padding-bottom: 0;
		}

		.rail > li {
			width: auto;
		}
	}

	.stack-list {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 10px;
	}

	.slim {
		padding: 12px 14px;
		border-radius: 14px;
		border: 1px dashed var(--border-strong);
		font-size: 14px;
		color: var(--muted);
	}

	@media (max-width: 799px) {
		.hero {
			flex-direction: column;
			align-items: stretch;
			gap: var(--space-3);
		}

		h1 {
			font-size: 40px;
		}

		.numbers {
			gap: var(--space-4);
			font-size: 14px;
		}

		.numbers b {
			font-size: 18px;
		}

		.hero-actions {
			justify-content: stretch;
		}

		.hero-actions :global(.btn) {
			flex: 1;
		}

		.soon {
			text-align: center;
		}

		.strip {
			gap: 5px;
			margin-bottom: var(--space-4);
		}

		.strip button {
			padding: 6px 0;
			border-radius: 10px;
			text-align: center;
			align-items: center;
		}

		.strip button.selected {
			outline-offset: 1px;
		}

		.dow {
			font-size: 10px;
		}

		.tpl {
			font-size: 15px;
		}
	}
</style>
