<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import type { ExerciseSummary, Load, Status } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import {
		DIFFICULTY_MAX,
		DIFFICULTY_MIN,
		SUPPORT_EQUIPMENT,
		SUPPORT_LEVELS,
		PRESET_IDS,
		activePreset,
		applyPreset,
		filterExercises,
		groupByPattern,
		isDefault,
		parseFilters,
		serializeFilters,
		type Filters,
		type PresetId,
		type SupportLevel
	} from '#lib/exercises/filters.js';
	import {
		equipmentLabel,
		loadLabel,
		patternLabel,
		stabilityLabel,
		statusLabel
	} from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const LOAD_ORDER: Load[] = [
		'bodyweight',
		'dumbbell_pair',
		'dumbbell_single',
		'kettlebell',
		'barbell',
		'machine',
		'none'
	];
	const DIFFICULTIES = Array.from(
		{ length: DIFFICULTY_MAX - DIFFICULTY_MIN + 1 },
		(_, i) => DIFFICULTY_MIN + i
	);
	const PRESET_LABELS: Record<PresetId, () => string> = {
		mine: m.preset_mine,
		bodyweight: m.preset_bodyweight,
		all: m.preset_all
	};

	const all: ExerciseSummary[] = $derived(data.exercises.ok ? data.exercises.data : []);
	// Pattern order of the rules (coverage), then any pattern only found in the list.
	const patterns = $derived([
		...new Set([
			...(data.catalogue.ok ? Object.keys(data.catalogue.data.coverage.patterns) : []),
			...all.map((e) => e.pattern)
		])
	]);
	const loads = $derived(LOAD_ORDER.filter((l) => all.some((e) => e.load === l)));
	const equipmentIds = $derived(
		[...new Set(all.flatMap((e) => e.equipment.flat()))].filter((e) => e !== SUPPORT_EQUIPMENT)
	);

	const filters: Filters = $derived(parseFilters(page.url.searchParams));
	const shown = $derived(filterExercises(all, filters));
	const preset = $derived(activePreset(filters, data.caps));

	let grouped = $state(true);
	let filtersOpen = $state(false);

	function update(next: Filters) {
		const query = serializeFilters(next).toString();
		void goto(resolve(query ? `/exercises?${query}` : '/exercises'), {
			replace: true,
			reset: false
		});
	}

	function toggle<T>(items: readonly T[], item: T): T[] {
		return items.includes(item) ? items.filter((i) => i !== item) : [...items, item];
	}

	function setDifficulty(index: 0 | 1, value: number) {
		const d: [number, number] = [...filters.difficulty];
		d[index] = value;
		if (d[0] > d[1]) d[index === 0 ? 1 : 0] = value;
		update({ ...filters, difficulty: d });
	}
</script>

<h1>{m.ex_title()}</h1>

