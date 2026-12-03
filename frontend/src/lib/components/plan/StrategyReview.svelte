<script lang="ts">
	// Strategy review card (TASK-012 / 013): what the planner will use. Notes come first. Each
	// field says where its value comes from: "from your text" (with the quote), "matches your
	// options", "adjusted" ("4 → 3 (the rules allow 2–3)") or "you changed this". A conflict
	// between the text and the form shows both values and a switch. "Edit" opens editors for
	// every field; each edit marks the field "edited" and calls `onedit` (the pending review
	// keeps it). "Confirm and plan" hands the strategy back.
	import { onMount } from 'svelte';
	import { CircleAlert } from '@lucide/svelte';
	import { api } from '../../api/client.js';
	import type {
		ExerciseSummary,
		PlanStrategy,
		Range,
		StrategyAdjustment,
		StrategySource
	} from '../../api/types.js';
	import { label, labelWith, modeLabel, patternLabel } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import {
		addTo,
		adjustmentKey,
		idText,
		MAX_LIST,
		MAX_PRESETS,
		PRESETS,
		removeFrom,
		reviewRows,
		setActivity,
		setFinisher,
		setMinutes,
		setSessions,
		switchConflict,
		toggleActivityDay,
		toggleDay,
		togglePreset,
		type ListField,
		type ReviewField
	} from '../../plans/strategy.js';
	import { WEEKDAYS } from '../../plans/view.js';
	import Badge from '../ui/Badge.svelte';
	import Button from '../ui/Button.svelte';
	import Chip from '../ui/Chip.svelte';
	import SegmentedControl from '../ui/SegmentedControl.svelte';

	let {
		strategy = $bindable(),
		busy = false,
		confirmLabel,
		sessionsRange = { min: 2, max: 5 },
		minutesRange = { min: 30, max: 90 },
		onconfirm,
		oncancel,
		ondiscard,
		onedit
	}: {
		strategy: PlanStrategy;
		busy?: boolean;
		confirmLabel?: string;
		sessionsRange?: Range;
		minutesRange?: Range;
		onconfirm: (strategy: PlanStrategy) => void;
		oncancel?: () => void;
		ondiscard?: () => void;
		onedit?: (strategy: PlanStrategy) => void;
	} = $props();

	const SPORTS = ['none', 'climbing', 'running', 'cycling', 'team_sport', 'other'];

	let editing = $state(false);
	let exercises = $state<ExerciseSummary[]>([]);
	const rows = $derived(reviewRows(strategy));
	const patterns = $derived([...new Set(exercises.map((e) => e.pattern))].sort());

	onMount(async () => {
		try {
			exercises = await api.exercises();
		} catch {
			// the add pickers stay empty; removing still works
		}
	});

	/** Every edit goes through here: the card updates and the pending review keeps it. */
	function change(next: PlanStrategy) {
		if (next === strategy) return;
		strategy = next;
		onedit?.($state.snapshot(strategy));
	}

	function fieldLabel(field: ReviewField): string {
		return label('strategy_field', field);
	}

	function sourceLabel(source: StrategySource): string {
		switch (source) {
			case 'text':
				return m.strategy_from_text();
			case 'options':
				return m.strategy_from_options();
			case 'adjusted':
				return m.strategy_from_adjusted();
			case 'edited':
				return m.strategy_from_edited();
			default:
				return m.strategy_from_default();
		}
	}

	const TONE: Record<string, 'accent' | 'warn' | 'neutral'> = {
		text: 'accent',
		adjusted: 'warn',
		edited: 'accent'
	};

	function adjustmentText(field: ReviewField, a: StrategyAdjustment): string {
		const { key, params } = adjustmentKey(a);
		const why = labelWith('strategy_adjusted', key.slice('strategy_adjusted_'.length), params);
		const change = m.strategy_adjusted({
			from: valueText(field, a.original),
			to: valueText(field, a.value)
		});
		return why ? `${change} (${why})` : change;
	}

	function finisherText(v: string): string {
		return label('finisher', v === 'never' ? 'off' : v);
	}

	/** One field value as text (also used for the two sides of a conflict). */
	function valueText(field: ReviewField, value: unknown): string {
		if (value === null || value === undefined) return m.strategy_none();
		const one = typeof value === 'string' || typeof value === 'number' ? String(value) : '';
		switch (field) {
			case 'mode':
				return modeLabel(one);
			case 'sessions_per_week':
				return one;
			case 'max_session_min':
				return m.profile_minutes({ n: one });
			case 'days':
				return (value as string[]).map((d) => label('weekday', d)).join(', ') || m.strategy_none();
			case 'external_activity': {
				const a = value as { type: string; days: string[] };
				if (!a.type || a.type === 'none') return m.strategy_none();
				const days = a.days.map((d) => label('weekday', d)).join(', ');
				return days ? `${label('sport', a.type)}: ${days}` : label('sport', a.type);
			}
			case 'emphasis':
				return (value as string[]).map((p) => label('emphasis', p)).join(', ') || m.strategy_none();
			case 'required_patterns':
				return (value as string[]).map(patternLabel).join(', ') || m.strategy_none();
			case 'prefer_exercises':
			case 'avoid_exercises':
				return (value as string[]).map(exerciseName).join(', ') || m.strategy_none();
			case 'finisher':
				return finisherText(one);
		}
	}

	function exerciseName(id: string): string {
		return exercises.find((e) => e.id === id)?.name ?? idText(id);
	}

	const LISTS: readonly ListField[] = ['required_patterns', 'prefer_exercises', 'avoid_exercises'];
	const isList = (f: ReviewField): f is ListField => (LISTS as readonly string[]).includes(f);
	const itemText = (f: ListField, v: string) =>
		f === 'required_patterns' ? patternLabel(v) : exerciseName(v);

	function options(f: ListField): { value: string; text: string }[] {
		const taken = new Set(strategy[f]);
		if (f === 'required_patterns') {
			return patterns
				.filter((p) => !taken.has(p))
				.map((p) => ({ value: p, text: patternLabel(p) }));
		}
		return exercises
			.filter((e) => !taken.has(e.id))
			.map((e) => ({ value: e.id, text: e.name }))
			.sort((a, b) => a.text.localeCompare(b.text));
	}

	function range(r: Range, step = 1): number[] {
		const out = [];
		for (let n = r.min; n <= r.max; n += step) out.push(n);
		return out;
	}

	const sportDays = $derived(new Set(strategy.external_activity.days));
