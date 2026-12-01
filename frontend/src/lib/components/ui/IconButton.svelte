<script lang="ts">
	// 44 × 44 icon-only button. `label` is required: it is the accessible name.
	import type { Snippet } from 'svelte';
	import type { HTMLButtonAttributes } from 'svelte/elements';

	let {
		label,
		children,
		active = false,
		ref = $bindable(),
		...rest
	}: {
		label: string;
		children: Snippet;
		active?: boolean;
		ref?: HTMLButtonElement;
	} & HTMLButtonAttributes = $props();
</script>

<button
	bind:this={ref}
	type="button"
	class="icon-btn"
	class:active
	aria-label={label}
	title={label}
	{...rest}
>
	{@render children()}
</button>

<style>
	.icon-btn {
		flex: none;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: var(--touch);
		height: var(--touch);
		min-height: var(--touch);
		padding: 0;
		border-radius: 10px;
		border: 1px solid var(--border-strong);
		background: transparent;
		color: var(--text-2);
		cursor: pointer;
	}

	.icon-btn:hover:not(:disabled) {
		color: var(--text);
		border-color: var(--text-2);
	}

	.active {
		border-color: var(--accent);
		color: var(--accent);
	}

	.icon-btn :global(svg) {
		width: 18px;
		height: 18px;
	}
</style>
