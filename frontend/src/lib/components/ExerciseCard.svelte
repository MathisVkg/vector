<script lang="ts">
	// Plan item card (mockups CardStates 1 + 2). The front shows the dose, load chips, the set bar
	// and the (disabled) log button; ⓘ flips it to How to / Why this one. Tapping the card body
	// does nothing: only buttons and links act, so scrolling never triggers an action.
	import { resolve } from '$app/paths';
	import { ArrowLeftRight, Info, RotateCcw } from '@lucide/svelte';
	import { tick, untrack } from 'svelte';
	import { api } from '../api/client.js';
	import type { Exercise, PlanItemRead, PlanRead } from '../api/types.js';
	import { exerciseDetail } from '../exercises/cache.js';
	import {
		failed,
		initialExplain,
		loading,
		resolved,
		shouldLoad,
		toggleReasons,
		whyView,
		type ExplainState
	} from '../explain.js';
	import { muscleLabel, patternLabel } from '../i18n.js';
	import { m } from '../paraglide/messages.js';
	import { cardModel } from '../today.js';
	import SwapSheet from './SwapSheet.svelte';
	import Chip from './ui/Chip.svelte';
	import IconButton from './ui/IconButton.svelte';
	import SetBar from './ui/SetBar.svelte';

	let {
		item,
		index,
		planId,
		compact = false,
		canSwap = true,
		onswapped
	}: {
		item: PlanItemRead;
		index: number;
		planId: number;
		compact?: boolean;
		canSwap?: boolean;
		onswapped?: (plan: PlanRead) => void;
	} = $props();

	const card = $derived(cardModel(item, index));
	const backId = $derived(`card-back-${item.id}`);

	let flipped = $state(false);
	let swapOpen = $state(false);
	let selectedLoad = $state<number | null>(null); // local only, nothing is saved yet
	let detail = $state<Exercise | null>(null);
	let detailError = $state(false);
	let infoButton: HTMLButtonElement | undefined = $state();
	let backButton: HTMLButtonElement | undefined = $state();

	// "Why this one": the assistant's text, requested on the first flip (reasons meanwhile).
	let why = $state<ExplainState>(initialExplain());
	const whyShown = $derived(whyView(why));
	let whyFor = $state(untrack(() => item.exercise_id)); // the exercise `why` belongs to
	$effect(() => {
		// A swap keeps the item id but changes the exercise: start again.
		if (item.exercise_id !== whyFor) {
			whyFor = item.exercise_id;
			why = initialExplain();
			detail = null;
			if (flipped) loadWhy();
		}
	});

	function loadWhy() {
		if (!shouldLoad(why)) return;
		why = loading(why);
		const exerciseId = item.exercise_id;
		api.explainItem(planId, item.id).then(
			(r) => {
				if (exerciseId === item.exercise_id) why = resolved(why, r);
			},
			() => (why = failed(why)) // silent: the reasons stay
		);
	}

	async function flip(toBack: boolean) {
		flipped = toBack;
		if (toBack && !detail) {
			exerciseDetail(item.exercise_id).then(
				(ex) => (detail = ex),
				() => (detailError = true)
			);
		}
		if (toBack) loadWhy();
		await tick();
		(toBack ? backButton : infoButton)?.focus();
	}

	const swapCandidates = $derived(canSwap && item.candidates_named.length > 1);
</script>

