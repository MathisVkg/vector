<script lang="ts">
	// Finish the session: sets done / prescribed, time, effort 1–10, "Anything hurt?" (only with
	// health consent), a note. Unlogged sets ask for confirmation first.
	import { m } from '../../paraglide/messages.js';
	import type { Summary } from '../../training/logic.js';
	import type { Feeling } from '../../api/types.js';
	import Button from '../ui/Button.svelte';
	import Chip from '../ui/Chip.svelte';
	import Sheet from '../ui/Sheet.svelte';

	let {
		open = $bindable(false),
		summary,
		consent,
		busy = false,
		mobility = false,
		onfinish
	}: {
		open?: boolean;
		summary: Summary;
		consent: boolean;
		busy?: boolean;
		/** TASK-021: a rest-day mobility session: an optional Looser / Same / Tighter, no effort */
		mobility?: boolean;
		onfinish: (body: {
			effort: number | null;
			note: string | null;
			pain: string[];
			feeling?: Feeling | null;
		}) => void;
	} = $props();

	let feeling = $state<Feeling | null>(null);

	let effort = $state<number | null>(null);
	let note = $state('');
	let pain = $state<string[]>([]);
	let confirming = $state(false);

	$effect(() => {
		if (open) confirming = false;
	});

	function togglePain(id: string) {
		pain = pain.includes(id) ? pain.filter((p) => p !== id) : [...pain, id];
	}

	function finish() {
		if (summary.unlogged > 0 && !confirming) {
			confirming = true;
			return;
		}
		if (mobility) {
			onfinish({ effort: null, note: note.trim() || null, pain: [], feeling });
			return;
		}
		onfinish({ effort, note: note.trim() || null, pain: consent ? pain : [] });
	}
</script>

<Sheet bind:open title={m.finish_title()}>
	<div class="finish">
		<div class="numbers">
			<div>
				<b>{summary.done}</b><span>/ {summary.prescribed}</span>
				<small>{m.finish_sets()}</small>
			</div>
			<div><b>{summary.minutes}</b><span>min</span><small>{m.finish_time()}</small></div>
		</div>

		{#if mobility}
			<fieldset>
				<legend>{m.mobility_feeling_title()}</legend>
				<div class="effort" role="group" aria-label={m.mobility_feeling_title()}>
					{#each ['looser', 'same', 'tighter'] as const as f (f)}
						<Chip
							shape="pill"
							selected={feeling === f}
							onclick={() => (feeling = feeling === f ? null : f)}
						>
							{f === 'looser'
								? m.mobility_feeling_looser()
								: f === 'same'
									? m.mobility_feeling_same()
									: m.mobility_feeling_tighter()}
						</Chip>
					{/each}
				</div>
				<small class="muted">{m.mobility_feeling_help()}</small>
			</fieldset>
		{:else}
			<fieldset>
				<legend>{m.finish_effort()}</legend>
				<div class="effort" role="group" aria-label={m.finish_effort()}>
					{#each Array.from({ length: 10 }, (_, i) => i + 1) as n (n)}
						<Chip selected={effort === n} onclick={() => (effort = effort === n ? null : n)}>
							{n}
						</Chip>
					{/each}
				</div>
				<small class="muted">{m.finish_effort_help()}</small>
			</fieldset>

			<fieldset>
				<legend>{m.finish_pain()}</legend>
				{#if consent}
					{#if summary.exercises.length}
						<div class="pain" role="group" aria-label={m.finish_pain()}>
							{#each summary.exercises as ex (ex.id)}
								<Chip
									shape="pill"
									selected={pain.includes(ex.id)}
									onclick={() => togglePain(ex.id)}
								>
									{ex.name}
								</Chip>
							{/each}
						</div>
						<small class="muted">{m.finish_pain_help()}</small>
					{:else}
						<small class="muted">{m.finish_no_sets()}</small>
					{/if}
				{:else}
					<small class="muted">{m.finish_pain_consent()}</small>
				{/if}
			</fieldset>
		{/if}

		<label class="note">
			<span>{m.finish_note()}</span>
			<textarea rows="2" maxlength="500" bind:value={note}></textarea>
		</label>

		{#if confirming}
			<p class="confirm" role="alert">
				{summary.unlogged === 1
					? m.finish_unlogged_one()
					: m.finish_unlogged({ n: String(summary.unlogged) })}
			</p>
		{/if}
	</div>
	{#snippet footer()}
		<Button variant="primary" block disabled={busy} onclick={finish}>
			{confirming ? m.finish_anyway() : m.finish_submit()}
		</Button>
	{/snippet}
</Sheet>

<style>
	.finish {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.numbers {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: var(--space-3);
	}

	.numbers div {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 4px;
		padding: var(--space-3);
		border-radius: var(--radius-control);
		background: var(--surface-2);
	}

	.numbers b {
		font: 700 28px var(--font-display);
	}

	.numbers small {
		flex-basis: 100%;
		color: var(--muted);
	}

	fieldset {
		border: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	legend {
		font-weight: 600;
		font-size: 0.85rem;
		color: var(--text-2);
		margin-bottom: var(--space-2);
	}

	.effort,
	.pain {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}

	.note {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.confirm {
		margin: 0;
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-control);
		background: var(--warn-soft);
		color: var(--text);
	}
</style>
