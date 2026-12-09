<script lang="ts">
	// TASK-017: "Replace this week's active plan?" (the old one keeps its logs).
	import { m } from '../../paraglide/messages.js';
	import type { Activation } from '../../plans/activate.svelte.js';
	import Button from '../ui/Button.svelte';
	import Sheet from '../ui/Sheet.svelte';

	let { activation }: { activation: Activation } = $props();
</script>

<Sheet
	bind:open={() => activation.pending !== null, (v) => !v && activation.cancel()}
	title={m.plan_replace_title()}
>
	<p>{m.plan_replace_text()}</p>
	{#snippet footer()}
		<div class="actions">
			<Button onclick={() => activation.cancel()}>{m.common_cancel()}</Button>
			<Button variant="primary" disabled={activation.busy} onclick={() => activation.replace()}>
				{m.plan_replace_confirm()}
			</Button>
		</div>
	{/snippet}
</Sheet>

<style>
	.actions {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
	}
</style>