{#if !data.exercises.ok}
	<ErrorBox error={data.exercises.error} />
{:else}
	<div class="layout">
		<aside class="filters card" class:open={filtersOpen}>
			<button
				type="button"
				class="toggle-filters"
				aria-expanded={filtersOpen}
				onclick={() => (filtersOpen = !filtersOpen)}
			>
				{filtersOpen ? m.ex_hide_filters() : m.ex_show_filters()}
			</button>

			<div class="filter-body">
				<label class="field">
					<span>{m.ex_search()}</span>
					<input
						type="search"
						placeholder={m.ex_search_placeholder()}
						value={filters.q}
						oninput={(e) => update({ ...filters, q: e.currentTarget.value })}
					/>
				</label>

				<fieldset>
					<legend>{m.ex_presets()}</legend>
					<div class="chips">
						{#each PRESET_IDS as id (id)}
							<button
								type="button"
								class:active={preset === id}
								aria-pressed={preset === id}
								disabled={id === 'mine' && !data.caps}
								title={id === 'mine' && data.caps ? data.caps.name : undefined}
								onclick={() => update(applyPreset(filters, id, data.caps))}
							>
								{PRESET_LABELS[id]()}
							</button>
						{/each}
					</div>
					{#if !data.caps}
						<p class="muted small">
							{m.preset_mine_none()} <a href={resolve('/setups')}>{m.nav_setups()}</a>
						</p>
					{/if}
				</fieldset>

				<fieldset>
					<legend>{m.ex_patterns()}</legend>
					<div class="checks">
						{#each patterns as p (p)}
							<label>
								<input
									type="checkbox"
									checked={filters.patterns.includes(p)}
									onchange={() => update({ ...filters, patterns: toggle(filters.patterns, p) })}
								/>
								{patternLabel(p)}
							</label>
						{/each}
					</div>
				</fieldset>

				<fieldset>
					<legend>{m.ex_status()}</legend>
					<div class="chips">
						{#each [null, 'draft', 'curated'] as (Status | null)[] as s (s ?? 'any')}
							<button
								type="button"
								class:active={filters.status === s}
								aria-pressed={filters.status === s}
								onclick={() => update({ ...filters, status: s })}
							>
								{s ? statusLabel(s) : m.ex_status_any()}
							</button>
						{/each}
					</div>
				</fieldset>

				<fieldset>
					<legend>{m.ex_difficulty()}</legend>
					<div class="range">
						<select
							aria-label={m.ex_difficulty_min()}
							value={filters.difficulty[0]}
							onchange={(e) => setDifficulty(0, Number(e.currentTarget.value))}
						>
							{#each DIFFICULTIES as d (d)}<option value={d}>{d}</option>{/each}
						</select>
						<span>–</span>
						<select
							aria-label={m.ex_difficulty_max()}
							value={filters.difficulty[1]}
							onchange={(e) => setDifficulty(1, Number(e.currentTarget.value))}
						>
							{#each DIFFICULTIES as d (d)}<option value={d}>{d}</option>{/each}
						</select>
					</div>
				</fieldset>

				<fieldset>
					<legend>{m.ex_load()}</legend>
					<div class="checks">
						{#each loads as l (l)}
							<label>
								<input
									type="checkbox"
									checked={filters.loads.includes(l)}
									onchange={() => update({ ...filters, loads: toggle(filters.loads, l) })}
								/>
								{loadLabel(l)}
							</label>
						{/each}
					</div>
				</fieldset>

				<fieldset>
					<legend>{m.ex_equipment()}</legend>
					<label class="switch">
						<input
							type="checkbox"
							checked={filters.equipment !== null}
							onchange={(e) =>
								update({
									...filters,
									equipment: e.currentTarget.checked ? [] : null,
									support: 'none'
								})}
						/>
						{m.ex_equipment_have()}
					</label>
					<div class="checks" class:disabled={filters.equipment === null}>
						{#each equipmentIds as id (id)}
							<label>
								<input
									type="checkbox"
									disabled={filters.equipment === null}
									checked={filters.equipment?.includes(id) ?? false}
									onchange={() =>
										update({ ...filters, equipment: toggle(filters.equipment ?? [], id) })}
								/>
								{equipmentLabel(id)}
							</label>
						{/each}
					</div>
					<label class="field">
						<span>{m.ex_support()}</span>
						<select
							disabled={filters.equipment === null}
							value={filters.support}
							onchange={(e) =>
								update({ ...filters, support: e.currentTarget.value as SupportLevel })}
						>
							{#each SUPPORT_LEVELS as s (s)}
								<option value={s}>{stabilityLabel(s)}</option>
							{/each}
						</select>
					</label>
					<p class="muted small">{m.ex_support_help()}</p>
				</fieldset>

				{#if !isDefault(filters)}
					<button type="button" onclick={() => update(parseFilters(new URLSearchParams()))}>
						{m.ex_reset()}
					</button>
				{/if}
			</div>
		</aside>

		<section class="results">
			<div class="results-head">
				<p class="count" aria-live="polite">
					{m.ex_count({ shown: String(shown.length), total: String(all.length) })}
				</p>
				<label class="switch">
					<input type="checkbox" bind:checked={grouped} />
					{m.ex_group_by_pattern()}
				</label>
			</div>

			{#if shown.length === 0}
				<p class="card muted">{m.ex_none_match()}</p>
			{:else if grouped}
				{#each groupByPattern(shown, patterns) as [p, items] (p)}
					<h2 class="group">{patternLabel(p)} <span class="muted small">{items.length}</span></h2>
					{@render list(items, false)}
				{/each}
			{:else}
				{@render list(shown, true)}
			{/if}
		</section>
	</div>
{/if}

{#snippet list(items: ExerciseSummary[], showPattern: boolean)}
	<ul class="list">
		{#each items as e (e.id)}
			<li>
				<a class="name" href={resolve('/exercises/[id]', { id: e.id })}>{e.name}</a>
				{#if e.has_review_check}
					<span class="flag" title={m.ex_review_flag()} aria-label={m.ex_review_flag()}>⚠</span>
				{/if}
				<span class="meta">
					{#if showPattern}<span class="badge">{patternLabel(e.pattern)}</span>{/if}
					<span class="diff" title={m.ex_col_difficulty()}>
						<span class="visually-hidden">{m.ex_col_difficulty()}</span>
						{'●'.repeat(e.difficulty)}<span class="off">{'●'.repeat(5 - e.difficulty)}</span>
					</span>
					<span class="muted small">{loadLabel(e.load)}</span>
					<span class="badge {e.status === 'curated' ? 'ok' : 'warn'}">
						{statusLabel(e.status)}
					</span>
				</span>
			</li>
		{/each}
	</ul>
{/snippet}

<style>
	.layout {
		display: grid;
		gap: var(--gap);
		grid-template-columns: 1fr;
	}

	@media (min-width: 52rem) {
		.layout {
			grid-template-columns: 17rem 1fr;
			align-items: start;
		}

		.filters {
			position: sticky;
			top: 4.25rem;
			max-height: calc(100vh - 5rem);
			overflow-y: auto;
		}

		.toggle-filters {
			display: none;
		}

		.filter-body {
			display: block !important;
		}
	}

	.filters {
		margin: 0;
	}

	.toggle-filters {
		width: 100%;
	}

	.filter-body {
		display: none;
	}

	.filters.open .filter-body {
		display: block;
		margin-top: var(--gap);
	}

	fieldset {
		border: none;
		padding: 0;
		margin: 0 0 1rem;
	}

	legend,
	.field > span {
		font-weight: 600;
		font-size: 0.9rem;
		margin-bottom: 0.3rem;
		display: block;
	}

	.field {
		display: block;
		margin-bottom: 1rem;
	}

	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 0.35rem;
	}

	.checks {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(9rem, 1fr));
		gap: 0.15rem 0.5rem;
		margin-bottom: 0.5rem;
	}

	.checks label,
	.switch {
		display: flex;
		align-items: center;
		gap: 0.4rem;
		min-height: 2rem;
		font-size: 0.925rem;
	}

	.checks.disabled {
		opacity: 0.5;
	}

	.range {
		display: flex;
		align-items: center;
		gap: 0.5rem;
	}

	.range select {
		width: auto;
		flex: 1;
	}

	.results-head {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		align-items: center;
		gap: 0.5rem;
	}

	.count {
		margin: 0;
		font-weight: 600;
	}

	h2.group {
		margin: 1.25rem 0 0.5rem;
	}

	.list {
		list-style: none;
		margin: 0;
		padding: 0;
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: var(--radius);
	}

	.list li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.25rem 0.6rem;
		padding: 0.55rem 0.8rem;
		border-bottom: 1px solid var(--border);
	}

	.list li:last-child {
		border-bottom: none;
	}

	.name {
		font-weight: 600;
		text-decoration: none;
	}

	.name:hover {
		text-decoration: underline;
	}

	.flag {
		color: var(--warn);
	}

	.meta {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.5rem;
		margin-left: auto;
	}

	.diff {
		color: var(--accent);
		letter-spacing: 1px;
		font-size: 0.75rem;
	}

	.diff .off {
		color: var(--border);
	}
</style>
