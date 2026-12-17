<script lang="ts">
	import { stateTone } from '../../plans/view.js';
	// Plan header (PlanWeek): status badge, mode · level · rules, "Week of …", actions; then the
	// break / deload notice and the plan's warnings.
	import { CircleAlert } from '@lucide/svelte';
	import type { Snippet } from 'svelte';
	import type { PlanRead } from '../../api/types.js';
	import {
		goalOrModeLabel,
		label,
		levelLabel,
		message,
		muscleLabel,
		planGoalId,
		warningText
	} from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import { breakSourceMessage, modifierMessage } from '../../plans/modifier.js';
	import { isTestPlan, strategyLine } from '../../plans/strategy.js';
	import { rulesChanged } from '../../plans/rules-line.js';
	import { dayMonth } from '../../plans/view.js';
	import Badge from '../ui/Badge.svelte';

	let { plan, actions }: { plan: PlanRead; actions?: Snippet } = $props();

	const weekTitle = (iso: string) => m.plan_week_of({ date: dayMonth(iso) });

	const modifier = $derived(modifierMessage(plan.modifier));
	// TASK-016 (§9): what the break notice was decided from (logs, the sheet, nothing known)
	const source = $derived(
		plan.modifier?.kind === 'return_from_break'
			? breakSourceMessage(plan.inputs.break_source)
			: null
	);
	// rules 0.4.1: a lighter week's volume / focus warnings are kept but not shown
	const shownWarnings = $derived(plan.warnings.filter((w) => !w.suppressed));
	// TASK-012: strategist plans show their focus
	const focus = $derived(strategyLine(plan.inputs.strategy as Parameters<typeof strategyLine>[0]));

	const tone = $derived(stateTone(plan.state ?? plan.status));
</script>

<div class="page-head">
	<div class="title">
		<div class="row">
			<Badge {tone}>{label('plan_state', plan.state ?? plan.status)}</Badge>
			{#if isTestPlan(plan)}<Badge tone="warn">{m.plan_test_badge()}</Badge>{/if}
			<span class="muted small">
				{goalOrModeLabel(planGoalId(plan.inputs), plan.inputs.goal_mode)} · {levelLabel(
					plan.inputs.level
				)} · {m.plan_rules({
					version: plan.rules_version
				})}
			</span>
		</div>
		<h1>{weekTitle(plan.week_start)}</h1>
		{#if rulesChanged(plan)}
			<p class="muted small rules-line">
				{m.plan_rules_changed({
					version: plan.rules_version,
					first: plan.block_rules_version ?? ''
				})}
			</p>
		{/if}
	</div>
	{#if actions}<div class="row actions">{@render actions()}</div>{/if}
</div>

{#if focus}
	<p class="muted small focus">
		{m.strategy_line({
			emphasis: focus.emphasis.map((e) => label('emphasis', e)).join(', ') || m.strategy_none(),
			required: focus.required.map((p) => label('pattern', p)).join(', ') || m.strategy_none()
		})}
	</p>
{/if}

{#if modifier}
	<p class="notice">
		{modifier.key === 'plan_modifier_deload'
			? m.plan_modifier_deload(modifier.params)
			: modifier.key === 'plan_modifier_break'
				? m.plan_modifier_break(modifier.params)
				: modifier.key === 'plan_modifier_light'
					? m.plan_modifier_light(modifier.params)
					: m.plan_modifier_break_sets(modifier.params)}
		{#if source}<span class="source">{message(source.key, source.params)}</span>{/if}
	</p>
{/if}

{#if plan.logs_changed}
	<p class="muted small logs-changed">{m.plan_logs_changed()}</p>
{/if}

{#if shownWarnings.length}
	<ul class="warnings">
		{#each shownWarnings as w, i (i)}
			<li>
				<CircleAlert aria-hidden="true" />
				<span>
					{warningText(w)}{w.params.muscle
						? `: ${muscleLabel(w.params.muscle)} (${w.params.sets})`
						: ''}{w.params.slot ? ` (${w.params.slot})` : ''}
				</span>
			</li>
		{/each}
	</ul>
{/if}

<style>
	.rules-line {
		margin: 0;
	}

	.title {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	h1 {
		font-size: 40px;
	}

	.focus {
		margin: 0 0 var(--space-3);
	}

	.notice {
		padding: var(--space-3) 14px;
		border-radius: var(--radius-control);
		background: var(--accent-soft);
		margin: 0 0 var(--space-4);
	}

	.source {
		display: block;
		margin-top: 4px;
		font-size: 14px;
		color: var(--text-2);
	}

	.warnings {
		list-style: none;
		margin: 0 0 var(--space-4);
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 4px;
		color: var(--warn);
		font-size: 14px;
	}

	.warnings li {
		display: flex;
		gap: var(--space-2);
		align-items: flex-start;
	}

	.warnings :global(svg) {
		width: 16px;
		height: 16px;
		flex: none;
		margin-top: 2px;
	}

	@media (max-width: 799px) {
		h1 {
			font-size: 32px;
		}

		.actions {
			width: 100%;
		}

		.actions :global(.btn) {
			flex: 1;
		}
	}
</style>
