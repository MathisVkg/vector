<script lang="ts">
	// Button or link styled as a button. variant: primary | secondary | ghost | danger.
	import type { Snippet } from 'svelte';
	import type { HTMLButtonAttributes } from 'svelte/elements';

	type Variant = 'primary' | 'secondary' | 'ghost' | 'danger';
	let {
		variant = 'secondary',
		href,
		download,
		block = false,
		type = 'button',
		children,
		...rest
	}: {
		variant?: Variant;
		href?: string;
		/** a file link (TASK-023: Download my data); SvelteKit leaves it to the browser */
		download?: boolean | string;
		block?: boolean;
		children: Snippet;
	} & HTMLButtonAttributes = $props();
</script>

{#if href}
	<!-- callers pass an href already built with resolve() -->
	<!-- eslint-disable svelte/no-navigation-without-resolve -->
	<a
		class="btn {variant}"
		class:block
		{href}
		download={download === true ? '' : download || undefined}
	>
		{@render children()}
	</a>
	<!-- eslint-enable svelte/no-navigation-without-resolve -->
{:else}
	<button class="btn {variant}" class:block {type} {...rest}>{@render children()}</button>
{/if}

<style>
	.btn {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-2);
		min-height: var(--touch);
		padding: 0 var(--space-4);
		border-radius: var(--radius-control);
		border: 1px solid var(--border-strong);
		background: transparent;
		color: var(--text);
		font: 500 15px var(--font);
		text-decoration: none;
		cursor: pointer;
		white-space: nowrap;
		transition:
			background var(--dur-fast) var(--ease),
			border-color var(--dur-fast) var(--ease);
	}

	.btn :global(svg) {
		width: 16px;
		height: 16px;
		flex: none;
	}

	.btn:hover:not(:disabled) {
		border-color: var(--text-2);
		color: var(--text);
	}

	.primary {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--on-accent);
		font-weight: 700;
	}

	.primary:hover:not(:disabled) {
		background: var(--accent-hover);
		border-color: var(--accent-hover);
		color: var(--on-accent);
	}

	.ghost {
		border-color: transparent;
	}

	.danger {
		border-color: var(--danger-border);
		color: var(--danger);
	}

	.block {
		display: flex;
		width: 100%;
	}

	.btn:disabled {
		opacity: 0.45;
		cursor: not-allowed;
	}
</style>
