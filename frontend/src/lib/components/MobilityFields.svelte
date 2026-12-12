<script lang="ts">
	// TASK-021: the mobility settings (Profile → Mobility and the Plan sheet's Advanced section):
	// on / off, areas (hamstrings and lower back always), the part at the end of sessions,
	// rest-day sessions (days or automatic) and their length (10 / 15 min).
	import type { Snippet } from 'svelte';
	import type { MobilityArea, Weekday } from '../api/types.js';
	import { label } from '../i18n.js';
	import { m } from '../paraglide/messages.js';
	import { ALWAYS_AREAS, OPTIONAL_AREAS, withAlways } from '../plans/sheet.js';
	import { WEEKDAYS } from '../plans/view.js';
	import { sortDays } from '../plans/form.js';
	import Chip from './ui/Chip.svelte';

	let {
		on = $bindable(false),
		areas = $bindable<MobilityArea[]>([]),
		inSessions = $bindable(true),
		restDays = $bindable<Weekday[] | null>(null),
		restMin = $bindable<10 | 15>(15),
		trainingDays = [],
		only = false,
		onedit,
		chip
	}: {
		on?: boolean;
		areas?: MobilityArea[];
		inSessions?: boolean;
		restDays?: Weekday[] | null;
		restMin?: 10 | 15;
		/** training days can't hold a rest-day session */
		trainingDays?: Weekday[];
		/** TASK-022 "Mobility only": length and areas (the days are on the Week tab) */
		only?: boolean;
		onedit?: (field: 'mobilityOn' | 'mobilityAreas' | 'other') => void;
		/** the Plan sheet's "suggested" chip */
		chip?: Snippet<['mobilityOn' | 'mobilityAreas']>;
	} = $props();

	function toggleArea(a: MobilityArea) {
		areas = withAlways(areas.includes(a) ? areas.filter((x) => x !== a) : [...areas, a]);
		onedit?.('mobilityAreas');
	}

	function toggleDay(d: Weekday) {
		const now = restDays ?? [];
		const next = now.includes(d) ? now.filter((x) => x !== d) : [...now, d];
		restDays = sortDays(next);
		onedit?.('other');
	}
</script>

<fieldset class="mobility">
	<!-- TASK-022: the card or tab around it already says "Mobility" -->
	<legend class="visually-hidden">{m.mobility_settings()}</legend>
	{#if !only}
		<label class="check">
			<input type="checkbox" bind:checked={on} onchange={() => onedit?.('mobilityOn')} />
			{m.mobility_on()}
			{@render chip?.('mobilityOn')}
		</label>
		<small class="muted">{m.mobility_settings_help()}</small>
	{/if}
	{#if on || only}
		<div class="group" role="group" aria-label={m.mobility_areas()}>
			<span class="small">{m.mobility_areas()} {@render chip?.('mobilityAreas')}</span>
			<div class="chips">
				{#each ALWAYS_AREAS as a (a)}
					<Chip selected label={label('mobility_area', a)}>
						{label('mobility_area', a)}
					</Chip>
				{/each}
				{#each OPTIONAL_AREAS as a (a)}
					<Chip
						selected={areas.includes(a)}
						onclick={() => toggleArea(a)}
						label={label('mobility_area', a)}
					>
						{label('mobility_area', a)}
					</Chip>
				{/each}
			</div>
			<small class="muted">{m.mobility_areas_always()}</small>
		</div>
		{#if !only}
			<label class="check">
				<input type="checkbox" bind:checked={inSessions} onchange={() => onedit?.('other')} />
				{m.mobility_in_sessions()}
			</label>
			<div class="group" role="group" aria-label={m.mobility_rest_days()}>
				<span class="small">{m.mobility_rest_days()}</span>
				<label class="check">
					<input
						type="checkbox"
						checked={restDays === null}
						onchange={(e) => {
							restDays = e.currentTarget.checked ? null : [];
							onedit?.('other');
						}}
					/>
					{m.mobility_rest_days_auto()}
				</label>
				{#if restDays !== null}
					<div class="chips">
						{#each WEEKDAYS as d (d)}
							<Chip
								selected={restDays.includes(d)}
								outline={trainingDays.includes(d)}
								onclick={trainingDays.includes(d) ? undefined : () => toggleDay(d)}
								label={label('weekday', d)}
							>
								{label('weekday', d)}
							</Chip>
						{/each}
					</div>
				{/if}
				<small class="muted">{m.mobility_rest_days_help()}</small>
			</div>
		{/if}
		<div class="group" role="radiogroup" aria-label={m.mobility_length()}>
			<span class="small">{m.mobility_length()}</span>
			<div class="chips">
				{#each [10, 15] as const as n (n)}
					<Chip
						selected={restMin === n}
						onclick={() => {
							restMin = n;
							onedit?.('other');
						}}
						label={m.mobility_length_min({ min: String(n) })}
					>
						{m.mobility_length_min({ min: String(n) })}
					</Chip>
				{/each}
			</div>
		</div>
		<p class="muted small safety">{m.mobility_safety()}</p>
	{/if}
</fieldset>

<style>
	.mobility {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		border: 0;
		padding: 0;
		margin: 0;
	}

	.group {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}

	.check {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.safety {
		margin: 0;
	}
</style>
