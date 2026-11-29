<script lang="ts">
	// Joint stress 0–3 as a small bar of three segments.
	let { value, max = 3, label }: { value: number; max?: number; label: string } = $props();
	const level = $derived(value >= 3 ? 'high' : value === 2 ? 'mid' : 'low');
</script>

<span class="bar" role="img" aria-label="{label}: {value} / {max}" title="{value} / {max}">
	{#each Array.from({ length: max }, (_, i) => i) as i (i)}
		<span class="seg {level}" class:on={i < value}></span>
	{/each}
</span>
<span class="value">{value}</span>

<style>
	.bar {
		display: inline-flex;
		gap: 3px;
		vertical-align: middle;
	}

	.seg {
		width: 1.4rem;
		height: 0.6rem;
		border-radius: 2px;
		background: var(--surface-2);
		border: 1px solid var(--border);
	}

	.seg.on.low {
		background: var(--ok);
		border-color: var(--ok);
	}

	.seg.on.mid {
		background: var(--warn);
		border-color: var(--warn);
	}

	.seg.on.high {
		background: var(--danger);
		border-color: var(--danger);
	}

	.value {
		margin-left: 0.4rem;
		font-variant-numeric: tabular-nums;
		color: var(--muted);
	}
</style>
