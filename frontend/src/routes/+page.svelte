<script lang="ts">
	import { resolve } from '$app/paths';
	import { CalendarDays, Moon } from '@lucide/svelte';
	import { MediaQuery } from 'svelte/reactivity';
	import type { PlanRead } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import ExerciseCard from '#lib/components/ExerciseCard.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import EmptyState from '#lib/components/ui/EmptyState.svelte';
	import { label } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { localIsoDate, orderedItems, sessionSummary, todayState, weekStrip } from '#lib/today.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const wide = new MediaQuery('min-width: 800px');
	const today = localIsoDate(new Date());

	let swapped = $state<PlanRead | null>(null);
	function onSwapped(p: PlanRead) {
		swapped = p;
	}
	const plan = $derived(swapped ?? (data.current.ok ? data.current.data : null));
	const view = $derived(todayState(plan, today));
	const strip = $derived(plan ? weekStrip(plan, today) : []);

	function longDate(iso: string): string {
		const [y, mo, d] = iso.split('-').map(Number);
		return new Date(y, mo - 1, d).toLocaleDateString('en-GB', {
			weekday: 'long',
			day: 'numeric',
			month: 'long'
		});
	}

	function fixedMinutes(name: 'warmup' | 'cooldown'): number {
		if (view.kind !== 'training') return 0;
		const b = view.session.fixed_blocks.find((f) => f.name === name);
		return b ? Math.round(b.duration_sec / 60) : 0;
	}
</script>

{#if !data.current.ok && data.current.error.status !== 404}
	<ErrorBox error={data.current.error} />
{:else if view.kind === 'no_plan'}
	<p class="overline">{longDate(today)}</p>
	<EmptyState title={m.today_no_plan()} text={m.today_no_plan_text()}>
		{#snippet icon()}<CalendarDays />{/snippet}
		{#snippet action()}<Button variant="primary" href={resolve('/plan')}>
				{m.today_go_plan()}
			</Button>{/snippet}
	</EmptyState>
{:else if plan}
	{#if view.kind === 'training'}
		{@const s = view.session}
		{@const sum = sessionSummary(s)}
		<section class="hero">
			<div class="hero-text">
				<p class="overline">{longDate(today)}</p>
				<h1>{m.plan_session({ name: s.template })}</h1>
				<div class="numbers">
					<span><b>{sum.minutes}</b> {m.today_min()}</span>
					<span><b>{sum.exercises}</b> {m.today_exercises()}</span>
					<span><b>{sum.sets}</b> {m.today_sets()}</span>
				</div>
			</div>
			<div class="hero-actions">
				<Button href={resolve('/plan/[id]', { id: String(plan.id) })}>{m.today_week_view()}</Button>
				<Button variant="primary" disabled aria-describedby="start-soon">{m.today_start()}</Button>
				<p id="start-soon" class="soon">{m.card_log_soon()}</p>
			</div>
		</section>
	{:else}
		<section class="hero">
			<div class="hero-text">
				<p class="overline">{longDate(today)}</p>
				<h1>{m.today_rest()}</h1>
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
			</div>
		</section>
	{/if}

	<ol class="strip" aria-label={m.today_week()}>
		{#each strip as d (d.date)}
			<li class={d.kind} aria-current={d.isToday ? 'date' : undefined}>
				<span class="dow">{label('weekday', d.weekday)}</span>
				<span class="tpl">{d.template ?? '–'}</span>
				<span class="visually-hidden">
					{d.template ? m.plan_session({ name: d.template }) : m.today_rest()}
				</span>
			</li>
		{/each}
	</ol>

	{#if view.kind === 'training'}
		{@const items = orderedItems(view.session)}
		<section class="work">
			<div class="work-head">
				<h2>{m.today_work()}</h2>
				{#if wide.current}
					<span class="muted small">
						{m.today_warmup_cooldown({
							warmup: String(fixedMinutes('warmup')),
							cooldown: String(fixedMinutes('cooldown'))
						})}
					</span>
				{/if}
			</div>
			{#if wide.current}
				<ol class="rail" aria-label={m.today_work()}>
					{#each items as item, i (item.id)}
						<li>
							<ExerciseCard {item} index={i} planId={plan.id} onswapped={onSwapped} />
						</li>
					{/each}
				</ol>
			{:else}
				<div class="slim">{m.plan_block_warmup()} · {fixedMinutes('warmup')} min</div>
				<ol class="stack-list">
					{#each items as item, i (item.id)}
						<li>
							<ExerciseCard {item} index={i} planId={plan.id} compact onswapped={onSwapped} />
						</li>
					{/each}
				</ol>
				<div class="slim">{m.plan_block_cooldown()} · {fixedMinutes('cooldown')} min</div>
			{/if}
		</section>
	{/if}
{/if}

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

	.strip li {
		padding: 10px 12px;
		border-radius: var(--radius-control);
		display: flex;
		flex-direction: column;
		gap: 2px;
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
		color: var(--on-accent);
	}

	.strip .train {
		background: var(--surface);
		border: 1px solid var(--border-strong);
		color: var(--text);
	}

	.strip .rest {
		background: var(--surface-nav);
		color: var(--muted);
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

		.strip li {
			padding: 6px 0;
			border-radius: 10px;
			text-align: center;
			align-items: center;
		}

		.dow {
			font-size: 10px;
		}

		.tpl {
			font-size: 15px;
		}
	}
</style>
