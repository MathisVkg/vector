<script lang="ts">
	// Plan item card (mockups CardStates 1 + 2). The front shows the dose, load chips, the set bar
	// and the (disabled) log button; ⓘ flips it to How to / Why this one. Tapping the card body
	// does nothing: only buttons and links act, so scrolling never triggers an action.
	import { resolve } from '$app/paths';
	import { ArrowLeftRight, Info, Minus, Plus, RotateCcw } from '@lucide/svelte';
	import { tick, untrack } from 'svelte';
	import { api } from '../api/client.js';
	import type { Exercise, PlanItemRead, PlanRead, PlanSessionRead } from '../api/types.js';
	import type { Training } from '../training/controller.svelte.js';
	import {
		formatClock,
		needsLoadPick,
		ROUNDS_MAX,
		ROUNDS_MIN,
		roundsNote,
		setText,
		type LocalSet
	} from '../training/logic.js';
	import Sheet from './ui/Sheet.svelte';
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
		onswapped,
		training = null,
		planSession = null,
		logState = 'none',
		onedit,
		weekSessions = [],
		sessionId = null
	}: {
		item: PlanItemRead;
		index: number;
		planId: number;
		compact?: boolean;
		canSwap?: boolean;
		onswapped?: (plan: PlanRead) => void;
		/** TASK-010: the training controller and this card's plan session (Today only). */
		training?: Training | null;
		planSession?: PlanSessionRead | null;
		/** active = logging; ready = start the session first; future = its day hasn't come. */
		logState?: 'active' | 'ready' | 'future' | 'done' | 'none';
		onedit?: (item: PlanItemRead, set: LocalSet) => void;
		/** TASK-017: the week's sessions and this card's, for the swap sheet's "also on Fri". */
		weekSessions?: PlanSessionRead[];
		sessionId?: number | null;
	} = $props();

	const card = $derived(cardModel(item, index));
	const backId = $derived(`card-back-${item.id}`);
	const logged = $derived(training ? training.setsOf(item.id) : []);
	// TASK-026: the finisher's rounds can be changed for this session, before or while logging.
	const rounds = $derived(card.isFinisher && training ? training.roundsOf(item) : item.sets);
	const canChangeRounds = $derived(
		card.isFinisher && Boolean(training) && (logState === 'active' || logState === 'ready')
	);
	const roundsText = $derived.by(() => {
		const n = String(rounds);
		const note = roundsNote(item, rounds);
		if (note === 'light') return m.card_rounds_light({ n });
		if (note === 'hold') return m.card_rounds_hold({ n });
		return note === 'max' ? m.card_rounds_max({ n }) : m.card_rounds_next({ n });
	});
	// Finisher rounds get a bar while logging (one segment per round).
	const segments = $derived(
		card.isFinisher ? (logState === 'active' ? rounds : 0) : card.setSegments
	);
	const restShown = $derived(training ? training.restFor(item) : item.rest_sec);
	const editable = $derived(Boolean(onedit) && (logState === 'active' || logState === 'done'));
	const resting = $derived(
		training?.rest && training.rest.planItemId === item.id ? training.restLeft : null
	);

	let flipped = $state(false);
	let swapOpen = $state(false);
	// The prescribed load is pre-highlighted; after a set, the load just used.
	let selectedLoad = $state<number | null>(untrack(() => item.load_kg));
	$effect(() => {
		const last = logged.at(-1);
		if (last && last.load_kg !== null) selectedLoad = last.load_kg;
	});

	// TASK-011 fix: a loaded exercise with no load to log asks for one first (once).
	let pickOpen = $state(false);
	function logSet() {
		if (!training || !planSession) return;
		if (needsLoadPick(item, training.sets, selectedLoad, training.lastLoads)) {
			pickOpen = true;
			return;
		}
		training.log(item, planSession, selectedLoad);
	}
	function pickLoad(kg: number) {
		selectedLoad = kg; // pre-selected for the next sets
		pickOpen = false;
		if (training && planSession) training.log(item, planSession, kg);
	}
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

	// TASK-021: a mobility item can also be skipped while logging (the swap sheet's "Skip")
	const mobility = $derived(card.isMobility);
	const skipped = $derived(Boolean(training?.skipped.includes(item.id)));
	const swapCandidates = $derived(
		canSwap && (item.candidates_named.length > 1 || (mobility && logState === 'active'))
	);
	const holding = $derived(
		training?.rest?.kind === 'hold' && training.rest.planItemId === item.id
			? training.restLeft
			: null
	);
	const roundsDone = $derived(logged.length >= item.sets);
