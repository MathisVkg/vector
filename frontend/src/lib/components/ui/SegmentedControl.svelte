<script lang="ts" generics="T extends string">
	// One-of-n choice as a radio group (arrow keys move the selection).
	let {
		options,
		value = $bindable(),
		label,
		onchange,
		onblocked
	}: {
		/** TASK-022: `disabled` greys an option out (e.g. a length under the goal's minimum) */
		options: { value: T; label: string; disabled?: boolean }[];
		value: T;
		label: string;
		onchange?: (value: T) => void;
		/** TASK-022b: a dimmed option was tapped (the caller shows why) */
		onblocked?: (value: T) => void;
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
		let next = options[(index + dir + options.length) % options.length];
		for (let k = 2; next.disabled && k <= options.length; k++) {
			next = options[(index + dir * k + options.length * k) % options.length];
		}
		if (next.disabled) return;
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
			aria-disabled={opt.disabled ? 'true' : undefined}
			onclick={() => (opt.disabled ? onblocked?.(opt.value) : pick(opt.value))}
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
		min-width: 0;
		overflow-wrap: anywhere; /* a long setup name */
	}

	button[aria-disabled='true'] {
		opacity: 0.4;
		cursor: not-allowed;
	}

	button:hover:not(.on):not([aria-disabled='true']) {
		color: var(--text);
	}

	.on {
		background: var(--accent);
		color: var(--on-accent);
		font-weight: 700;
	}
</style>