<div class="flip" class:compact class:flipped>
	<div class="inner">
		<!-- front -->
		<article class="face front" inert={flipped} aria-hidden={flipped}>
			<div class="head">
				<span class="num">{card.number}</span>
				{#if compact}
					<div class="title">
						<span class="tag">{patternLabel(item.pattern)}</span>
						<a class="name" href={resolve('/exercises/[id]', { id: item.exercise_id })}>
							{item.name}
						</a>
					</div>
					<div class="dose-compact">
						<span class="big">{card.sets}×{card.target}</span>
						<span class="meta">
							{card.perSide ? `${m.card_per_side()} · ` : ''}{card.interval ??
								[card.rir ? `RIR ${card.rir}` : null, card.rest].filter(Boolean).join(' · ')}
						</span>
					</div>
				{:else}
					<span class="badge">{patternLabel(item.pattern)}</span>
					<span class="spacer"></span>
					{#if swapCandidates}
						<IconButton label={m.card_swap()} onclick={() => (swapOpen = true)}>
							<ArrowLeftRight aria-hidden="true" />
						</IconButton>
					{/if}
					<IconButton
						label={m.card_info()}
						aria-expanded={flipped}
						aria-controls={backId}
						bind:ref={infoButton}
						onclick={() => flip(true)}
					>
						<Info aria-hidden="true" />
					</IconButton>
				{/if}
			</div>

			{#if !compact}
				<a class="name" href={resolve('/exercises/[id]', { id: item.exercise_id })}>{item.name}</a>
				<div class="dose">
					<span class="sets">{card.sets}</span>
					<span class="x" aria-hidden="true">×</span>
					<span class="target">{card.target}</span>
					<span class="visually-hidden">
						{card.unit === 'reps'
							? m.card_reps()
							: card.unit === 'seconds'
								? m.card_seconds()
								: m.card_rounds()}
					</span>
				</div>
				<div class="meta-chips">
					{#if card.perSide}<span class="meta-chip">{m.card_per_side()}</span>{/if}
					{#if card.interval}
						<span class="meta-chip">{card.interval}</span>
					{:else}
						{#if card.rir}<span class="meta-chip">RIR {card.rir}</span>{/if}
						<span class="meta-chip">{card.rest}</span>
					{/if}
				</div>
			{/if}

			{#if card.loads.length}
				<div class="loads" role="group" aria-label={m.plan_loads()}>
					{#each card.loads as kg (kg)}
						<Chip
							selected={selectedLoad === kg}
							onclick={() => (selectedLoad = selectedLoad === kg ? null : kg)}
							label={`${kg} kg`}
						>
							{kg}{selectedLoad === kg ? ' kg' : ''}
						</Chip>
					{/each}
				</div>
			{/if}

			<div class="bar-row">
				<SetBar
					total={card.setSegments}
					label={m.card_sets_done({ done: '0', total: String(card.setSegments) })}
				/>
				{#if compact}
					{#if swapCandidates}
						<IconButton label={m.card_swap()} onclick={() => (swapOpen = true)}>
							<ArrowLeftRight aria-hidden="true" />
						</IconButton>
					{/if}
					<IconButton
						label={m.card_info()}
						aria-expanded={flipped}
						aria-controls={backId}
						bind:ref={infoButton}
						onclick={() => flip(true)}
					>
						<Info aria-hidden="true" />
					</IconButton>
				{/if}
			</div>

			{#if !card.isFinisher}
				<button type="button" class="log" disabled aria-describedby="log-soon-{item.id}">
					{m.card_log_set({ n: '1' })}
				</button>
				<p class="soon" id="log-soon-{item.id}">{m.card_log_soon()}</p>
			{/if}
		</article>

		<!-- back -->
		<article class="face back" id={backId} inert={!flipped} aria-hidden={!flipped}>
			<div class="head">
				<span class="back-name">{item.name}</span>
				<span class="spacer"></span>
				<IconButton label={m.card_flip_back()} bind:ref={backButton} onclick={() => flip(false)}>
					<RotateCcw aria-hidden="true" />
				</IconButton>
			</div>
			<section>
				<h3 class="eyebrow">{m.card_how_to()}</h3>
				{#if detail}
					<ol>
						{#each detail.instructions as step, i (i)}<li>{step}</li>{/each}
					</ol>
				{:else if detailError}
					<p class="muted small">{m.card_detail_error()}</p>
				{:else}
					<p class="muted small">{m.common_loading()}</p>
				{/if}
			</section>
			{#if item.reasons_text.length || whyShown.mode === 'ai'}
				<section aria-busy={whyShown.busy}>
					<h3 class="eyebrow why-head">
						{m.card_why()}
						{#if whyShown.mode === 'ai'}
							<span class="ai" title={m.card_ai_hint({ model: why.model ?? '' })}>
								{m.card_ai()}
							</span>
						{/if}
					</h3>
					{#if whyShown.mode === 'ai'}
						<p class="ai-text">{whyShown.text}</p>
					{:else}
						<ul>
							{#each item.reasons_text as r, i (i)}<li>{r.sentence}</li>{/each}
						</ul>
					{/if}
					{#if whyShown.canToggle}
						<button
							type="button"
							class="link-btn"
							aria-pressed={why.showReasons}
							onclick={() => (why = toggleReasons(why))}
						>
							{why.showReasons ? m.card_show_ai() : m.card_show_reasons()}
						</button>
					{/if}
				</section>
			{/if}
			{#if detail}
				<p class="muscles">
					{detail.muscles.primary.map(muscleLabel).join(', ')}{#if detail.muscles.secondary.length}
						· {detail.muscles.secondary.map(muscleLabel).join(', ')}{/if}
				</p>
			{/if}
		</article>
	</div>
</div>

{#if swapCandidates}
	<SwapSheet bind:open={swapOpen} {planId} {item} {onswapped} />
{/if}

<style>
	.flip {
		perspective: 1600px;
	}

	.inner {
		display: grid;
		transition: transform var(--dur-flip) var(--ease);
		transform-style: preserve-3d;
		height: 100%;
	}

	.flipped .inner {
		transform: rotateY(180deg);
	}

	.face {
		grid-area: 1 / 1;
		backface-visibility: hidden;
		-webkit-backface-visibility: hidden;
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: var(--radius-card);
		padding: var(--space-4);
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		min-width: 0;
	}

	.back {
		transform: rotateY(180deg);
		border-color: var(--accent);
		gap: 14px;
	}

	/* reduced motion: no 3D turn, a short crossfade instead */
	@media (prefers-reduced-motion: reduce) {
		.inner,
		.flipped .inner {
			transform: none;
		}

		.back {
			transform: none;
		}

		.face {
			transition: opacity 150ms linear !important;
		}

		.front {
			opacity: 1;
		}

		.back,
		.flipped .front {
			opacity: 0;
			pointer-events: none;
		}

		.flipped .back {
			opacity: 1;
			pointer-events: auto;
		}
	}

	.head {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.spacer {
		flex: 1;
	}

	/* a long pattern name ("Horizontal push") must not push the buttons out of a 264 px card */
	.head .badge {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.head :global(button) {
		flex: none;
	}

	.num {
		font: 700 26px var(--font-display);
		color: var(--accent);
	}

	.name {
		font-size: 18px;
		font-weight: 600;
		color: var(--text);
		text-decoration: none;
	}

	.name:hover {
		color: var(--accent-hover);
	}

	.dose {
		display: flex;
		align-items: baseline;
		gap: var(--space-2);
	}

	.sets {
		font: 700 40px/1 var(--font-display);
		letter-spacing: -0.03em;
	}

	.x {
		color: var(--muted);
	}

	.target {
		font: 700 28px var(--font-display);
	}

	.meta-chips {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
		font-size: 13px;
	}

	.meta-chip {
		padding: 4px 8px;
		border-radius: var(--radius-small);
		border: 1px solid var(--border-strong);
		color: var(--text-2);
	}

	.loads {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}

	.bar-row {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		min-height: 8px;
	}

	.log {
		width: 100%;
		min-height: 48px;
		border: none;
		border-radius: var(--radius-control);
		background: var(--accent);
		color: var(--on-accent);
		font: 700 15px var(--font);
		margin-top: auto;
	}

	.log:disabled {
		opacity: 0.35;
	}

	.soon {
		margin: -6px 0 0;
		font-size: 12px;
		color: var(--muted);
		text-align: center;
	}

	.back-name {
		font-size: 18px;
		font-weight: 600;
	}

	.back section {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	.back h3 {
		margin: 0;
	}

	.back ol,
	.back ul {
		margin: 0;
		padding-left: 18px;
		font-size: 14px;
		line-height: 1.5;
		color: var(--text-2);
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	.muscles {
		margin: 0;
		font-size: 13px;
		color: var(--muted);
	}

	.why-head {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.ai {
		padding: 1px 6px;
		border-radius: var(--radius-small);
		border: 1px solid var(--accent);
		color: var(--accent);
		font-size: 10px;
		letter-spacing: 0.06em;
	}

	.ai-text {
		margin: 0;
		font-size: 14px;
		line-height: 1.5;
		color: var(--text-2);
	}

	.link-btn {
		align-self: flex-start;
		min-height: 32px;
		padding: 0;
		border: none;
		background: none;
		color: var(--text-2);
		font-size: 13px;
		text-decoration: underline;
		cursor: pointer;
	}

	.link-btn:hover {
		color: var(--text);
	}

	/* --- compact (phone stack) -------------------------------------------------------- */

	/* Phone stack: only the visible face sets the card height (no empty space under a short
	   front such as the finisher's); the hidden face is laid over it. */
	.compact .inner {
		position: relative;
	}

	.compact .face[inert] {
		position: absolute;
		inset: 0;
		overflow: hidden;
	}

	.compact .face {
		border-radius: 16px;
		padding: 14px;
		gap: 10px;
	}

	.compact .head {
		gap: var(--space-3);
		align-items: flex-start;
	}

	.compact .num {
		font-size: 22px;
		width: 30px;
		flex: none;
	}

	.title {
		flex: 1;
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}

	.tag {
		font-size: 11px;
		font-weight: 600;
		letter-spacing: 0.04em;
		text-transform: uppercase;
		color: var(--muted);
	}

	.compact .name {
		font-size: 17px;
	}

	.dose-compact {
		text-align: right;
		display: flex;
		flex-direction: column;
		align-items: flex-end;
	}

	.dose-compact .big {
		font: 700 24px/1 var(--font-display);
		white-space: nowrap;
	}

	.dose-compact .meta {
		font-size: 12px;
		color: var(--muted);
		margin-top: 4px;
		white-space: nowrap;
	}

	.compact .loads,
	.compact .bar-row {
		padding-left: 42px;
	}

	.compact .log {
		min-height: var(--touch);
	}
</style>