</script>

{#snippet setLine(s: LocalSet)}
	<span>
		{m.card_set_n({ n: String(s.setIndex) })} · {setText(s)}{#if s.rir !== null}
			<span class="muted"> · RIR {s.rir === 3 ? '3+' : s.rir}</span>{/if}
	</span>
	{#if s.status === 'pending'}<span class="pending-mark">{m.card_pending()}</span>{/if}
{/snippet}

<!-- TASK-017: the rest value itself is the control: tap to cycle 60 / 75 / 90 / 120 s; a dot
     when it is not the plan's. A chip on the wide card, inline in the phone card's dose line. -->
{#snippet restChip(kind: string)}
	<button
		type="button"
		class="{kind} rest-chip"
		class:changed={restShown !== item.rest_sec}
		aria-label={m.card_rest_cycle({ s: String(restShown), planned: String(item.rest_sec) })}
		onclick={() => training?.cycleRest(item)}
	>
		{restShown} s
	</button>
{/snippet}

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
						<span class="big">{card.isFinisher ? rounds : card.sets}×{card.target}</span>
						<span class="meta">
							{#if mobility}{card.perSide ? m.card_per_side() : ''}{:else}{card.perSide
									? `${m.card_per_side()} · `
									: ''}{/if}{#if mobility}{:else if card.interval}{card.interval}{:else}{card.rir
									? `RIR ${card.rir} · `
									: ''}{#if training && item.rest_sec > 0}{@render restChip(
										'inline'
									)}{:else}{restShown} s{/if}{/if}
						</span>
					</div>
				{:else}
					<span class="badge" title={patternLabel(item.pattern)}>{patternLabel(item.pattern)}</span>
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
					<span class="sets">{card.isFinisher ? rounds : card.sets}</span>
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
					{#if mobility}
						<!-- TASK-021: no RIR, no rest chip: a short move to the next item -->
					{:else if card.interval}
						<span class="meta-chip">{card.interval}</span>
					{:else}
						{#if card.rir}<span class="meta-chip">RIR {card.rir}</span>{/if}
						{#if training && item.rest_sec > 0}
							{@render restChip('meta-chip')}
						{:else}
							<span class="meta-chip">{card.rest}</span>
						{/if}
					{/if}
				</div>
			{/if}

			{#if item.load_kg !== null || item.progression?.target_reps || item.progression?.rung === 'tempo' || item.tempo}
				<p class="suggest">
					{#if item.load_kg !== null}{m.card_suggested({ kg: String(item.load_kg) })}{/if}
					{#if item.progression?.target_reps}
						{item.load_kg !== null ? ' · ' : ''}{m.card_aim_for({
							n: String(item.progression.target_reps)
						})}
					{/if}
					{#if item.progression?.rung === 'tempo'}
						· {m.card_tempo({
							down: String(item.progression.tempo_eccentric_s ?? 3),
							pause: String(item.progression.tempo_pause_s ?? 1)
						})}
					{:else if item.tempo}
						<!-- 0.5.0: the dosing's tempo note (leg endurance, strength with light weights) -->
						{item.load_kg !== null || item.progression?.target_reps ? ' · ' : ''}{item.tempo.pause
							? m.card_tempo({
									down: String(item.tempo.eccentric),
									pause: String(item.tempo.pause)
								})
							: m.card_tempo_down({ down: String(item.tempo.eccentric) })}
					{/if}
				</p>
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

			<!-- TASK-026: the set log stays at the bottom of the card, whatever is above it -->
			<div class="log-area">
				{#if canChangeRounds}
					<div class="rounds" role="group" aria-label={m.card_rounds_change()}>
						<IconButton
							label={m.card_rounds_less()}
							disabled={rounds <= Math.max(ROUNDS_MIN, logged.length)}
							onclick={() => training?.changeRounds(item, -1)}
						>
							<Minus aria-hidden="true" />
						</IconButton>
						<span class="rounds-note" aria-live="polite">{roundsText}</span>
						<IconButton
							label={m.card_rounds_more()}
							disabled={rounds >= ROUNDS_MAX}
							onclick={() => training?.changeRounds(item, 1)}
						>
							<Plus aria-hidden="true" />
						</IconButton>
					</div>
				{/if}
				<div class="bar-row">
					<SetBar
						total={segments}
						done={logged.length}
						pending={logged.flatMap((s, i) => (s.status === 'pending' ? [i] : []))}
						label={m.card_sets_done({ done: String(logged.length), total: String(segments) })}
						segmentLabel={(i) => m.card_edit_set({ n: String(i + 1) })}
						onsegment={editable ? (i: number) => onedit?.(item, logged[i]) : undefined}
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

				{#if logged.length}
					<ol class="logged" aria-label={m.card_logged_sets()}>
						{#each logged as s (s.clientId)}
							<li class:pending={s.status === 'pending'}>
								{#if editable}
									<!-- TASK-017: the whole line opens edit / delete (a scroll never clicks) -->
									<button
										type="button"
										class="set-line"
										aria-label={m.card_edit_set({ n: String(s.setIndex) })}
										onclick={() => onedit?.(item, s)}
									>
										{@render setLine(s)}
									</button>
								{:else}
									{@render setLine(s)}
								{/if}
							</li>
						{/each}
					</ol>
				{/if}

				{#if holding !== null && training}
					<!-- TASK-021: the hold's countdown (the app's timer); its end logs the round -->
					<div class="rest hold" role="timer" aria-live="off">
						<span class="rest-label">
							{training.switchSides ? m.mobility_switch_sides() : m.mobility_hold()}
						</span>
						<span class="rest-clock">{formatClock(holding)}</span>
						<button type="button" class="rest-btn" onclick={() => training?.stopHold()}>
							{m.mobility_stop()}
						</button>
					</div>
				{/if}

				{#if resting !== null && training && !mobility}
					<div class="rest" class:over={training.restDone} role="timer" aria-live="off">
						<span class="rest-label">{m.card_rest()}</span>
						<span class="rest-clock">{formatClock(resting)}</span>
						<button type="button" class="rest-btn" onclick={() => training?.moreRest(15)}>
							+15 s
						</button>
						<button type="button" class="rest-btn" onclick={() => training?.skipRest()}>
							{m.card_rest_skip()}
						</button>
					</div>
				{/if}

				{#if mobility && logState === 'active'}
					{#if skipped}
						<p class="soon">{m.mobility_skipped()}</p>
						<button type="button" class="link-btn" onclick={() => training?.unskip(item)}>
							{m.mobility_unskip()}
						</button>
					{:else if roundsDone}
						<p class="soon">{m.mobility_item_done()}</p>
					{:else if card.unit === 'seconds'}
						{#if holding === null}
							<button
								type="button"
								class="log live"
								disabled={Boolean(training?.rest?.kind === 'hold')}
								onclick={() => training?.startHold(item)}
							>
								{m.mobility_start({ s: String(item.seconds_max ?? 0) })}
							</button>
						{/if}
					{:else}
						<button type="button" class="log live" onclick={() => training?.logMobility(item)}>
							{m.mobility_done_round({ n: String(logged.length + 1) })}
						</button>
					{/if}
				{:else if logState === 'active'}
					<button type="button" class="log live" onclick={logSet}>
						{card.isFinisher
							? m.card_log_round({ n: String(logged.length + 1) })
							: m.card_log_set({ n: String(logged.length + 1) })}
					</button>
				{:else if logState !== 'done' && (!card.isFinisher || logState !== 'none')}
					<button type="button" class="log" disabled aria-describedby="log-soon-{item.id}">
						{m.card_log_set({ n: String(logged.length + 1) })}
					</button>
					<p class="soon" id="log-soon-{item.id}">
						{logState === 'future'
							? m.card_log_future()
							: logState === 'ready'
								? m.card_log_start_first()
								: m.card_log_from_today()}
					</p>
				{/if}
			</div>
		</article>

		<!-- back -->
		<article class="face back" id={backId} inert={!flipped} aria-hidden={!flipped}>
			<div class="head">
				<span class="back-name">{item.name}</span>
				<span class="spacer"></span>
				<IconButton label={m.card_flip_back()} bind:ref={backButton} onclick={() => flip(false)}>
					<RotateCcw aria-hidden="true" />
				</IconButton>
				{#if !compact}
					<!-- TASK-026: ⓘ stays in its corner: a second click closes the details -->
					<IconButton
						label={m.card_info()}
						active
						aria-expanded={flipped}
						aria-controls={backId}
						onclick={() => flip(false)}
					>
						<Info aria-hidden="true" />
					</IconButton>
				{/if}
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
						{#if whyShown.busy}<p class="muted small" role="status">{m.card_why_loading()}</p>{/if}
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
	<SwapSheet
		bind:open={swapOpen}
		{planId}
		{item}
		{onswapped}
		{weekSessions}
		{sessionId}
		onskip={mobility && logState === 'active' && training ? () => training?.skip(item) : undefined}
	/>
{/if}

{#if card.loads.length && logState === 'active'}
	<Sheet bind:open={pickOpen} title={m.load_pick_title({ name: item.name })}>
		<p class="muted small pick-help">{m.load_pick_help()}</p>
		<div class="loads pick" role="group" aria-label={m.plan_loads()}>
			{#each card.loads as kg (kg)}
				<Chip onclick={() => pickLoad(kg)} label={`${kg} kg`}>{kg} kg</Chip>
			{/each}
		</div>
	</Sheet>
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
		position: relative;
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

	/* Only the visible face sets the card's height (TASK-026: on the PC too, so a card is its
	   normal size again once its details are closed); the hidden face is laid over it. */
	.face[inert] {
		position: absolute;
		inset: 0;
		overflow: hidden;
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

	/* a long pattern name ("Horizontal push") must not push the buttons out of a 264 px card;
	   TASK-016: it wraps onto a second line instead of being cut */
	.head .badge {
		min-width: 0;
		white-space: normal;
		overflow-wrap: break-word; /* at spaces; a word too long for the card gets a hyphen */
		hyphens: auto;
		line-height: 1.2;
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

	/* the spacer of the card's column: the set bars, lines and button sit at its bottom, so the
	   cards of a row (equal heights) line up */
	.log-area {
		margin-top: auto;
		display: flex;
		flex-direction: column;
		gap: inherit;
	}

	.rounds {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 10px;
	}

	.rounds-note {
		flex: 1;
		text-align: center;
		font-size: 14px;
		color: var(--text-2);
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
	}

	.log:disabled {
		opacity: 0.35;
	}

	.log.live:hover {
		background: var(--accent-hover);
	}

	.log.live:active {
		transform: scale(0.99);
	}

	.suggest {
		margin: 0;
		font-size: 13px;
		color: var(--accent);
		font-weight: 600;
	}

	.logged {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 2px;
		font-size: 13px;
		color: var(--text-2);
	}

	.logged li.pending {
		color: var(--muted);
	}

	/* TASK-017: a logged set line is a full-width, 44 px tap target */
	.set-line {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
		box-sizing: border-box;
		width: calc(100% + 2 * var(--space-2));
		min-height: 44px;
		padding: 0 var(--space-2);
		margin: 0 calc(-1 * var(--space-2));
		border: 0;
		border-radius: var(--radius-small);
		background: none;
		color: inherit;
		font: inherit;
		text-align: left;
		cursor: pointer;
		touch-action: manipulation;
	}

	.set-line:hover {
		background: var(--surface-2, rgba(127, 127, 127, 0.08));
	}

	.set-line:focus-visible {
		outline: 2px solid var(--accent);
		outline-offset: -2px;
	}

	.rest-chip {
		position: relative;
		background: none;
		font: inherit;
		cursor: pointer;
		min-height: 28px;
	}

	.rest-chip.inline {
		min-height: 32px;
		margin: -8px -6px -8px 0;
		padding: 0 6px;
		border: 1px dashed var(--border-strong);
		border-radius: var(--radius-small);
		color: var(--text-2);
		touch-action: manipulation;
	}

	.rest-chip.changed {
		color: var(--accent);
		border-color: var(--accent);
	}

	.rest-chip.changed::after {
		content: '';
		position: absolute;
		top: -3px;
		right: -3px;
		width: 7px;
		height: 7px;
		border-radius: 50%;
		background: var(--accent);
	}

	.pending-mark {
		margin-left: 6px;
		padding: 0 5px;
		border: 1px dashed var(--border-strong);
		border-radius: var(--radius-small);
		font-size: 11px;
	}

	/* rest timer on the card (mockup state 3) */
	.rest {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding: 6px 6px 6px 12px;
		border-radius: var(--radius-control);
		background: var(--surface-2);
		transition: background var(--dur-fast) var(--ease);
	}

	.rest.over {
		background: var(--accent-soft);
		outline: 1px solid var(--accent);
	}

	.rest-label {
		font-size: 12px;
		color: var(--muted);
		text-transform: uppercase;
		letter-spacing: 0.06em;
	}

	.rest-clock {
		flex: 1;
		font: 700 22px var(--font-display);
		font-variant-numeric: tabular-nums;
	}

	.rest-btn {
		min-height: var(--touch);
		padding: 0 10px;
		font-size: 13px;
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
