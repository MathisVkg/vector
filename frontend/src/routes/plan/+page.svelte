<script lang="ts">
	import { stateTone } from '#lib/plans/view.js';
	import { Activation } from '#lib/plans/activate.svelte.js';
	import ReplacePlanSheet from '#lib/components/plan/ReplacePlanSheet.svelte';
	import { errorMessage } from '#lib/api/errors.js';
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import {
		CalendarCheck,
		CalendarDays,
		ChevronDown,
		ChevronRight,
		History,
		Layers,
		Mountain,
		Trash2
	} from '@lucide/svelte';
	import { api, ApiError } from '#lib/api/client.js';
	import type { BlockRead, JobRead, PlanListItem, Weekday } from '#lib/api/types.js';
	import { onMount } from 'svelte';
	import JobProgress from '#lib/components/plan/JobProgress.svelte';
	import PlanSheet from '#lib/components/plan/PlanSheet.svelte';
	import { jobActive, shownJob } from '#lib/plans/assistant.js';
	import DeletePlanSheet from '#lib/components/plan/DeletePlanSheet.svelte';
	import IconButton from '#lib/components/ui/IconButton.svelte';
	import { suggestClimbingMode } from '#lib/plans/delete.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import PlanColumns from '#lib/components/plan/PlanColumns.svelte';
	import Badge from '#lib/components/ui/Badge.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import Sheet from '#lib/components/ui/Sheet.svelte';
	import Toast from '#lib/components/ui/Toast.svelte';
	import { goalLabel, goalOrModeLabel, label, message } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { localIsoDate } from '#lib/today.js';
	import {
		CONFIRM_MS,
		currentBlock,
		jobOutcome,
		nextMonday,
		PAST_SHOWN,
		planPage,
		type BlockStep,
		type PlanEntry
	} from '#lib/plans/planpage.js';
	import { planSubtitle } from '#lib/plans/subtitle.js';
	import { dayMonth, dayMonthShort } from '#lib/plans/view.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const current = $derived(data.current.ok ? data.current.data : null);
	const rules = $derived(data.rules.ok ? data.rules.data : null);
	const goals = $derived(data.goals.ok ? data.goals.data : null);
	const profile = $derived(data.me.ok ? data.me.data.profile : null);
	const today = localIsoDate(new Date());

	// §7: never switched automatically, only suggested
	const suggestClimbing = $derived(
		suggestClimbingMode(profile?.goal_mode ?? null, data.activities, today)
	);

	// TASK-014: one "Plan" button (week or block); an active block plans its next week on its card
	let sheetOpen = $state(false);
	// TASK-023: the onboarding ends here with `?sheet=open&days=mon,wed,fri`: the sheet opens
	// with those days (sessions and length come from the profile it just saved)
	const WEEKDAYS: Weekday[] = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
	let sheetDays = $state<Weekday[] | undefined>(undefined);
	onMount(() => {
		const params = new URLSearchParams(location.search);
		if (params.get('sheet') !== 'open') return;
		const days = (params.get('days') ?? '')
			.split(',')
			.filter((d): d is Weekday => WEEKDAYS.includes(d as Weekday));
		sheetDays = days.length ? days : undefined;
		sheetOpen = true;
		void goto(resolve('/plan'), { shallow: true, replace: true });
	});
	let job = $state<JobRead | null>(null);
	let dismissed = $state<number[]>([]);
	$effect(() => {
		const j = shownJob(data.latestJob);
		// TASK-016: a done job is never shown again (it closed itself with a confirmation)
		if (!j || job || dismissed.includes(j.id) || j.status === 'done') return;
		job = j;
	});
	function started(j: JobRead) {
		sheetOpen = false;
		job = j;
	}
	function closed(j: JobRead) {
		dismissed = [...dismissed, j.id];
		job = null;
	}
	// TASK-016: after success the card closes by itself: "Block ready · Open" for about 6 s
	let confirm = $state<string | null>(null);
	let confirmTarget = $state<{ kind: 'block' | 'plan'; id: number } | null>(null);
	async function finished(j: JobRead) {
		await invalidate('app:plans');
		const out = jobOutcome(j);
		if (!out) return; // failed or stopped: the card stays (Retry / Close)
		closed(j);
		api.closeJob(j.id).catch(() => {}); // forgotten on the server too
		confirm = message(out.key);
		confirmTarget = out.target;
	}

	const plans = $derived(data.plans.ok ? data.plans.data : []);
	const block = $derived(currentBlock(plans, data.blocks, today));
	// TASK-016 / 026: one order and one main action (Current block → This week → Your plans)
	const page = $derived(planPage(plans, today, block, data.blocks));
	const week = $derived(page.thisWeek);
	const activation = new Activation(() => invalidate('app:plans'));
	const activating = $derived(activation.busy);
	const activateError = $derived(activation.error);
	async function activateWeek() {
		if (week.plan) await activation.run(week.plan.id);
	}
	const blockGoal = $derived(
		block ? goalLabel(block.goal_id ?? goals?.default_goal ?? 'general_fitness') : ''
	);
	const weekGoal = $derived(
		week.plan ? goalOrModeLabel(week.plan.goal_id, week.plan.goal_mode) : ''
	);
	const weekLine = $derived(
		week.plan
			? [
					m.plan_week_of({ date: dayMonth(week.plan.week_start) }),
					week.state === 'done'
						? m.this_week_done_text({ goal: weekGoal, total: String(week.total) })
						: null,
					current?.id === week.plan.id ? planSubtitle(current, week.state === 'draft') : null
				]
					.filter(Boolean)
					.join(' · ')
			: ''
	);
	let weekError = $state<string | null>(null);
	let weekBusy = $state(false);

	// TASK-022: "Add mobility to this week" moved into the Plan sheet ("Mobility only")
	async function planBlockWeek() {
		if (!block) return;
		weekBusy = true;
		weekError = null;
		try {
			started(await api.nextBlockWeek(block.id));
		} catch (err) {
			weekError =
				err instanceof ApiError && (err.detail ?? '').includes('JOB_RUNNING')
					? m.block_job_running()
					: errorMessage(err);
		} finally {
			weekBusy = false;
		}
	}
	// "Plan next week" (a done week without a block): the sheet starts on next Monday
	let sheetWeek = $state<string | undefined>(undefined);
	// TASK-026: "Plan next block": the sheet starts from the current block's choices
	let sheetFrom = $state<BlockRead | null>(null);
	function openSheet(next = false) {
		sheetWeek = next ? nextMonday(today) : undefined;
		sheetFrom = null;
		sheetOpen = true;
	}
	function planNextBlock() {
		if (!block || !page.block) return;
		// its last week still runs: from next Monday; it is over: the sheet's usual start
		sheetWeek = page.block.ended ? undefined : nextMonday(today);
		sheetFrom = block;
		sheetOpen = true;
	}
	function stepText(s: BlockStep): string {
		const n = String(s.week);
		if (s.state === 'done') return m.block_step_done({ n });
		return s.state === 'current' ? m.block_step_current({ n }) : m.block_step_next({ n });
	}
	let openBlocks = $state<number[]>([]); // "Your plans": block rows are collapsed by default
	function toggleBlock(id: number) {
		openBlocks = openBlocks.includes(id) ? openBlocks.filter((x) => x !== id) : [...openBlocks, id];
	}
	let showAllPast = $state(false);
	const pastShown = $derived(showAllPast ? page.past : page.past.slice(0, PAST_SHOWN));

	let deleting = $state<PlanListItem | null>(null);
	let deleteOpen = $state(false);
	function askDelete(p: PlanListItem) {
		deleting = p;
		deleteOpen = true;
	}
