<script lang="ts">
	// One segment per set; `done` segments are filled (logging comes in TASK-010).
	let { total, done = 0, label }: { total: number; done?: number; label: string } = $props();
</script>

{#if total > 0}
	<div class="setbar" role="img" aria-label={label}>
		{#each Array.from({ length: total }, (_, i) => i) as i (i)}
			<span class:done={i < done}></span>
		{/each}
	</div>
{/if}

<style>
	.setbar {
		display: flex;
		gap: 5px;
		flex: 1;
	}

	span {
		flex: 1;
		height: 8px;
		border-radius: 4px;
		background: var(--surface-raised);
	}

	.done {
		background: var(--accent);
	}
</style>
