<script lang="ts">
	// One segment per set; `done` segments are filled. With `onsegment`, a filled segment is a
	// button (tap to fix that set). `pending` marks sets still waiting for the server.
	let {
		total,
		done = 0,
		pending = [],
		label,
		segmentLabel,
		onsegment
	}: {
		total: number;
		done?: number;
		pending?: number[]; // 0-based indices
		label: string;
		segmentLabel?: (i: number) => string;
		onsegment?: (i: number) => void;
	} = $props();

	const count = $derived(Math.max(total, done)); // extra sets add segments
</script>

{#if count > 0}
	{#if onsegment}
		<div class="setbar" role="group" aria-label={label}>
			{#each Array.from({ length: count }, (_, i) => i) as i (i)}
				{#if i < done}
					<button
						type="button"
						class="seg done"
						class:pending={pending.includes(i)}
						class:extra={i >= total}
						aria-label={segmentLabel?.(i) ?? String(i + 1)}
						onclick={() => onsegment(i)}
					></button>
				{:else}
					<span class="seg" aria-hidden="true"></span>
				{/if}
			{/each}
		</div>
	{:else}
		<div class="setbar" role="img" aria-label={label}>
			{#each Array.from({ length: count }, (_, i) => i) as i (i)}
				<span class="seg" class:done={i < done} class:pending={pending.includes(i)}></span>
			{/each}
		</div>
	{/if}
{/if}

<style>
	.setbar {
		display: flex;
		gap: 5px;
		flex: 1;
		align-items: center;
	}

	.seg {
		flex: 1;
		height: 8px;
		border-radius: 4px;
		background: var(--surface-raised);
		border: none;
		padding: 0;
		min-height: 0;
	}

	button.seg {
		position: relative;
		cursor: pointer;
	}

	/* 44 px touch target around the thin bar */
	button.seg::after {
		content: '';
		position: absolute;
		inset: -18px 0;
	}

	.done {
		background: var(--accent);
	}

	.extra {
		background: var(--accent-hover);
	}

	/* waiting for the server: striped */
	.pending {
		background: repeating-linear-gradient(
			-45deg,
			var(--accent) 0 4px,
			var(--surface-raised) 4px 8px
		);
	}
</style>
