<script lang="ts">
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { ChevronRight, CircleAlert, Search, SlidersHorizontal } from '@lucide/svelte';
	import type { ExerciseSummary, Load, Status } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import Chip from '#lib/components/ui/Chip.svelte';
	import SegmentedControl from '#lib/components/ui/SegmentedControl.svelte';
	import Sheet from '#lib/components/ui/Sheet.svelte';
	import {
		DIFFICULTY_MAX,
		DIFFICULTY_MIN,
		SUPPORT_EQUIPMENT,
		SUPPORT_LEVELS,
		activePreset,
		applyPreset,
		filterExercises,
		groupByPattern,
		isDefault,
		parseFilters,
		serializeFilters,
		type Filters,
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
	const LOAD_EQUIPMENT = new Set(['dumbbell', 'kettlebell', 'barbell', 'machine']);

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
	const mineCount = $derived(
		data.caps ? filterExercises(all, applyPreset(filters, 'mine', data.caps)).length : 0
	);
	const advancedActive = $derived(
		filters.patterns.length > 0 ||
			filters.status !== null ||
			filters.loads.length > 0 ||
			filters.difficulty[0] !== DIFFICULTY_MIN ||
			filters.difficulty[1] !== DIFFICULTY_MAX ||
			(filters.equipment !== null && preset === null)
	);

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

	/** "Two dumbbells · Pull-up bar / Support": load type, then non-load equipment groups. */
	function subLine(e: ExerciseSummary): string {
		const extra = e.equipment
			.filter((g) => !g.some((item) => LOAD_EQUIPMENT.has(item)))
			.map((g) => g.map(equipmentLabel).join(' / '));
		return [loadLabel(e.load), ...extra].join(' · ');
	}

	const STATUS_OPTIONS = [
		{ value: 'any', label: m.ex_status_any() },
		{ value: 'draft', label: statusLabel('draft') },
		{ value: 'curated', label: statusLabel('curated') }
	];
	const SUPPORT_OPTIONS = SUPPORT_LEVELS.map((s) => ({ value: s, label: stabilityLabel(s) }));
</script>

<div class="page-head">
	<h1>{m.ex_title()}</h1>
</div>

{#if !data.exercises.ok}
	<ErrorBox error={data.exercises.error} />
{:else}
	<div class="tools">
		<label class="search">
			<Search aria-hidden="true" />
			<span class="visually-hidden">{m.ex_search()}</span>
			<input
				type="search"
				placeholder={m.ex_search_placeholder()}
				value={filters.q}
				oninput={(e) => update({ ...filters, q: e.currentTarget.value })}
			/>
		</label>
		<div class="quick" role="group" aria-label={m.ex_presets()}>
			{#if data.caps}
				<Chip
					shape="pill"
					selected={preset === 'mine'}
					onclick={() => update(applyPreset(filters, 'mine', data.caps))}
				>
					{m.ex_my_setup({ n: String(mineCount) })}
				</Chip>
			{/if}
			<Chip
				shape="pill"
				selected={preset === 'bodyweight'}
				onclick={() => update(applyPreset(filters, 'bodyweight'))}
			>
				{m.preset_bodyweight()}
			</Chip>
			<Chip
				shape="pill"
				selected={preset === 'all'}
				onclick={() => update(applyPreset(filters, 'all'))}
			>
				{m.preset_all()}
			</Chip>
			<Chip shape="pill" selected={advancedActive} onclick={() => (filtersOpen = true)}>
				<SlidersHorizontal aria-hidden="true" />{m.ex_filters()}
			</Chip>
		</div>
		{#if !data.caps}
			<p class="muted small">
				{m.preset_mine_none()} <a href={resolve('/profile?section=setups')}>{m.nav_setups()}</a>
			</p>
		{/if}
		<p class="count" aria-live="polite">
			{m.ex_count({ shown: String(shown.length), total: String(all.length) })}
			{#if !isDefault(filters)}
				· <button
					type="button"
					class="link"
					onclick={() => update(parseFilters(new URLSearchParams()))}
				>
					{m.ex_reset()}
				</button>
			{/if}
		</p>
	</div>

	{#if shown.length === 0}
		<p class="muted">{m.ex_none_match()}</p>
	{:else}
		{#each groupByPattern(shown, patterns) as [p, items] (p)}
			<section class="group">
				<div class="group-head">
					<h2>{patternLabel(p)}</h2>
					<span class="muted small">{items.length}</span>
				</div>
				<ul>
					{#each items as e (e.id)}
						<li>
							<a href={resolve('/exercises/[id]', { id: e.id })}>
								<span class="text">
									<span class="name">
										{e.name}
										{#if e.has_review_check}
											<CircleAlert aria-label={m.ex_review_flag()} class="flag" />
										{/if}
										{#if e.status === 'draft'}<span class="badge warn">
												{statusLabel('draft')}
											</span>{/if}
									</span>
									<span class="sub">{subLine(e)}</span>
								</span>
								<span
									class="dots"
									role="img"
									aria-label={m.ex_difficulty_of({ d: String(e.difficulty) })}
								>
									{#each DIFFICULTIES as d (d)}<span class:on={d <= e.difficulty}></span>{/each}
								</span>
								<ChevronRight aria-hidden="true" class="chev" />
							</a>
						</li>
					{/each}
				</ul>
			</section>
		{/each}
	{/if}

	<Sheet bind:open={filtersOpen} title={m.ex_filters()}>
		<div class="filters">
			<fieldset>
				<legend>{m.ex_patterns()}</legend>
				<div class="chips">
					{#each patterns as p (p)}
						<Chip
							shape="pill"
							selected={filters.patterns.includes(p)}
							onclick={() => update({ ...filters, patterns: toggle(filters.patterns, p) })}
						>
							{patternLabel(p)}
						</Chip>
					{/each}
				</div>
			</fieldset>

			<fieldset>
				<legend>{m.ex_status()}</legend>
				<SegmentedControl
					label={m.ex_status()}
					options={STATUS_OPTIONS}
					value={filters.status ?? 'any'}
					onchange={(v) => update({ ...filters, status: v === 'any' ? null : (v as Status) })}
				/>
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
				<div class="chips">
					{#each loads as l (l)}
						<Chip
							shape="pill"
							selected={filters.loads.includes(l)}
							onclick={() => update({ ...filters, loads: toggle(filters.loads, l) })}
						>
							{loadLabel(l)}
						</Chip>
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
				{#if filters.equipment !== null}
					<div class="chips">
						{#each equipmentIds as id (id)}
							<Chip
								shape="pill"
								selected={filters.equipment.includes(id)}
								onclick={() =>
									update({ ...filters, equipment: toggle(filters.equipment ?? [], id) })}
							>
								{equipmentLabel(id)}
							</Chip>
						{/each}
					</div>
					<span class="sub-legend">{m.ex_support()}</span>
					<SegmentedControl
						label={m.ex_support()}
						options={SUPPORT_OPTIONS}
						value={filters.support}
						onchange={(v) => update({ ...filters, support: v as SupportLevel })}
					/>
					<p class="muted small">{m.ex_support_help()}</p>
				{/if}
			</fieldset>
		</div>
		{#snippet footer()}
			<Button onclick={() => update(parseFilters(new URLSearchParams()))}>{m.ex_reset()}</Button>
			<Button variant="primary" onclick={() => (filtersOpen = false)}>
				{m.ex_show_n({ n: String(shown.length) })}
			</Button>
		{/snippet}
	</Sheet>
{/if}

<style>
	.tools {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin-bottom: var(--space-4);
	}

	.search {
		display: flex;
		align-items: center;
		gap: 10px;
		height: 46px;
		padding: 0 14px;
		border-radius: var(--radius-control);
		background: var(--surface);
		border: 1px solid var(--border);
		color: var(--muted);
		max-width: 36rem;
	}

	.search:focus-within {
		border-color: var(--accent);
	}

	.search :global(svg) {
		width: 18px;
		height: 18px;
		flex: none;
	}

	.search input {
		flex: 1;
		border: none;
		background: transparent;
		min-height: 0;
		padding: 0;
		outline: none;
	}

	.quick {
		display: flex;
		gap: var(--space-2);
		overflow-x: auto;
		padding: 8px 0;
	}

	.count {
		margin: 0;
		font-size: 13px;
		color: var(--muted);
	}

	.link {
		border: none;
		background: none;
		min-height: 0;
		padding: 0;
		color: var(--accent);
		text-decoration: underline;
		font-size: inherit;
	}

	.group {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-bottom: 18px;
	}

	.group-head {
		display: flex;
		justify-content: space-between;
		align-items: baseline;
	}

	.group-head h2 {
		margin: 0;
		font-size: 18px;
	}

	.group ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: var(--space-2);
		grid-template-columns: repeat(auto-fill, minmax(min(100%, 22rem), 1fr));
	}

	.group a {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		padding: var(--space-3) 14px;
		border-radius: 14px;
		background: var(--surface);
		border: 1px solid var(--border);
		color: var(--text);
		text-decoration: none;
		min-height: var(--touch);
	}

	.group a:hover {
		border-color: var(--border-strong);
		color: var(--text);
	}

	.text {
		flex: 1;
		display: flex;
		flex-direction: column;
		gap: 3px;
		min-width: 0;
	}

	.name {
		font-size: 16px;
		font-weight: 600;
		display: flex;
		align-items: center;
		gap: 6px;
		flex-wrap: wrap;
	}

	.name :global(.flag) {
		width: 15px;
		height: 15px;
		color: var(--warn);
	}

	.sub {
		font-size: 12px;
		color: var(--muted);
	}

	.dots {
		display: flex;
		gap: 3px;
	}

	.dots span {
		width: 6px;
		height: 6px;
		border-radius: 50%;
		background: var(--border-strong);
	}

	.dots span.on {
		background: var(--accent);
	}

	.group :global(.chev) {
		width: 16px;
		height: 16px;
		color: var(--faint);
		flex: none;
	}

	/* filters sheet */
	.filters {
		display: flex;
		flex-direction: column;
		gap: 18px;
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
	.sub-legend {
		font-weight: 600;
		font-size: 0.85rem;
		color: var(--text-2);
		margin-bottom: var(--space-2);
	}

	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.range {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.switch {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-height: var(--touch);
	}
</style>