</script>

{#if suggestClimbing}
	<aside class="suggest" aria-label={m.climbing_suggest_title()}>
		<Mountain aria-hidden="true" />
		<div>
			<strong>{m.climbing_suggest_title()}</strong>
			<p>{m.climbing_suggest_text()}</p>
		</div>
		<Button href={resolve('/profile')}>{m.climbing_suggest_action()}</Button>
	</aside>
{/if}

{#if job}
	<div class="job-wrap">
		<JobProgress {job} onfinish={finished} onclose={closed} onretry={(j: JobRead) => (job = j)} />
	</div>
{/if}

<!-- TASK-016: 1. the header; the Plan button is the main action only without a block and
     without a plan this week -->
<div class="page-head">
	<h1>{m.plan_title()}</h1>
	<div class="row">
		<Button
			variant={page.headerPrimary ? 'primary' : 'secondary'}
			onclick={() => openSheet()}
			disabled={!rules || !goals || jobActive(job)}
		>
			{m.sheet_plan()}
		</Button>
	</div>
</div>

{#if !data.plans.ok}
	<ErrorBox error={data.plans.error} />
{:else}
	<!-- 2. TASK-026: the current block, above the week: its progress, and "Plan next block" from
	     its last week on -->
	{#if block && page.block}
		{@const card = page.block}
		<section class="card block-card" aria-labelledby="block-title">
			<Layers aria-hidden="true" />
			<div>
				<p class="eyebrow">{m.block_card_title()}</p>
				<strong id="block-title">{blockGoal}</strong>
				<p class="muted small">
					{#if card.ended}
						{m.block_card_ended({ total: String(block.weeks) })}
					{:else if card.week === 0}
						{m.block_card_starts({ date: dayMonth(block.start_week) })}
					{:else}
						{m.block_card_week({ n: String(card.week), total: String(block.weeks) })}
					{/if}
				</p>
				{#if weekError}<p class="form-error" role="alert">{weekError}</p>{/if}
			</div>
			<ol class="steps">
				{#each card.steps as s (s.week)}
					<li class={s.state} aria-current={s.state === 'current' ? 'step' : undefined}>
						<span class="bar" aria-hidden="true"></span>
						<span class="visually-hidden">{stepText(s)}</span>
						{#if s.deload}<span class="deload">{m.block_card_deload()}</span>{/if}
					</li>
				{/each}
			</ol>
			<div class="row">
				<Button href={resolve('/blocks/[id]', { id: String(block.id) })}>{m.block_open()}</Button>
				{#if card.planNext}
					<Button
						variant="primary"
						onclick={planNextBlock}
						disabled={!rules || !goals || jobActive(job)}
					>
						{m.block_plan_next()}
					</Button>
				{:else if card.planned}
					<Button variant="ghost" href={resolve('/plan/[id]', { id: String(card.planned.planId) })}>
						{m.block_week_planned({ n: String(card.planned.week) })} · {m.common_open()}
					</Button>
				{:else if card.next !== null}
					<Button
						variant={card.primary ? 'primary' : 'secondary'}
						onclick={planBlockWeek}
						disabled={weekBusy || jobActive(job)}
					>
						{m.block_plan_week({ n: String(card.next) })}
					</Button>
				{/if}
			</div>
		</section>
	{/if}

	<!-- 3. This week: one main action per state -->
	<section class="card this-week" aria-labelledby="week-title">
		{#if week.state === 'done'}<CalendarCheck aria-hidden="true" />{:else}<CalendarDays
				aria-hidden="true"
			/>{/if}
		<div>
			<p class="eyebrow">{m.this_week_title()}</p>
			<strong id="week-title">
				{#if week.state === 'draft'}
					{week.blockWeek
						? m.plan_block_week_ready({ n: String(week.blockWeek) })
						: m.this_week_draft()}
				{:else if week.state === 'active'}
					{m.this_week_active({
						goal: weekGoal,
						done: String(week.done),
						total: String(week.total)
					})}
				{:else if week.state === 'done'}
					{m.this_week_done()}
				{:else}
					{m.this_week_none()}
				{/if}
			</strong>
			<p class="muted small">
				{#if week.plan}
					{weekLine}
				{:else if week.main !== 'block'}
					{m.this_week_none_text()}
				{/if}
				{#if week.main === 'block' && page.block?.next}
					{week.plan ? ' · ' : ''}{m.this_week_see_block({ n: String(page.block.next) })}
				{/if}
			</p>
			{#if activateError}<p class="form-error" role="alert">{activateError}</p>{/if}
			{#if activation.notice}<p class="muted small" role="status">{activation.notice}</p>{/if}
		</div>
		<div class="row">
			{#if week.open && week.plan}
				<Button href={resolve('/plan/[id]', { id: String(week.plan.id) })}>
					{m.block_open_week()}
				</Button>
			{/if}
			{#if week.main === 'activate'}
				<Button variant="primary" onclick={activateWeek} disabled={activating}>
					{m.plan_activate()}
				</Button>
			{:else if week.main === 'today'}
				<Button variant="primary" href={resolve('/')}>{m.this_week_go_today()}</Button>
			{:else if week.main === 'open_next' && week.next}
				<Button variant="primary" href={resolve('/plan/[id]', { id: String(week.next.planId) })}>
					{week.next.week
						? m.block_week_planned({ n: String(week.next.week) })
						: m.this_week_next_planned()} · {m.common_open()}
				</Button>
			{:else if week.main === 'plan_next'}
				<Button
					variant="primary"
					onclick={() => openSheet(true)}
					disabled={!rules || !goals || jobActive(job)}
				>
					{m.this_week_plan_next()}
				</Button>
			{/if}
		</div>
	</section>

	{#if current && (week.state === 'active' || week.state === 'done') && week.plan?.id === current.id}
		<div class="week-columns"><PlanColumns plan={current} {today} /></div>
	{/if}

	<!-- 4. every other plan: upcoming first, earlier weeks collapsed after 3 -->
	<section class="plans">
		<div class="plans-head">
			<h2>{m.plan_list()}</h2>
			<Button variant="ghost" href={resolve('/history')}>
				<History aria-hidden="true" />{m.history_title()}
			</Button>
		</div>
		{#if !page.upcoming.length && !page.past.length}
			<p class="muted">{m.plan_list_empty()}</p>
		{/if}
		{#if page.upcoming.length}
			<ul>
				{#each page.upcoming as e (e.key)}{@render entryRow(e)}{/each}
			</ul>
		{/if}
		{#if page.past.length}
			<h3 class="muted small earlier">{m.plan_list_earlier()}</h3>
			<ul>
				{#each pastShown as e (e.key)}{@render entryRow(e)}{/each}
			</ul>
			{#if page.past.length > PAST_SHOWN}
				<Button variant="ghost" onclick={() => (showAllPast = !showAllPast)}>
					{showAllPast
						? m.plan_list_show_less()
						: m.plan_list_show_all({ n: String(page.past.length) })}
				</Button>
			{/if}
		{/if}
	</section>
{/if}

{#snippet entryRow(e: PlanEntry)}
	{#if e.kind === 'plan'}
		{@render planRow(e.plan)}
	{:else}
		{@const open = openBlocks.includes(e.block.id)}
		<!-- TASK-026: a block is one row; its weeks open under it -->
		<li class="block-entry">
			<div class="plan-row">
				<button
					type="button"
					class="block-row"
					aria-expanded={open}
					aria-controls="block-weeks-{e.block.id}"
					onclick={() => toggleBlock(e.block.id)}
				>
					<ChevronDown aria-hidden="true" class={open ? 'chev open' : 'chev'} />
					<span class="when">
						{m.plan_list_block_row({
							goal: goalLabel(e.block.goal_id ?? goals?.default_goal ?? 'general_fitness'),
							from: dayMonthShort(e.start),
							to: dayMonthShort(e.end),
							weeks: String(e.block.weeks)
						})}
					</span>
				</button>
				<Button variant="ghost" href={resolve('/blocks/[id]', { id: String(e.block.id) })}>
					{m.block_open()}
				</Button>
			</div>
			{#if open}
				<ul id="block-weeks-{e.block.id}" class="block-weeks">
					{#each e.plans as p (p.id)}{@render planRow(p, true)}{/each}
				</ul>
			{/if}
		</li>
	{/if}
{/snippet}

{#snippet planRow(p: PlanListItem, inBlock = false)}
	<li class="plan-row">
		<a href={resolve('/plan/[id]', { id: String(p.id) })}>
			<span class="when">{m.plan_week_of({ date: dayMonth(p.week_start) })}</span>
			<Badge tone={stateTone(p.state)}>{label('plan_state', p.state ?? p.status)}</Badge>
			{#if inBlock && p.week_index}
				<span class="muted small">{m.plan_list_week({ n: String(p.week_index) })}</span>
			{/if}
			<span class="muted small meta">
				{goalOrModeLabel(p.goal_id, p.goal_mode)} · {p.sessions}×
			</span>
			{#if p.logged_sessions}
				<span class="muted small">{m.plan_logged({ n: String(p.logged_sessions) })}</span>
			{/if}
			<ChevronRight aria-hidden="true" class="chev" />
		</a>
		<IconButton
			label={m.plan_delete_named({ date: dayMonth(p.week_start) })}
			onclick={() => askDelete(p)}
		>
			<Trash2 aria-hidden="true" />
		</IconButton>
	</li>
{/snippet}

<Toast bind:message={confirm} duration={CONFIRM_MS}>
	{#snippet action()}
		{#if confirmTarget?.kind === 'block'}
			<a class="toast-link" href={resolve('/blocks/[id]', { id: String(confirmTarget.id) })}>
				{m.common_open()}
			</a>
		{:else if confirmTarget}
			<a class="toast-link" href={resolve('/plan/[id]', { id: String(confirmTarget.id) })}>
				{m.common_open()}
			</a>
		{/if}
	{/snippet}
</Toast>

{#if !data.rules.ok}<ErrorBox error={data.rules.error} />{/if}
{#if !data.goals.ok}<ErrorBox error={data.goals.error} />{/if}
{#if rules && goals}
	<Sheet bind:open={sheetOpen} title={m.sheet_title()} plan>
		{#if sheetOpen}
			<PlanSheet
				{rules}
				{profile}
				{goals}
				weekStart={sheetWeek}
				days={sheetDays}
				lastSession={data.lastSession}
				setups={data.setups}
				from={sheetFrom}
				onstarted={started}
				oncancel={() => (sheetOpen = false)}
			/>
		{/if}
	</Sheet>
{/if}

<DeletePlanSheet bind:open={deleteOpen} plan={deleting} ondeleted={() => invalidate('app:plans')} />

<ReplacePlanSheet {activation} />

<style>
	.plans {
		margin-top: var(--space-6);
	}

	.this-week {
		border-color: var(--border-strong);
	}

	.eyebrow {
		font-size: 12px;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--text-2);
	}

	.week-columns {
		margin-bottom: var(--space-4);
	}

	.earlier {
		margin: var(--space-4) 0 var(--space-2);
		font-weight: 600;
	}

	.toast-link {
		font-weight: 600;
		color: inherit;
		text-decoration: underline;
		text-underline-offset: 3px;
	}

	.job-wrap {
		margin-bottom: var(--space-4);
	}

	.card {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		flex-wrap: wrap;
		padding: var(--space-3) var(--space-4);
		margin-bottom: var(--space-4);
		border-radius: var(--radius-card);
		border: 1px solid var(--border);
		background: var(--surface);
	}

	.card > div:first-of-type {
		flex: 1;
		min-width: 12rem;
	}

	.card p {
		margin: 2px 0 0;
	}

	.card > :global(svg) {
		width: 20px;
		height: 20px;
		color: var(--accent);
	}

	/* TASK-026: the block's weeks as steps: done, current, to come */
	.steps {
		flex: 1 1 14rem;
		max-width: 24rem;
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		gap: 6px;
		align-self: center;
	}

	.steps li {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	.steps .bar {
		height: 8px;
		border-radius: 4px;
		background: var(--surface-2);
	}

	.steps .done .bar {
		background: var(--accent);
		opacity: 0.45;
	}

	.steps .current .bar {
		background: var(--accent);
	}

	.deload {
		font-size: 11px;
		color: var(--muted);
	}

	.plans-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
	}

	.plan-row {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.plan-row a {
		flex: 1;
	}

	.suggest {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		flex-wrap: wrap;
		padding: var(--space-3) var(--space-4);
		margin-bottom: var(--space-4);
		border-radius: var(--radius-card);
		border: 1px solid var(--accent);
		background: var(--accent-soft);
	}

	.suggest div {
		flex: 1;
		min-width: 12rem;
	}

	.suggest p {
		margin: 2px 0 0;
		color: var(--text-2);
		font-size: 14px;
	}

	.suggest :global(svg) {
		width: 20px;
		height: 20px;
		color: var(--accent);
	}

	.plans ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.plans a {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		padding: var(--space-3) 14px;
		min-height: var(--touch);
		border-radius: 14px;
		background: var(--surface);
		border: 1px solid var(--border);
		color: var(--text);
		text-decoration: none;
		flex-wrap: wrap;
	}

	.block-row {
		flex: 1;
		min-width: 0;
		display: flex;
		align-items: center;
		gap: var(--space-3);
		padding: var(--space-3) 14px;
		min-height: var(--touch);
		border-radius: 14px;
		background: var(--surface);
		border: 1px solid var(--border);
		color: var(--text);
		font: inherit;
		text-align: left;
		cursor: pointer;
	}

	.block-row:hover {
		border-color: var(--border-strong);
	}

	.block-row :global(.chev) {
		flex: none;
		transition: transform var(--dur-fast) var(--ease);
	}

	.block-row :global(.chev.open) {
		transform: rotate(180deg);
	}

	.plans .block-weeks {
		margin: var(--space-2) 0 var(--space-2) var(--space-4);
	}

	.plans a:hover {
		border-color: var(--border-strong);
		color: var(--text);
	}

	.when {
		font-weight: 600;
	}

	.meta {
		margin-left: auto;
	}

	.plans :global(.chev) {
		width: 16px;
		height: 16px;
		color: var(--faint);
	}
</style>
