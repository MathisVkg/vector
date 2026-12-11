<script lang="ts">
	// Small sticky bar while a session is in progress: the rest countdown (−15 s, +15 s, Skip)
	// and "Finish session". Sits above the phone tab bar. TASK-017: the rest comes from the
	// app-wide store; at 00:00 it says "Rest done" for about 3 s, then the bar shows the sets.
	import { m } from '../../paraglide/messages.js';
	import type { Training } from '../../training/controller.svelte.js';
	import { formatClock } from '../../training/logic.js';

	let { training, onfinish }: { training: Training; onfinish: () => void } = $props();

	const left = $derived(training.rest && !training.restDone ? training.restLeft : null);
	// TASK-021: a mobility hold runs on the same timer; the bar says "Hold" and offers Stop only
	const hold = $derived(training.rest?.kind === 'hold');

	// While the bar is shown, toasts (undo) sit above it and the page gets room at the bottom.
	$effect(() => {
		const root = document.documentElement;
		root.style.setProperty('--restbar-lift', '68px');
		return () => root.style.removeProperty('--restbar-lift');
	});
</script>

<div class="restbar" class:over={training.restDone} role="region" aria-label={m.session_bar()}>
	{#if training.restDone}
		<span class="label">{m.card_rest()}</span>
		<span class="clock" role="status">{m.rest_done()}</span>
	{:else if left !== null && hold}
		<span class="label">
			{training.switchSides ? m.mobility_switch_sides() : m.mobility_hold()}
		</span>
		<span class="clock" role="timer">{formatClock(left)}</span>
		<button type="button" onclick={() => training.stopHold()}>{m.mobility_stop()}</button>
	{:else if left !== null}
		<span class="label">{m.card_rest()}</span>
		<span class="clock" role="timer">{formatClock(left)}</span>
		<button type="button" aria-label={m.rest_less()} onclick={() => training.moreRest(-15)}>
			−15 s
		</button>
		<button type="button" aria-label={m.rest_more()} onclick={() => training.moreRest(15)}>
			+15 s
		</button>
		<button type="button" onclick={() => training.skipRest()}>{m.card_rest_skip()}</button>
	{:else}
		<span class="label">{m.session_in_progress()}</span>
		<span class="clock done">
			{training.sets.length}
			{training.sets.length === 1 ? m.session_set_one() : m.session_sets()}
			{#if training.pendingCount}
				· <span class="pending">{m.session_pending({ n: String(training.pendingCount) })}</span>
			{/if}
		</span>
	{/if}
	<button type="button" class="finish" onclick={onfinish} aria-label={m.session_finish()}>
		{m.session_finish_short()}
	</button>
</div>

<style>
	.restbar {
		position: fixed;
		left: 50%;
		transform: translateX(-50%);
		bottom: calc(var(--tabbar-offset, 0px) + var(--space-3));
		z-index: 30;
		width: min(560px, calc(100% - 24px));
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding: 6px 6px 6px 14px;
		border-radius: 14px;
		background: var(--surface-raised);
		border: 1px solid var(--border-strong);
		box-shadow: 0 8px 24px rgb(0 0 0 / 0.4);
		transition: background var(--dur-fast) var(--ease);
	}

	.restbar.over {
		/* the soft accent is translucent: lay it over the opaque surface */
		background: linear-gradient(var(--accent-soft), var(--accent-soft)), var(--surface-raised);
		border-color: var(--accent);
	}

	.label {
		font-size: 11px;
		text-transform: uppercase;
		letter-spacing: 0.06em;
		color: var(--muted);
	}

	.clock {
		flex: 1;
		min-width: 0;
		white-space: nowrap;
		font: 700 20px var(--font-display);
		font-variant-numeric: tabular-nums;
	}

	.clock.done {
		font: 500 14px var(--font);
		color: var(--text-2);
	}

	.pending {
		color: var(--warn);
	}

	button {
		min-height: var(--touch);
		padding: 0 10px;
		font-size: 14px;
		white-space: nowrap;
		flex: none;
	}

	/* phones: the clock keeps its width; the region and the timer are labelled anyway */
	@media (max-width: 420px) {
		.restbar {
			gap: 6px;
			padding-left: 12px;
		}

		.label {
			display: none;
		}

		.clock {
			flex: 1 0 auto;
		}

		button {
			padding: 0 8px;
		}
	}

	.finish {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--on-accent);
		font-weight: 700;
	}
</style>
