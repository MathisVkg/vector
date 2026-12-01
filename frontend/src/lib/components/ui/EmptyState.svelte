<script lang="ts">
	import type { Snippet } from 'svelte';

	let {
		title,
		text,
		icon,
		action
	}: { title: string; text?: string; icon?: Snippet; action?: Snippet } = $props();
</script>

<div class="empty">
	{#if icon}<div class="icon" aria-hidden="true">{@render icon()}</div>{/if}
	<h2>{title}</h2>
	{#if text}<p>{text}</p>{/if}
	{#if action}<div class="action">{@render action()}</div>{/if}
</div>

<style>
	.empty {
		display: flex;
		flex-direction: column;
		align-items: center;
		text-align: center;
		gap: var(--space-2);
		padding: var(--space-6) var(--space-4);
		border: 1px dashed var(--border-strong);
		border-radius: var(--radius-card);
	}

	.icon {
		color: var(--accent);
	}

	.icon :global(svg) {
		width: 32px;
		height: 32px;
	}

	h2 {
		margin: 0;
		font-size: 1.4rem;
	}

	p {
		margin: 0;
		color: var(--muted);
		max-width: 28rem;
	}

	.action {
		margin-top: var(--space-3);
	}
</style>
