<script lang="ts">
	// Chip: a selectable button when `onclick` is given (aria-pressed), else a static label.
	// shape "pill" for filter chips, "tag" (8 px radius) for load chips.
	import type { Snippet } from 'svelte';

	let {
		selected = false,
		shape = 'tag',
		outline = false,
		onclick,
		label,
		children
	}: {
		selected?: boolean;
		shape?: 'tag' | 'pill';
		outline?: boolean;
		onclick?: () => void;
		label?: string;
		children: Snippet;
	} = $props();
</script>

{#if onclick}
	<button
		type="button"
		class="chip {shape}"
		class:selected
		class:outline
		aria-pressed={selected}
		aria-label={label}
		{onclick}
	>
		{@render children()}
	</button>
{:else}
	<span class="chip {shape}" class:selected class:outline>{@render children()}</span>
{/if}

<style>
	.chip {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		padding: 5px 10px;
		border-radius: var(--radius-chip);
		background: var(--surface-2);
		border: 1px solid transparent;
		color: var(--text);
		font: 500 13px var(--font);
		white-space: nowrap;
		min-height: 0;
	}

	button.chip {
		cursor: pointer;
		/* keep the visual size small but the touch target 44 px tall */
		position: relative;
	}

	button.chip::after {
		content: '';
		position: absolute;
		inset: -8px -2px;
	}

	.pill {
		border-radius: var(--radius-pill);
		padding: 8px 12px;
		background: transparent;
		border-color: var(--border-strong);
	}

	.outline {
		background: transparent;
		border-color: var(--border-strong);
		color: var(--text-2);
	}

	.selected {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--on-accent);
		font-weight: 700;
	}

	.chip :global(svg) {
		width: 14px;
		height: 14px;
	}
</style>
