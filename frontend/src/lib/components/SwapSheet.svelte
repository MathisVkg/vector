<script lang="ts">
	import { errorMessage } from '../api/errors.js';
	// Swap an item for one of its other candidates (existing swap API), in a Sheet.
	import { ArrowUp, ArrowDown } from '@lucide/svelte';
	import { api } from '../api/client.js';
	import type { PlanItemRead, PlanRead, PlanSessionRead } from '../api/types.js';
	import { label } from '../i18n.js';
	import { m } from '../paraglide/messages.js';
	import { swapOptions, usedInWeek } from '../plans/view.js';
	import Button from './ui/Button.svelte';
	import Sheet from './ui/Sheet.svelte';

	let {
		open = $bindable(false),
		planId,
		item,
		onswapped,
		weekSessions = [],
		sessionId = null,
		onskip
	}: {
		open?: boolean;
		planId: number;
		item: PlanItemRead;
		onswapped?: (plan: PlanRead) => void;
		weekSessions?: PlanSessionRead[];
		sessionId?: number | null;
		/** TASK-021: mobility items only, while logging: skip it this session. */
		onskip?: () => void;
	} = $props();

	// TASK-017: an exercise already in the week may be chosen; its option says where.
	function usedText(exerciseId: string): string | null {
		const used = usedInWeek(exerciseId, weekSessions, sessionId, item.slot_id);
		if (used.here) return m.swap_used_here();
		if (used.days.length)
			return m.swap_used_on({ days: used.days.map((d) => label('weekday', d)).join(', ') });
		return null;
	}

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
			error = errorMessage(err);
		} finally {
			busy = false;
		}
	}
</script>

<Sheet bind:open title={m.swap_title({ name: item.name })}>
	{#if onskip}
		<Button
			onclick={() => {
				onskip?.();
				open = false;
			}}
		>
			{m.mobility_skip()}
		</Button>
	{/if}
	<p class="muted small">{m.swap_help()}</p>
	<!-- TASK-020 (0.5.2): the next block weeks reuse this slot's exercise -->
	<p class="muted small">{m.swap_block_keeps()}</p>
	{#if options.length === 0}
		<p class="muted">{m.swap_none()}</p>
	{/if}
	<ul class="options">
		{#each options as opt (opt.exerciseId)}
			<li>
				<div class="text">
					<strong>{opt.name}</strong>
					<span class="muted small">{m.plan_score({ score: opt.score.toFixed(2) })}</span>
					{#if usedText(opt.exerciseId)}
						<span class="used small">{usedText(opt.exerciseId)}</span>
					{/if}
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

	.used {
		color: var(--warning, var(--muted));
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
