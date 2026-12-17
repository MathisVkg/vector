<script lang="ts">
	// TASK-024: System → Planner tools: training rules, exercise catalogue, coverage per pattern
	// and the goal tester, as before, in that order. On a phone the coverage table stacks.
	import { resolve } from '$app/paths';
	import { CircleAlert, CircleCheck } from '@lucide/svelte';
	import type { Result } from '#lib/api/client.js';
	import type {
		CatalogueInfo,
		DbSync,
		GoalsRead,
		JobRead,
		RulesContent,
		RulesInfo
	} from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import GoalTester from '#lib/components/system/GoalTester.svelte';
	import { shortHash } from '#lib/exercises/format.js';
	import { label, patternLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';

	let props: {
		rules: Result<RulesInfo>;
		catalogue: Result<CatalogueInfo>;
		goals: GoalsRead | null;
		rulesContent: RulesContent | null;
		goalTestJob: JobRead | null;
	} = $props();

	const syncClass: Record<DbSync, string> = {
		synced: 'ok',
		unchanged: 'ok',
		error: 'danger',
		skipped: 'warn'
	};
</script>

<section class="card">
	<h2>{m.status_rules()}</h2>
	{#if props.rules.ok}
		{@const r = props.rules.data}
		<dl class="fields">
			<dt>{m.common_version()}</dt>
			<dd><a href={resolve('/system/rules')}>{r.version}</a></dd>
			<dt>{m.common_hash()}</dt>
			<dd class="mono" title={r.content_hash}>{shortHash(r.content_hash)}…</dd>
			<dt>{m.status_files()}</dt>
			<dd>{r.files.length}</dd>
		</dl>
	{:else}
		<ErrorBox error={props.rules.error} />
	{/if}
</section>

<section class="card">
	<h2>{m.status_catalogue()}</h2>
	{#if props.catalogue.ok}
		{@const c = props.catalogue.data}
		<dl class="fields">
			<dt>{m.common_version()}</dt>
			<dd>{c.version}</dd>
			<dt>{m.common_hash()}</dt>
			<dd class="mono" title={c.content_hash}>{shortHash(c.content_hash)}…</dd>
			<dt>{m.status_db_sync()}</dt>
			<dd><span class="badge {syncClass[c.db_sync]}">{label('sync', c.db_sync)}</span></dd>
			<dt>{m.status_exercise_count()}</dt>
			<dd><a href={resolve('/exercises')}>{c.exercise_count}</a></dd>
		</dl>
	{:else}
		<ErrorBox error={props.catalogue.error} />
	{/if}
</section>

{#if props.catalogue.ok}
	{@const cov = props.catalogue.data.coverage}
	<section class="card coverage">
		<h2>{m.status_coverage()}</h2>
		<p class="muted small">{m.status_coverage_help()}</p>
		<div class="table-wrap">
			<table class="cov-table">
				<thead>
					<tr>
						<th>{m.status_pattern()}</th>
						<th class="num">{m.status_total()}</th>
						<th class="num">{m.status_curated()}</th>
						<th class="num">{m.status_draft()}</th>
						<th>{m.status_bodyweight_check()}</th>
					</tr>
				</thead>
				<tbody>
					{#each Object.entries(cov.patterns) as [pattern, p] (pattern)}
						<tr>
							<td>
								<a href={resolve(`/exercises?p=${pattern}`)}>{patternLabel(pattern)}</a>
							</td>
							<td class="num" data-label={m.status_total()}>{p.total}</td>
							<td class="num" data-label={m.status_curated()}>{p.curated}</td>
							<td class="num" data-label={m.status_draft()}>{p.draft}</td>
							<td>
								{#if p.met}
									<span class="ok-text icon">
										<CircleCheck aria-hidden="true" /><span class="visually-hidden">
											{m.status_guarantee_met()}
										</span>
									</span>
								{:else}
									<span class="danger-text icon">
										<CircleAlert aria-hidden="true" /><span class="visually-hidden">
											{m.status_guarantee_not_met()}
										</span>
									</span>
								{/if}
								{#if p.guarantee === 'fallback'}
									<span class="badge accent">{m.status_guarantee_fallback()}</span>
									<span class="small">
										{[pattern, ...p.fallback_chain].map(patternLabel).join(' → ')}
									</span>
								{:else}
									<span class="badge">{m.status_guarantee_bodyweight()}</span>
									<span class="muted small">
										{#if p.bodyweight_low_stress_curated.length}
											{p.bodyweight_low_stress_curated.join(', ')}
										{:else if p.bodyweight_low_stress.length}
											{m.status_bodyweight_draft({ ids: p.bodyweight_low_stress.join(', ') })}
										{:else}
											{m.status_bodyweight_missing()}
										{/if}
									</span>
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>

		{#if cov.warnings.length}
			<details>
				<summary>{m.status_warnings()} ({cov.warnings.length})</summary>
				<ul class="small">
					{#each cov.warnings as warning (warning)}
						<li>{warning}</li>
					{/each}
				</ul>
			</details>
		{/if}

		{#if props.catalogue.data.deactivated === null}
			<p class="muted small">{m.status_deactivated_unknown()}</p>
		{:else if props.catalogue.data.deactivated.length}
			{@const gone = props.catalogue.data.deactivated}
			<details>
				<summary>{m.status_deactivated({ n: String(gone.length) })}</summary>
				<p class="muted small">{m.status_deactivated_help()}</p>
				<ul class="small">
					{#each gone as ex (ex.id)}
						<li>{ex.name} <code>{ex.id}</code></li>
					{/each}
				</ul>
			</details>
		{/if}
	</section>
{/if}

{#if props.goals && props.rulesContent}
	<div class="tester-wrap">
		<GoalTester goals={props.goals} rules={props.rulesContent} latestJob={props.goalTestJob} />
	</div>
{/if}

<style>
	h2 {
		margin-top: 0;
	}

	.ok-text {
		color: var(--ok);
	}

	.danger-text {
		color: var(--danger);
	}

	.icon {
		display: inline-flex;
		vertical-align: middle;
		margin-right: var(--space-1);
	}

	.icon :global(svg) {
		width: 16px;
		height: 16px;
	}

	summary {
		cursor: pointer;
		color: var(--muted);
	}

	.tester-wrap {
		min-width: 0;
	}

	/* phone: each pattern a small block (name, then the counts, then the guarantee) */
	@media (max-width: 599px) {
		.cov-table thead {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip: rect(0 0 0 0);
		}

		.cov-table tr {
			display: grid;
			grid-template-columns: repeat(3, minmax(0, 1fr));
			gap: 4px var(--space-2);
			padding: var(--space-2) 0;
			border-bottom: 1px solid var(--border-subtle);
		}

		.cov-table td {
			padding: 0;
			border: 0;
			min-width: 0;
			overflow-wrap: anywhere;
		}

		.cov-table td:first-child,
		.cov-table td:last-child {
			grid-column: 1 / -1;
		}

		.cov-table td.num {
			text-align: left;
		}

		.cov-table td.num::before {
			content: attr(data-label) ' ';
			color: var(--muted);
			font-size: 12px;
		}
	}
</style>
