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
	import {
		localIsoDate,
		orderedItems,
		selection,
		sessionSummary,
		todayState,
		weekStrip
	} from '#lib/today.js';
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

	// Day tapped in the week strip (null = default: today, or the next session on a rest day).
	let picked = $state<string | null>(null);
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
					<span class="tpl" aria-hidden="true">{d.template ?? '–'}</span>
					<span class="visually-hidden">
						{shortDay(d.date, d.weekday)} ·
						{d.template ? m.plan_session({ name: d.template }) : m.today_rest()}
					</span>
				</button>
			</li>
		{/each}
	</ol>

	{#if shown}
		{@const items = orderedItems(shown)}
		<section class="work" aria-labelledby="work-title">
			<div class="work-head">
				<h2 id="work-title" aria-live="polite">{workTitle}</h2>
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
				<ol class="rail" aria-label={workTitle}>
					{#each items as item, i (item.id)}
						<li>
							<ExerciseCard {item} index={i} planId={plan.id} onswapped={onSwapped} />
						</li>
					{/each}
				</ol>
			{:else}
				<div class="slim">{m.plan_block_warmup()} · {fixedMinutes('warmup')} min</div>
				<ol class="stack-list" aria-label={workTitle}>
					{#each items as item, i (item.id)}
						<li>
							<ExerciseCard {item} index={i} planId={plan.id} compact onswapped={onSwapped} />
						</li>
					{/each}
				</ol>
				<div class="slim">{m.plan_block_cooldown()} · {fixedMinutes('cooldown')} min</div>
			{/if}
		</section>
	{:else}
		<section class="done">
			<h2>{m.today_no_more()}</h2>
			<Button variant="primary" href={resolve('/plan')}>{m.plan_next_week()}</Button>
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
