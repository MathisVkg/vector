<script lang="ts">
	// Surface card. `highlight` gives it the accent border (e.g. today's session).
	import type { Snippet } from 'svelte';

	let {
		as = 'section',
		highlight = false,
		compact = false,
		class: className = '',
		children,
		...rest
	}: {
		as?: 'section' | 'article' | 'div' | 'li';
		highlight?: boolean;
		compact?: boolean;
		class?: string;
		children: Snippet;
		[key: string]: unknown;
	} = $props();
</script>

<svelte:element this={as} class="ui-card {className}" class:highlight class:compact {...rest}>
	{@render children()}
</svelte:element>

<style>
	.ui-card {
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: var(--radius-card);
		padding: var(--space-4) 18px;
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.compact {
		border-radius: 16px;
		padding: 14px;
		gap: 10px;
	}

	.highlight {
		border-color: var(--accent);
	}
</style>