</script>

<section class="review" aria-labelledby="strategy-title">
	<h3 id="strategy-title">{m.strategy_title()}</h3>
	{#if strategy.fallback}
		<p class="fallback" role="status">{m.strategy_fallback()}</p>
	{/if}
	{#if strategy.notes.length}
		<ul class="notes" role="status">
			{#each strategy.notes as n, i (i)}<li>{n}</li>{/each}
		</ul>
	{/if}
	{#if strategy.summary}<p class="summary">{strategy.summary}</p>{/if}

	<dl>
		{#each rows as row (row.field)}
			<div class="row" class:conflict={row.conflict !== null}>
				<dt>
					{fieldLabel(row.field)}
					<Badge tone={TONE[row.source] ?? 'neutral'}>{sourceLabel(row.source)}</Badge>
				</dt>
				<dd>
					{#if editing && row.field === 'sessions_per_week'}
						<select
							aria-label={fieldLabel(row.field)}
							value={strategy.sessions_per_week}
							onchange={(e) => change(setSessions(strategy, Number(e.currentTarget.value)))}
						>
							{#each range(sessionsRange) as n (n)}<option value={n}>{n}</option>{/each}
						</select>
					{:else if editing && row.field === 'max_session_min'}
						<select
							aria-label={fieldLabel(row.field)}
							value={strategy.max_session_min}
							onchange={(e) => change(setMinutes(strategy, Number(e.currentTarget.value)))}
						>
							{#each range(minutesRange, 5) as n (n)}
								<option value={n}>{m.profile_minutes({ n: String(n) })}</option>
							{/each}
						</select>
					{:else if editing && row.field === 'days'}
						<div class="chips">
							{#each WEEKDAYS as d (d)}
								{#if sportDays.has(d)}
									<!-- an other-sport day can't be a training day -->
									<Chip shape="pill" outline>{label('weekday', d)}</Chip>
								{:else}
									<Chip
										shape="pill"
										selected={strategy.days.includes(d)}
										onclick={() => change(toggleDay(strategy, d))}
									>
										{label('weekday', d)}
									</Chip>
								{/if}
							{/each}
						</div>
					{:else if editing && row.field === 'external_activity'}
						<select
							aria-label={fieldLabel(row.field)}
							value={strategy.external_activity.type}
							onchange={(e) => change(setActivity(strategy, e.currentTarget.value))}
						>
							{#each SPORTS as s (s)}
								<option value={s}>
									{s === 'none' ? m.strategy_sport_none() : label('sport', s)}
								</option>
							{/each}
						</select>
						{#if strategy.external_activity.type !== 'none'}
							<div class="chips" role="group" aria-label={m.strategy_activity_days()}>
								{#each WEEKDAYS as d (d)}
									<Chip
										shape="pill"
										selected={sportDays.has(d)}
										onclick={() => change(toggleActivityDay(strategy, d))}
									>
										{label('weekday', d)}
									</Chip>
								{/each}
							</div>
						{/if}
					{:else if editing && row.field === 'emphasis'}
						<div class="chips">
							{#each PRESETS as p (p)}
								<Chip
									shape="pill"
									selected={strategy.emphasis.includes(p)}
									onclick={() => change(togglePreset(strategy, p))}
								>
									{label('emphasis', p)}
								</Chip>
							{/each}
						</div>
						<p class="muted small">{m.strategy_max_presets({ n: String(MAX_PRESETS) })}</p>
					{:else if editing && row.field === 'finisher'}
						<SegmentedControl
							options={[
								{ value: 'auto', label: finisherText('auto') },
								{ value: 'always', label: finisherText('always') },
								{ value: 'never', label: finisherText('never') }
							]}
							value={strategy.finisher}
							onchange={(v: PlanStrategy['finisher']) => change(setFinisher(strategy, v))}
							label={fieldLabel('finisher')}
						/>
					{:else if editing && isList(row.field)}
						{@const field = row.field}
						<div class="chips">
							{#each strategy[field] as v (v)}
								<Chip
									shape="pill"
									selected
									label={m.strategy_remove({ name: itemText(field, v) })}
									onclick={() => change(removeFrom(strategy, field, v))}
								>
									{itemText(field, v)} ×
								</Chip>
							{/each}
						</div>
						{#if strategy[field].length < MAX_LIST[field]}
							<select
								aria-label={m.strategy_add_label({ field: fieldLabel(field) })}
								value=""
								onchange={(e) => {
									change(addTo(strategy, field, e.currentTarget.value));
									e.currentTarget.value = '';
								}}
							>
								<option value="">{m.strategy_add()}</option>
								{#each options(field) as o (o.value)}<option value={o.value}>
										{o.text}
									</option>{/each}
							</select>
						{/if}
					{:else}
						<span class:muted={row.empty}>{valueText(row.field, row.value)}</span>
					{/if}
					{#if row.evidence}
						<p class="muted small quote">{m.strategy_quote({ quote: row.evidence })}</p>
					{/if}
					{#if row.adjustment}
						<p class="muted small">{adjustmentText(row.field, row.adjustment)}</p>
					{/if}
					{#if row.conflict}
						<div class="clash">
							<p class="small">
								<CircleAlert aria-hidden="true" />
								{m.strategy_conflict({
									text: valueText(row.field, row.conflict.text),
									form: valueText(row.field, row.conflict.form)
								})}
							</p>
							<SegmentedControl
								options={[
									{
										value: 'text',
										label: m.strategy_use_text_value({
											value: valueText(row.field, row.conflict.text)
										})
									},
									{
										value: 'form',
										label: m.strategy_use_form_value({
											value: valueText(row.field, row.conflict.form)
										})
									}
								]}
								value={row.conflict.use}
								onchange={(v: 'text' | 'form') => change(switchConflict(strategy, row.field, v))}
								label={m.strategy_conflict_choice({ field: fieldLabel(row.field) })}
							/>
						</div>
					{/if}
				</dd>
			</div>
		{/each}
	</dl>

	<div class="actions">
		<Button variant="primary" disabled={busy} onclick={() => onconfirm($state.snapshot(strategy))}>
			{confirmLabel ?? m.strategy_confirm()}
		</Button>
		<Button variant="ghost" onclick={() => (editing = !editing)}>
			{editing ? m.strategy_edit_done() : m.strategy_edit()}
		</Button>
		{#if oncancel}<Button variant="ghost" onclick={oncancel}>{m.strategy_cancel()}</Button>{/if}
		{#if ondiscard}
			<Button variant="ghost" disabled={busy} onclick={ondiscard}>{m.strategy_discard()}</Button>
		{/if}
	</div>
</section>

<style>
	.review {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	h3,
	p {
		margin: 0;
	}

	.summary {
		font-style: italic;
	}

	dl {
		margin: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.row {
		display: grid;
		grid-template-columns: minmax(8rem, 12rem) 1fr;
		gap: var(--space-2) var(--space-3);
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-control);
		border: 1px solid var(--border);
	}

	.row.conflict {
		border-color: var(--warn);
		background: var(--warn-soft);
	}

	dt {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 4px;
		font-weight: 600;
		font-size: 14px;
	}

	dd {
		margin: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}

	.quote {
		font-style: italic;
	}

	.clash p {
		display: flex;
		gap: 6px;
		align-items: flex-start;
		color: var(--warn);
		margin-bottom: 6px;
	}

	.clash :global(svg) {
		width: 16px;
		height: 16px;
		flex: none;
		margin-top: 2px;
	}

	.fallback,
	.notes {
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-control);
		background: var(--warn-soft);
	}

	.notes {
		margin: 0;
		padding-left: 1.6rem;
		font-size: 14px;
	}

	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	@media (max-width: 599px) {
		.row {
			grid-template-columns: 1fr;
		}
	}
</style>
