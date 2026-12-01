<script lang="ts">
	import { resolve } from '$app/paths';
	import { ApiError, api } from '../api/client.js';
	import type { PlanItemRead, PlanRead } from '../api/types.js';
	import { label, muscleLabel, patternLabel } from '../i18n.js';
	import { m } from '../paraglide/messages.js';
	import {
		dateParts,
		doseText,
		sessionBlocks,
		swapOptions,
		volumeBars,
		type ViewBlockName
	} from '../plans/view.js';

	let { plan, onchange }: { plan: PlanRead; onchange?: (plan: PlanRead) => void } = $props();

	let openSwap = $state<number | null>(null);
	let swapError = $state<string | null>(null);
	let swapping = $state(false);
	let showVolume = $state(false);

	const bars = $derived(volumeBars(plan.volume));
	const canSwap = $derived(plan.status !== 'archived');

	function blockTitle(name: ViewBlockName): string {
		return label('plan_block', name);
	}

	function minutes(sec: number): string {
		return m.plan_minutes({ n: String(Math.round(sec / 60)) });
	}

	function dayLabel(iso: string, weekday: string): string {
		const { day, month } = dateParts(iso);
		return `${label('weekday', weekday)} ${day}.${month}.`;
	}

	async function swap(item: PlanItemRead, exerciseId: string) {
		swapping = true;
		swapError = null;
		try {
			const updated = await api.swapItem(plan.id, item.id, exerciseId);
			openSwap = null;
			onchange?.(updated);
		} catch (err) {
			swapError = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		} finally {
			swapping = false;
		}
	}
</script>

