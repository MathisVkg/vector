<script lang="ts">
	// Swap an item for one of its other candidates (existing swap API), in a Sheet.
	import { ArrowUp, ArrowDown } from '@lucide/svelte';
	import { ApiError, api } from '../api/client.js';
	import type { PlanItemRead, PlanRead } from '../api/types.js';
	import { label } from '../i18n.js';
	import { m } from '../paraglide/messages.js';
	import { swapOptions } from '../plans/view.js';
	import Button from './ui/Button.svelte';
	import Sheet from './ui/Sheet.svelte';

	let {
		open = $bindable(false),
		planId,
		item,
		onswapped
	}: {
		open?: boolean;
		planId: number;
		item: PlanItemRead;
		onswapped?: (plan: PlanRead) => void;
	} = $props();

	let busy = $state(false);
	let error = $state<string | null>(null);
	const options = $derived(swapOptions(item));

	async function use(exerciseId: string) {
		busy = true;
		error = null;
		try {
			const plan = await api.swapItem(planId, item.id, exerciseId);
			open = false;
			onswapped?.(plan);
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		} finally {
			busy = false;
		}
	}
</script>

<Sheet bind:open title={m.swap_title({ name: item.name })}>
	<p class="muted small">{m.swap_help()}</p>
	{#if options.length === 0}
		<p class="muted">{m.swap_none()}</p>
	{/if}
	<ul class="options">
		{#each options as opt (opt.exerciseId)}
			<li>
				<div class="text">
					<strong>{opt.name}</strong>
					<span class="muted small">{m.plan_score({ score: opt.score.toFixed(2) })}</span>
					<div class="why">
						{#each opt.why as w (w.part)}
							<span class="part" class:up={w.better}>
								{#if w.better}<ArrowUp aria-hidden="true" />{:else}<ArrowDown
										aria-hidden="true"
									/>{/if}
								{label('plan_part', w.part)}
							</span>
						{/each}
						{#if !opt.why.length}<span class="muted small">{m.plan_swap_same()}</span>{/if}
					</div>
				</div>
				<Button variant="primary" disabled={busy} onclick={() => use(opt.exerciseId)}>
					{m.plan_swap_use()}
				</Button>
			</li>
		{/each}
	</ul>
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
</Sheet>

<style>
	.options {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	li {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
		padding: var(--space-3) 0;
		border-top: 1px solid var(--border-subtle);
	}

	.text {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}

	.why {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
		margin-top: 4px;
	}

	.part {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		padding: 2px 8px;
		border-radius: var(--radius-small);
		border: 1px solid var(--border-strong);
		color: var(--muted);
		font-size: 12px;
	}

	.part.up {
		color: var(--accent);
		border-color: var(--accent);
	}

	.part :global(svg) {
		width: 12px;
		height: 12px;
	}
</style>
