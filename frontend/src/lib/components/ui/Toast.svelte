<script lang="ts">
	// Short confirmation at the bottom of the screen (above the tab bar). Closes itself.
	import { onDestroy } from 'svelte';
	import type { Snippet } from 'svelte';

	let {
		message = $bindable(null),
		duration = 4000,
		action
	}: { message?: string | null; duration?: number; action?: Snippet } = $props();

	let timer: ReturnType<typeof setTimeout> | undefined;

	$effect(() => {
		if (message) {
			clearTimeout(timer);
			timer = setTimeout(() => (message = null), duration);
		}
	});

	onDestroy(() => clearTimeout(timer));
</script>

<div class="toast-region" role="status" aria-live="polite">
	{#if message}
		<div class="toast">
			<span>{message}</span>
			{#if action}{@render action()}{/if}
		</div>
	{/if}
</div>

<style>
	.toast-region {
		position: fixed;
		left: 0;
		right: 0;
		bottom: calc(var(--tabbar-offset, 0px) + var(--restbar-lift, 0px) + var(--space-4));
		display: flex;
		justify-content: center;
		pointer-events: none;
		z-index: 60;
	}

	.toast {
		pointer-events: auto;
		max-width: min(32rem, calc(100% - 2 * var(--space-4)));
		padding: 12px 14px;
		border-radius: var(--radius-control);
		background: var(--inverse-bg);
		color: var(--inverse-text);
		display: flex;
		align-items: center;
		gap: var(--space-3);
		font-size: 14px;
		animation: rise var(--dur) var(--ease);
	}

	@keyframes rise {
		from {
			opacity: 0;
			transform: translateY(8px);
		}
	}
</style>
