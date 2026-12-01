<script lang="ts" generics="T extends string">
	// One-of-n choice as a radio group (arrow keys move the selection).
	let {
		options,
		value = $bindable(),
		label,
		onchange
	}: {
		options: { value: T; label: string }[];
		value: T;
		label: string;
		onchange?: (value: T) => void;
	} = $props();

	function pick(v: T) {
		value = v;
		onchange?.(v);
	}

	function key(event: KeyboardEvent, index: number) {
		const dir =
			event.key === 'ArrowRight' || event.key === 'ArrowDown'
				? 1
				: event.key === 'ArrowLeft' || event.key === 'ArrowUp'
					? -1
					: 0;
		if (!dir) return;
		event.preventDefault();
		const next = options[(index + dir + options.length) % options.length];
		pick(next.value);
		const group = (event.currentTarget as HTMLElement).parentElement;
		(group?.querySelector(`[data-value="${next.value}"]`) as HTMLElement | null)?.focus();
	}
</script>

<div class="seg" role="radiogroup" aria-label={label} style="--n: {options.length}">
	{#each options as opt, i (opt.value)}
		<button
			type="button"
			role="radio"
			aria-checked={value === opt.value}
			tabindex={value === opt.value ? 0 : -1}
			data-value={opt.value}
			class:on={value === opt.value}
			onclick={() => pick(opt.value)}
			onkeydown={(e) => key(e, i)}
		>
			{opt.label}
		</button>
	{/each}
</div>

<style>
	.seg {
		display: grid;
		grid-template-columns: repeat(var(--n), minmax(0, 1fr));
		gap: 4px;
		padding: 4px;
		border-radius: 10px;
		background: var(--surface-sunken);
	}

	button {
		min-height: 40px;
		padding: 0 var(--space-2);
		border: none;
		border-radius: var(--radius-chip);
		background: transparent;
		color: var(--muted);
		font: 500 13px var(--font);
	}

	button:hover:not(.on) {
		color: var(--text);
	}

	.on {
		background: var(--accent);
		color: var(--on-accent);
		font-weight: 700;
	}
</style>
