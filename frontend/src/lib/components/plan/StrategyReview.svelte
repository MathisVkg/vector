<script lang="ts">
	// Strategy review card (TASK-012): what the planner will use, each field marked "from your
	// text" or "from your options". Conflicts between the text and the form are highlighted;
	// the text wins by default and the user can switch. "Edit" changes the focus presets, the
	// finisher and removes list entries. "Confirm and plan" hands the strategy back.
	import { CircleAlert } from '@lucide/svelte';
	import type { PlanStrategy, StrategySource } from '../../api/types.js';
	import { label, modeLabel, patternLabel } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import {
		idText,
		MAX_PRESETS,
		PRESETS,
		removeFrom,
		reviewRows,
		setFinisher,
		switchConflict,
		togglePreset,
		type ReviewField
	} from '../../plans/strategy.js';
	import Badge from '../ui/Badge.svelte';
	import Button from '../ui/Button.svelte';
	import Chip from '../ui/Chip.svelte';
	import SegmentedControl from '../ui/SegmentedControl.svelte';

	let {
		strategy = $bindable(),
		busy = false,
		confirmLabel,
		onconfirm,
		oncancel
	}: {
		strategy: PlanStrategy;
		busy?: boolean;
		confirmLabel?: string;
		onconfirm: (strategy: PlanStrategy) => void;
		oncancel?: () => void;
	} = $props();

	let editing = $state(false);
	const rows = $derived(reviewRows(strategy));

	function fieldLabel(field: ReviewField): string {
		return label('strategy_field', field);
	}

	function sourceLabel(source: StrategySource): string {
		return source === 'text'
			? m.strategy_from_text()
			: source === 'form'
				? m.strategy_from_form()
				: m.strategy_from_default();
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
				return (value as string[]).map(idText).join(', ') || m.strategy_none();
			case 'finisher':
				return finisherText(one);
		}
	}

	const LISTS = ['required_patterns', 'prefer_exercises', 'avoid_exercises'] as const;
	type ListField = (typeof LISTS)[number];
	const isList = (f: ReviewField): f is ListField => (LISTS as readonly string[]).includes(f);
	const itemText = (f: ListField, v: string) =>
		f === 'required_patterns' ? patternLabel(v) : idText(v);
</script>

<section class="review" aria-labelledby="strategy-title">
	<h3 id="strategy-title">{m.strategy_title()}</h3>
	{#if strategy.fallback}
		<p class="fallback" role="status">{m.strategy_fallback()}</p>
	{/if}
	{#if strategy.summary}<p class="summary">{strategy.summary}</p>{/if}

	<dl>
		{#each rows as row (row.field)}
			<div class="row" class:conflict={row.conflict !== null}>
				<dt>
					{fieldLabel(row.field)}
					<Badge tone={row.source === 'text' ? 'accent' : 'neutral'}>
						{sourceLabel(row.source)}
					</Badge>
				</dt>
				<dd>
					{#if editing && row.field === 'emphasis'}
						<div class="chips">
							{#each PRESETS as p (p)}
								<Chip
									shape="pill"
									selected={strategy.emphasis.includes(p)}
									onclick={() => (strategy = togglePreset(strategy, p))}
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
							onchange={(v: PlanStrategy['finisher']) => (strategy = setFinisher(strategy, v))}
							label={fieldLabel('finisher')}
						/>
					{:else if editing && isList(row.field) && strategy[row.field].length}
						{@const field = row.field}
						<div class="chips">
							{#each strategy[field] as v (v)}
								<Chip
									shape="pill"
									selected
									label={m.strategy_remove({ name: itemText(field, v) })}
									onclick={() => (strategy = removeFrom(strategy, field, v))}
								>
									{itemText(field, v)} ×
								</Chip>
							{/each}
						</div>
					{:else}
						<span class:muted={row.empty}>{valueText(row.field, row.value)}</span>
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
									{ value: 'text', label: m.strategy_use_text() },
									{ value: 'form', label: m.strategy_use_form() }
								]}
								value={row.conflict.use}
								onchange={(v: 'text' | 'form') =>
									(strategy = switchConflict(strategy, row.field, v))}
								label={m.strategy_conflict_choice({ field: fieldLabel(row.field) })}
							/>
						</div>
					{/if}
				</dd>
			</div>
		{/each}
	</dl>

	{#if strategy.notes.length}
		<ul class="notes muted small">
			{#each strategy.notes as n, i (i)}<li>{n}</li>{/each}
		</ul>
	{/if}

	<div class="actions">
		<Button variant="primary" disabled={busy} onclick={() => onconfirm($state.snapshot(strategy))}>
			{confirmLabel ?? m.strategy_confirm()}
		</Button>
		<Button variant="ghost" onclick={() => (editing = !editing)}>
			{editing ? m.strategy_edit_done() : m.strategy_edit()}
		</Button>
		{#if oncancel}<Button variant="ghost" onclick={oncancel}>{m.strategy_cancel()}</Button>{/if}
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

	.fallback {
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-control);
		background: var(--warn-soft);
	}

	.notes {
		margin: 0;
		padding-left: 1.1rem;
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
