<script lang="ts">
	import { resolve } from '$app/paths';
	import type { DbSync } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import { shortHash } from '#lib/exercises/format.js';
	import { label, patternLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const syncClass: Record<DbSync, string> = {
		synced: 'ok',
		unchanged: 'ok',
		error: 'danger',
		skipped: 'warn'
	};
</script>

<h1>{m.status_title()}</h1>

<div class="grid-2">
	<section class="card">
		<h2>{m.status_health()}</h2>
		{#if data.health.ok}
			{@const h = data.health.data}
			<dl class="fields">
				<dt>{m.status_status()}</dt>
				<dd><span class="badge ok">{h.status}</span></dd>
				<dt>{m.status_db()}</dt>
				<dd><span class="badge {h.db === 'ok' ? 'ok' : 'danger'}">{h.db}</span></dd>
				<dt>{m.status_rules_version()}</dt>
				<dd>
					<span class="badge {h.rules === 'error' ? 'danger' : 'accent'}">{h.rules}</span>
				</dd>
			</dl>
		{:else}
			<ErrorBox error={data.health.error} />
		{/if}
	</section>

	<section class="card">
		<h2>{m.status_rules()}</h2>
		{#if data.rules.ok}
			{@const r = data.rules.data}
			<dl class="fields">
				<dt>{m.common_version()}</dt>
				<dd><a href={resolve('/rules')}>{r.version}</a></dd>
				<dt>{m.common_hash()}</dt>
				<dd class="mono" title={r.content_hash}>{shortHash(r.content_hash)}…</dd>
				<dt>{m.status_files()}</dt>
				<dd>{r.files.length}</dd>
			</dl>
		{:else}
			<ErrorBox error={data.rules.error} />
		{/if}
	</section>

	<section class="card">
		<h2>{m.status_catalogue()}</h2>
		{#if data.catalogue.ok}
			{@const c = data.catalogue.data}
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
			<ErrorBox error={data.catalogue.error} />
		{/if}
	</section>
</div>

{#if data.catalogue.ok}
	{@const cov = data.catalogue.data.coverage}
	<section class="card">
		<h2>{m.status_coverage()}</h2>
		<p class="muted small">{m.status_coverage_help()}</p>
		<div class="table-wrap">
			<table>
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
							<td class="num">{p.total}</td>
							<td class="num">{p.curated}</td>
							<td class="num">{p.draft}</td>
							<td>
								{#if p.bodyweight_low_stress_curated.length}
									<span title={m.status_bodyweight_ok()}>✓</span>
								{:else if p.bodyweight_low_stress.length}
									<span class="warn-text">⚠</span>
									<span class="muted small">
										{m.status_bodyweight_draft({ ids: p.bodyweight_low_stress.join(', ') })}
									</span>
								{:else}
									<span class="danger-text">⚠</span>
									<span class="small">{m.status_bodyweight_missing()}</span>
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
	</section>
{/if}

<style>
	.warn-text {
		color: var(--warn);
	}

	.danger-text {
		color: var(--danger);
	}

	summary {
		cursor: pointer;
		color: var(--muted);
	}
</style>