{#if plan.modifier}
	<p class="notice">
		{plan.modifier.kind === 'deload_week'
			? m.plan_modifier_deload({ rir: String(plan.modifier.rir_fixed ?? '') })
			: m.plan_modifier_break({
					percent: String(Math.round((1 - plan.modifier.sets_factor) * 100)),
					rir: String(plan.modifier.rir_delta)
				})}
	</p>
{/if}

{#if plan.warnings.length}
	<ul class="warnings">
		{#each plan.warnings as w, i (i)}
			<li>
				⚠ {label('plan_warning', w.code)}{w.params.muscle
					? `: ${muscleLabel(w.params.muscle)} (${w.params.sets})`
					: ''}{w.params.slot ? ` (${w.params.slot})` : ''}
			</li>
		{/each}
	</ul>
{/if}

{#each plan.sessions as session (session.id)}
	<section class="card session">
		<header class="session-head">
			<h2>{dayLabel(session.date, session.weekday)}</h2>
			<span class="badge accent">{m.plan_session({ name: session.template })}</span>
			<span class="muted small">
				≈ {m.plan_minutes({ n: String(Math.round(session.estimated_min)) })}
			</span>
		</header>

		{#each sessionBlocks(session) as block (block.name)}
			<div class="block">
				<h3>
					{blockTitle(block.name)}
					{#if block.durationSec}<span class="muted small">
							· {minutes(block.durationSec)}
						</span>{/if}
				</h3>
				{#if block.durationSec}
					<p class="muted small">{label('plan_block_text', block.name)}</p>
				{/if}
				<ol class="items">
					{#each block.items as item (item.id)}
						{@const dose = doseText(item)}
						<li class="item">
							<div class="item-head">
								<a class="name" href={resolve('/exercises/[id]', { id: item.exercise_id })}>
									{item.name}
								</a>
								<span class="muted small">{patternLabel(item.pattern)}</span>
							</div>
							<div class="dose">
								<strong>{dose.main}</strong>
								{#if dose.rir}<span>{m.plan_rir({ rir: dose.rir })}</span>{/if}
								<span>{m.plan_rest({ rest: dose.rest })}</span>
							</div>
							{#if item.load_hint}
								<div class="loads" aria-label={m.plan_loads()}>
									{#each item.load_hint.loads_kg as kg (kg)}
										<span class="chip">{kg} kg</span>
									{/each}
								</div>
								<p class="muted small">{m.plan_load_hint({ rir: dose.rir ?? '' })}</p>
							{/if}
							{#if item.reasons_text.length}
								<ul class="reasons small">
									{#each item.reasons_text as r, i (i)}<li>{r.sentence}</li>{/each}
								</ul>
							{/if}
							{#if canSwap && item.candidates_named.length > 1}
								<button
									type="button"
									class="small-btn"
									aria-expanded={openSwap === item.id}
									onclick={() => {
										openSwap = openSwap === item.id ? null : item.id;
										swapError = null;
									}}
								>
									⇄ {m.plan_swap()}
								</button>
								{#if openSwap === item.id}
									<div class="swap">
										{#each swapOptions(item) as opt (opt.exerciseId)}
											<div class="option">
												<div>
													<strong>{opt.name}</strong>
													<span class="muted small">
														{m.plan_score({ score: opt.score.toFixed(2) })}
													</span>
													<div class="why">
														{#each opt.why as w (w.part)}
															<span class="chip {w.better ? 'up' : 'down'}">
																{w.better ? '▲' : '▼'}
																{label('plan_part', w.part)}
															</span>
														{/each}
														{#if !opt.why.length}<span class="muted small">
																{m.plan_swap_same()}
															</span>{/if}
													</div>
												</div>
												<button
													type="button"
													class="small-btn primary"
													disabled={swapping}
													onclick={() => swap(item, opt.exerciseId)}
												>
													{m.plan_swap_use()}
												</button>
											</div>
										{/each}
										{#if swapError}<p class="form-error">{swapError}</p>{/if}
									</div>
								{/if}
							{/if}
						</li>
					{/each}
				</ol>
			</div>
		{/each}

		{#if session.removed.length}
			<p class="muted small">
				{m.plan_removed()}
				{session.removed
					.map((r) => `${patternLabel(r.pattern)} (${label('plan_removed', r.reason)})`)
					.join(', ')}
			</p>
		{/if}
	</section>
{/each}

<section class="card">
	<button
		type="button"
		class="link-btn"
		aria-expanded={showVolume}
		onclick={() => (showVolume = !showVolume)}
	>
		<h2>{m.plan_volume()} {showVolume ? '▾' : '▸'}</h2>
	</button>
	{#if showVolume}
		<p class="muted small">{m.plan_volume_help()}</p>
		<ul class="volume">
			{#each bars as bar (bar.muscle)}
				<li>
					<span class="muscle">{muscleLabel(bar.muscle)}</span>
					<span
						class="bar"
						title={`${bar.sets} / ${bar.line.target_min}–${bar.line.target_max} (max ${bar.line.maximum})`}
					>
						<span
							class="target"
							style="left:{bar.targetFrom}%;width:{bar.targetTo - bar.targetFrom}%"
						></span>
						<span class="fill {bar.status}" style="width:{bar.fill}%"></span>
						<span class="max" style="left:{bar.maximum}%"></span>
					</span>
					<span class="num small">{bar.sets}</span>
				</li>
			{/each}
		</ul>
	{/if}
</section>

<style>
	.notice {
		background: var(--accent-soft);
		border-radius: var(--radius);
		padding: 0.5rem 0.75rem;
	}

	.warnings {
		list-style: none;
		padding: 0;
		margin: 0 0 var(--gap);
		color: var(--warn);
		font-size: 0.9rem;
	}

	.session-head {
		display: flex;
		align-items: baseline;
		gap: 0.6rem;
		flex-wrap: wrap;
	}

	.session-head h2 {
		margin: 0;
	}

	.block h3 {
		margin: 1rem 0 0.25rem;
		font-size: 0.95rem;
		color: var(--muted);
		text-transform: uppercase;
		letter-spacing: 0.04em;
	}

	.items {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	.item {
		border-top: 1px solid var(--border);
		padding: 0.6rem 0;
	}

	.item-head {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 0.5rem;
		flex-wrap: wrap;
	}

	.name {
		font-weight: 700;
		font-size: 1.05rem;
		text-decoration: none;
	}

	.dose {
		display: flex;
		flex-wrap: wrap;
		gap: 0.25rem 0.9rem;
		margin: 0.2rem 0;
		font-variant-numeric: tabular-nums;
	}

	.loads,
	.why {
		display: flex;
		flex-wrap: wrap;
		gap: 0.3rem;
		margin-top: 0.25rem;
	}

	.chip {
		display: inline-block;
		padding: 0.05rem 0.5rem;
		border-radius: 999px;
		background: var(--surface-2);
		border: 1px solid var(--border);
		font-size: 0.8rem;
		font-variant-numeric: tabular-nums;
	}

	.chip.up {
		color: var(--ok);
		border-color: var(--ok);
	}

	.chip.down {
		color: var(--muted);
	}

	.reasons {
		margin: 0.25rem 0;
		padding-left: 1.1rem;
		color: var(--muted);
	}

	.swap {
		margin-top: 0.4rem;
		border: 1px solid var(--border);
		border-radius: var(--radius);
		padding: 0.5rem;
	}

	.option {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 0.5rem;
		padding: 0.35rem 0;
	}

	.option + .option {
		border-top: 1px solid var(--border);
	}

	.link-btn {
		background: none;
		border: none;
		padding: 0;
		text-align: left;
	}

	.link-btn h2 {
		margin: 0;
	}

	.volume {
		list-style: none;
		padding: 0;
		margin: 0;
	}

	.volume li {
		display: grid;
		grid-template-columns: 8rem 1fr 2.5rem;
		align-items: center;
		gap: 0.5rem;
		padding: 0.15rem 0;
	}

	.muscle {
		font-size: 0.875rem;
	}

	.bar {
		position: relative;
		height: 0.7rem;
		background: var(--surface-2);
		border-radius: 3px;
		overflow: hidden;
	}

	.bar .target {
		position: absolute;
		top: 0;
		bottom: 0;
		background: var(--ok-soft);
	}

	.bar .fill {
		position: absolute;
		left: 0;
		top: 0.2rem;
		bottom: 0.2rem;
		border-radius: 2px;
		background: var(--accent);
	}

	.bar .fill.below,
	.bar .fill.low {
		background: var(--warn);
	}

	.bar .fill.over {
		background: var(--danger);
	}

	.bar .max {
		position: absolute;
		top: 0;
		bottom: 0;
		width: 2px;
		margin-left: -2px;
		background: var(--danger);
	}

	.num {
		text-align: right;
		font-variant-numeric: tabular-nums;
	}
</style>
