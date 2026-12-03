<script lang="ts">
	// Plan header (PlanWeek): status badge, mode · level · rules, "Week of …", actions; then the
	// break / deload notice and the plan's warnings.
	import { CircleAlert } from '@lucide/svelte';
	import type { Snippet } from 'svelte';
	import type { PlanRead } from '../../api/types.js';
	import { label, labelWith, levelLabel, modeLabel, muscleLabel, muscleList } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import { modifierMessage } from '../../plans/modifier.js';
	import { isTestPlan, strategyLine } from '../../plans/strategy.js';
	import { dateParts } from '../../plans/view.js';
	import Badge from '../ui/Badge.svelte';

	let { plan, actions }: { plan: PlanRead; actions?: Snippet } = $props();

	function weekTitle(iso: string): string {
		const { day, month, year } = dateParts(iso);
		const name = new Date(year, month - 1, day).toLocaleDateString('en-GB', { month: 'long' });
		return m.plan_week_of({ date: `${day} ${name}` });
	}

	const modifier = $derived(modifierMessage(plan.modifier));
	// TASK-012: strategist plans show their focus
	const focus = $derived(strategyLine(plan.inputs.strategy as Parameters<typeof strategyLine>[0]));

	const tone = $derived(
		plan.status === 'active' ? 'accent' : plan.status === 'draft' ? 'warn' : 'neutral'
	);

	// Warnings with parameters (e.g. climbing_day_session: day, session) use them in the text.
	function warningText(w: { code: string; params: Record<string, string> }): string {
		const params = {
			...w.params,
			day: w.params.day ? label('weekday', w.params.day) : '',
			preset: w.params.preset ? label('emphasis', w.params.preset) : '',
			muscles: muscleList(w.params.muscles)
		};
		return labelWith('plan_warning', w.code, params) ?? w.code;
	}
</script>

<div class="page-head">
	<div class="title">
		<div class="row">
			<Badge {tone}>{label('plan_status', plan.status)}</Badge>
			{#if isTestPlan(plan)}<Badge tone="warn">{m.plan_test_badge()}</Badge>{/if}
			<span class="muted small">
				{modeLabel(plan.inputs.goal_mode)} · {levelLabel(plan.inputs.level)} · {m.plan_rules({
					version: plan.rules_version
				})}
			</span>
		</div>
		<h1>{weekTitle(plan.week_start)}</h1>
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
	</p>
{/if}

{#if plan.warnings.length}
	<ul class="warnings">
		{#each plan.warnings as w, i (i)}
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
