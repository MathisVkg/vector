<script lang="ts">
	// − value + with 44 px buttons (the set editor of TASK-010 will use it).
	import { Minus, Plus } from '@lucide/svelte';

	let {
		value = $bindable(0),
		min = 0,
		max = 999,
		step = 1,
		label,
		unit = ''
	}: {
		value?: number;
		min?: number;
		max?: number;
		step?: number;
		label: string;
		unit?: string;
	} = $props();

	const set = (v: number) => (value = Math.min(max, Math.max(min, Math.round(v * 100) / 100)));
</script>

<div class="stepper" role="group" aria-label={label}>
	<button
		type="button"
		aria-label="−{step} {label}"
		disabled={value <= min}
		onclick={() => set(value - step)}
	>
		<Minus aria-hidden="true" />
	</button>
	<output aria-live="polite">{value}{unit ? ` ${unit}` : ''}</output>
	<button
		type="button"
		aria-label="+{step} {label}"
		disabled={value >= max}
		onclick={() => set(value + step)}
	>
		<Plus aria-hidden="true" />
	</button>
</div>

<style>
	.stepper {
		display: flex;
		align-items: center;
		gap: 10px;
	}

	button {
		width: var(--touch);
		height: var(--touch);
		padding: 0;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border-radius: 10px;
	}

	output {
		flex: 1;
		text-align: center;
		font: 700 32px var(--font-display);
	}
</style>
