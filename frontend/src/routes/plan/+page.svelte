<script lang="ts">
	import { stateTone } from '#lib/plans/view.js';
	import { Activation } from '#lib/plans/activate.svelte.js';
	import ReplacePlanSheet from '#lib/components/plan/ReplacePlanSheet.svelte';
	import { errorMessage } from '#lib/api/errors.js';
	import { invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import {
		CalendarCheck,
		CalendarDays,
		ChevronRight,
		History,
		Layers,
		Mountain,
		Trash2
	} from '@lucide/svelte';
	import { api, ApiError } from '#lib/api/client.js';
	import type { JobRead, PlanListItem } from '#lib/api/types.js';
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
	import { localIsoDate, weekHasDaysLeft } from '#lib/today.js';
	import { CONFIRM_MS, jobOutcome, nextMonday, PAST_SHOWN, planPage } from '#lib/plans/planpage.js';
	import { dayMonth } from '#lib/plans/view.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const current = $derived(data.current.ok ? data.current.data : null);
	const rules = $derived(data.rules.ok ? data.rules.data : null);
	const goals = $derived(data.goals.ok ? data.goals.data : null);
	const profile = $derived(data.me.ok ? data.me.data.profile : null);
	// TASK-012: the admin-only test toggle ("plan as if trained recently")
	const admin = $derived(data.me.ok && data.me.data.is_superuser);
	const today = localIsoDate(new Date());

	// §7: never switched automatically, only suggested
	const suggestClimbing = $derived(
		suggestClimbingMode(profile?.goal_mode ?? null, data.activities, today)
	);

	// TASK-014: one "Plan" button (week or block); an active block plans its next week on its card
	let sheetOpen = $state(false);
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

	const block = $derived(data.activeBlock);
	// TASK-016: one order and one main action (This week → Current block → Your plans)
	const page = $derived(planPage(data.plans.ok ? data.plans.data : [], today, block));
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
						: null
				]
					.filter(Boolean)
					.join(' · ')
			: ''
	);
	let weekError = $state<string | null>(null);
	let weekBusy = $state(false);

	// TASK-021: "Add mobility to this week": rest-day sessions from today (strength untouched)
	let mobilityBusy = $state(false);
	let mobilityMsg = $state<string | null>(null);
	const canAddMobility = $derived(
		Boolean(
			current &&
			current.status === 'active' &&
			!current.sessions.some((s) => s.kind === 'mobility') &&
			weekHasDaysLeft(current, today)
		)
	);
	async function addMobility() {
		if (!current) return;
		mobilityBusy = true;
		mobilityMsg = null;
		try {
			const plan = await api.addMobilityToWeek(current.id);
			const n = plan.sessions.filter((s) => s.kind === 'mobility').length;
			mobilityMsg = n ? m.mobility_added({ n: String(n) }) : m.mobility_added_none();
			await invalidate('app:plans');
		} catch (err) {
			mobilityMsg = errorMessage(err);
		} finally {
			mobilityBusy = false;
		}
	}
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
	function openSheet(next = false) {
		sheetWeek = next ? nextMonday(today) : undefined;
		sheetOpen = true;
	}
	let showAllPast = $state(false);
	const pastShown = $derived(showAllPast ? page.past : page.past.slice(0, PAST_SHOWN));
	const blockName = (p: PlanListItem) =>
		block && p.block_id === block.id && p.week_index
			? m.plan_list_block({ n: String(p.week_index) })
			: null;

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
	<!-- 2. This week: one main action per state -->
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
			{#if mobilityMsg}<p class="muted small" role="status">{mobilityMsg}</p>{/if}
		</div>
		<div class="row">
			{#if canAddMobility && week.plan?.id === current?.id}
				<Button
					variant="ghost"
					onclick={addMobility}
					disabled={mobilityBusy}
					title={m.mobility_add_week_help()}
				>
					{m.mobility_add_week()}
				</Button>
			{/if}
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

	<!-- 3. the current block: "Plan week N" is the main action only when this week is done -->
	{#if block && page.block}
		<section class="card block-card" aria-label={m.block_card_title()}>
			<Layers aria-hidden="true" />
			<div>
				<strong>{m.block_card_title()} · {blockGoal}</strong>
				<p class="muted small">
					{m.block_card_progress({ n: String(block.plans.length), total: String(block.weeks) })}
				</p>
				{#if weekError}<p class="form-error" role="alert">{weekError}</p>{/if}
			</div>
			<div class="row">
				<Button href={resolve('/blocks/[id]', { id: String(block.id) })}>{m.block_open()}</Button>
				{#if page.block.planned}
					<Button
						variant="ghost"
						href={resolve('/plan/[id]', { id: String(page.block.planned.planId) })}
					>
						{m.block_week_planned({ n: String(page.block.planned.week) })} · {m.common_open()}
					</Button>
				{:else if page.block.next !== null}
					<Button
						variant={page.block.primary ? 'primary' : 'secondary'}
						onclick={planBlockWeek}
						disabled={weekBusy || jobActive(job)}
					>
						{m.block_plan_week({ n: String(page.block.next) })}
					</Button>
				{/if}
			</div>
		</section>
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
				{#each page.upcoming as p (p.id)}{@render planRow(p)}{/each}
			</ul>
		{/if}
		{#if page.past.length}
			<h3 class="muted small earlier">{m.plan_list_earlier()}</h3>
			<ul>
				{#each pastShown as p (p.id)}{@render planRow(p)}{/each}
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

{#snippet planRow(p: PlanListItem)}
	<li class="plan-row">
		<a href={resolve('/plan/[id]', { id: String(p.id) })}>
			<span class="when">{m.plan_week_of({ date: dayMonth(p.week_start) })}</span>
			<Badge tone={stateTone(p.state)}>{label('plan_state', p.state ?? p.status)}</Badge>
			{#if blockName(p)}<span class="muted small">{blockName(p)}</span>{/if}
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
	<Sheet bind:open={sheetOpen} title={m.sheet_title()} wide>
		{#if sheetOpen}
			<PlanSheet
				{rules}
				{profile}
				{goals}
				weekStart={sheetWeek}
				lastSession={data.lastSession}
				{admin}
				onstarted={started}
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
