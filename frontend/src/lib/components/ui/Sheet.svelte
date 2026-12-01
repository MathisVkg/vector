<script lang="ts">
	// Bottom sheet on phone, centred dialog on desktop. Built on <dialog showModal()>: the page
	// behind is inert, focus stays inside, Esc closes. Focus returns to the opener on close.
	import { X } from '@lucide/svelte';
	import type { Snippet } from 'svelte';

	let {
		open = $bindable(false),
		title,
		children,
		footer
	}: { open?: boolean; title: string; children: Snippet; footer?: Snippet } = $props();

	let dialog: HTMLDialogElement | undefined = $state();
	let opener: Element | null = null;

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) {
			opener = document.activeElement;
			dialog.showModal();
		} else if (!open && dialog.open) {
			dialog.close();
		}
	});

	function onclose() {
		open = false;
		if (opener instanceof HTMLElement) opener.focus();
	}

	function backdrop(event: MouseEvent) {
		if (event.target === dialog) open = false; // click on the backdrop
	}
</script>

<dialog bind:this={dialog} class="sheet" aria-label={title} {onclose} onclick={backdrop}>
	<div class="inner">
		<header>
			<h2>{title}</h2>
			<button type="button" class="close" aria-label="Close" onclick={() => (open = false)}>
				<X aria-hidden="true" />
			</button>
		</header>
		<div class="body">{@render children()}</div>
		{#if footer}<footer>{@render footer()}</footer>{/if}
	</div>
</dialog>

<style>
	.sheet {
		padding: 0;
		border: 1px solid var(--border);
		border-radius: var(--radius-card);
		background: var(--surface);
		color: var(--text);
		width: min(34rem, calc(100% - 2 * var(--space-4)));
		max-height: min(85vh, 48rem);
	}

	.sheet::backdrop {
		background: var(--scrim);
	}

	.sheet[open] {
		animation: pop var(--dur) var(--ease);
	}

	.inner {
		display: flex;
		flex-direction: column;
		max-height: inherit;
	}

	header {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
		padding: var(--space-4) var(--space-4) var(--space-2) 18px;
	}

	header h2 {
		margin: 0;
		font-size: 1.15rem;
	}

	.close {
		width: var(--touch);
		padding: 0;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border-color: transparent;
	}

	.body {
		padding: var(--space-2) 18px var(--space-4);
		overflow-y: auto;
	}

	footer {
		padding: var(--space-3) 18px var(--space-4);
		border-top: 1px solid var(--border-subtle);
		display: flex;
		gap: var(--space-2);
		justify-content: flex-end;
	}

	@media (max-width: 799px) {
		.sheet {
			width: 100%;
			max-width: 100%;
			margin: auto 0 0;
			border-radius: var(--radius-card) var(--radius-card) 0 0;
			border-bottom: none;
			max-height: 88vh;
			padding-bottom: env(safe-area-inset-bottom);
		}

		.sheet[open] {
			animation: slide var(--dur) var(--ease);
		}
	}

	@keyframes pop {
		from {
			opacity: 0;
			transform: scale(0.98);
		}
	}

	@keyframes slide {
		from {
			transform: translateY(24px);
			opacity: 0;
		}
	}
</style>
