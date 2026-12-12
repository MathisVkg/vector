<script lang="ts">
	// Bottom sheet on phone, centred dialog on desktop. Built on <dialog showModal()>: the page
	// behind is inert, focus stays inside, Esc closes. Focus returns to the opener on close.
	import { X } from '@lucide/svelte';
	import type { Snippet } from 'svelte';
	import { m } from '#lib/paraglide/messages.js';

	let {
		open = $bindable(false),
		title,
		children,
		footer,
		wide = false,
		plan = false
	}: {
		open?: boolean;
		title: string;
		children: Snippet;
		footer?: Snippet;
		/** TASK-015: a wide dialog on desktop (from 1000 px), e.g. the two-column Plan sheet */
		wide?: boolean;
		/** TASK-022: the Plan sheet – a fixed size from 800 px (980 × up to 800 px), a full-height
		 *  bottom sheet below; the content lays itself out (no padding, no scrolling here) */
		plan?: boolean;
	} = $props();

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

<dialog
	bind:this={dialog}
	class="sheet"
	class:wide
	class:plan
	aria-label={title}
	{onclose}
	onclick={backdrop}
>
	<div class="inner">
		<header>
			<h2>{title}</h2>
			<button
				type="button"
				class="close"
				aria-label={m.common_close()}
				onclick={() => (open = false)}
			>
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

	/* TASK-022: the Plan sheet's inner padding (the PlanSheet uses --sheet-pad too) */
	.sheet.plan {
		--sheet-pad: 18px;
	}

	.sheet.plan .inner {
		height: 100%;
	}

	.sheet.plan header {
		padding: var(--space-4) var(--space-3) var(--space-2) var(--sheet-pad);
	}

	.sheet.plan .body {
		flex: 1;
		min-height: 0;
		padding: 0;
		overflow: hidden;
		display: flex;
		flex-direction: column;
	}

	@media (min-width: 800px) {
		/* TASK-022 fixes: about 1120 × up to 90vh (max 920 px), 30 px inside */
		.sheet.plan {
			--sheet-pad: 30px;
			width: min(1120px, calc(100% - 2 * var(--space-6)));
			height: min(920px, 90vh);
			max-height: none;
		}

		.sheet.plan header {
			padding: 26px 20px 10px var(--sheet-pad);
		}
	}

	@media (min-width: 1000px) {
		.sheet.wide {
			width: min(68rem, calc(100% - 2 * var(--space-6)));
			max-height: min(94vh, 64rem);
		}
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

		.sheet.plan {
			height: calc(100dvh - var(--space-3));
			max-height: none;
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
