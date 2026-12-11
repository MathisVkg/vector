<script lang="ts">
	// PlanWeek: one column per session (stacked on a phone). Rows link to the exercise; today's
	// session (if any) has the accent border and links to Today.
	import { resolve } from '$app/paths';
	import type { PlanRead } from '../../api/types.js';
	import { label } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import { dateParts, doseText } from '../../plans/view.js';
	import { orderedItems } from '../../today.js';

	let { plan, today = null }: { plan: PlanRead; today?: string | null } = $props();

	// TASK-021: rest-day mobility sessions between the training days (by date)
	const sessions = $derived(
		[...plan.sessions].sort((a, b) => a.date.localeCompare(b.date) || a.order - b.order)
	);

	function day(iso: string, weekday: string): string {
		return `${label('weekday', weekday)} ${dateParts(iso).day}`;
	}
</script>

<div class="cols">
	{#each sessions as s (s.id)}
		{@const mob = s.kind === 'mobility'}
		<section class="col" class:today={s.date === today} class:mob>
			<div class="col-head">
				<h3>
					{#if s.date === today}
						<a href={resolve('/')}>{day(s.date, s.weekday)}</a>
					{:else}
						{day(s.date, s.weekday)}
					{/if}
				</h3>
				<span class="muted small">
					{#if mob}
						{m.mobility_session({ min: String(s.length_min ?? Math.round(s.estimated_min)) })}
					{:else}
						{s.title ?? m.plan_session({ name: s.template })} · ≈ {m.plan_minutes({
							n: String(Math.round(s.estimated_min))
						})}
					{/if}
				</span>
			</div>
			<ul>
				{#each orderedItems(s) as it, i (it.id)}
					{@const dose = doseText(it)}
					{#if !mob && it.block === 'mobility' && orderedItems(s)[i - 1]?.block !== 'mobility'}
						<li class="part">{m.mobility_title()}</li>
					{/if}
					<li>
						<a href={resolve('/exercises/[id]', { id: it.exercise_id })}>{it.name}</a>
						<span class="dose">{dose.main.replaceAll(' × ', '×')}</span>
					</li>
				{/each}
			</ul>
		</section>
	{/each}
</div>

<style>
	.cols {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(min(100%, 18rem), 1fr));
		gap: var(--space-4);
	}

	.col {
		padding: 18px;
		border-radius: var(--radius-card);
		background: var(--surface);
		border: 1px solid var(--border);
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.col.today {
		border-color: var(--accent);
	}

	.col.mob {
		border-style: dashed;
	}

	.part {
		color: var(--muted);
		font-size: 12px;
		text-transform: uppercase;
		letter-spacing: 0.04em;
	}

	.col-head {
		display: flex;
		justify-content: space-between;
		align-items: baseline;
		gap: var(--space-2);
	}

	h3 {
		margin: 0;
		font-size: 22px;
	}

	h3 a {
		color: var(--text);
		text-decoration: none;
	}

	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	li {
		display: flex;
		justify-content: space-between;
		gap: 10px;
		padding: 10px 0;
		border-top: 1px solid var(--border-subtle);
		font-size: 14px;
	}

	li a {
		color: var(--text);
		text-decoration: none;
	}

	li a:hover {
		color: var(--accent);
	}

	.dose {
		color: var(--text-2);
		white-space: nowrap;
		font-weight: 600;
	}
</style>
