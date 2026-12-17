<script lang="ts">
	import { resolve } from '$app/paths';
	import { CircleAlert, CircleCheck } from '@lucide/svelte';
	import type { DbSync } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import AdminPanel from '#lib/components/system/AdminPanel.svelte';
	import EmailPanel from '#lib/components/system/EmailPanel.svelte';
	import GoalTester from '#lib/components/system/GoalTester.svelte';
	import RunningApp from '#lib/components/system/RunningApp.svelte';
	import { shortHash } from '#lib/exercises/format.js';
	import { label, llmFeatureLabel, message, patternLabel, seconds } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const syncClass: Record<DbSync, string> = {
		synced: 'ok',
		unchanged: 'ok',
		error: 'danger',
		skipped: 'warn'
	};

	/** TASK-018: unix seconds → the local time of day (status checks and calls). */
	const clockTime = (unix: number) =>
		new Date(unix * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
</script>

<div class="page-head">
	<div>
		<p class="eyebrow">{m.nav_system()}</p>
		<h1>{m.status_title()}</h1>
	</div>
</div>

<div class="columns system-page">
	<div class="col">
		<section class="card info">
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

		<RunningApp system={data.system} />

		<section class="card info">
			<h2>{m.status_rules()}</h2>
			{#if data.rules.ok}
				{@const r = data.rules.data}
				<dl class="fields">
					<dt>{m.common_version()}</dt>
					<dd><a href={resolve('/system/rules')}>{r.version}</a></dd>
					<dt>{m.common_hash()}</dt>
					<dd class="mono" title={r.content_hash}>{shortHash(r.content_hash)}…</dd>
					<dt>{m.status_files()}</dt>
					<dd>{r.files.length}</dd>
				</dl>
			{:else}
				<ErrorBox error={data.rules.error} />
			{/if}
		</section>

		<section class="card info">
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

		<section class="card info" aria-labelledby="llm-title">
			<h2 id="llm-title">{m.llm_title()}</h2>
			{#await data.llm}
				<p class="muted small">{m.llm_checking()}</p>
			{:then llm}
				{#if !llm.ok}
					<ErrorBox error={llm.error} />
				{:else}
					{@const s = llm.data}
					<dl class="fields">
						<dt>{m.llm_enabled()}</dt>
						<dd>
							<span class="badge {s.enabled ? 'ok' : ''}">
								{s.enabled ? m.llm_on() : m.llm_off()}
							</span>
						</dd>
						{#if s.enabled}
							<dt>{m.llm_reachable()}</dt>
							<dd>
								{#if s.checking && s.checked_at === null}
									<span class="badge">{m.llm_checking()}</span>
								{:else}
									<span class="badge {s.reachable ? 'ok' : 'danger'}">
										{s.reachable ? m.llm_reachable_yes() : m.llm_reachable_no()}
									</span>
								{/if}
								<span class="muted small">{s.base_url_host}</span>
							</dd>
							<dt>{m.llm_server()}</dt>
							<dd>{message(`llm_server_${s.server}`)}</dd>
							<dt>{m.llm_checked()}</dt>
							<dd>{s.checked_at ? clockTime(s.checked_at) : m.llm_checked_never()}</dd>
							<dt>{m.llm_model()}</dt>
							<dd>
								<span class="mono">{s.model}</span>
								{#if s.model_available === false}
									<span class="badge warn">{m.llm_model_missing()}</span>
								{/if}
							</dd>
							<dt>{m.llm_last_call()}</dt>
							<dd>
								{#if s.last_call_at}
									<span class="badge {s.last_call_ok ? 'ok' : 'warn'}">
										{s.last_call_ok ? m.llm_call_valid() : m.llm_call_fallback()}
									</span>
									{llmFeatureLabel(s.last_call_feature ?? '')} · {clockTime(s.last_call_at)}
								{:else}
									{m.llm_checked_never()}
								{/if}
							</dd>
							<dt>{m.llm_latency()}</dt>
							<dd>{seconds(s.last_latency_ms)}</dd>
							{#if s.models.length}
								<dt>{m.llm_models()}</dt>
								<dd class="mono small">{s.models.join(', ')}</dd>
							{/if}
						{/if}
					</dl>
					{#if !s.enabled}<p class="muted small">{m.llm_off_help()}</p>{/if}
				{/if}
			{/await}
		</section>

		{#if data.llmCalls}
			{#await data.llmCalls then calls}
				{#if calls.ok}
					<section class="card calls" aria-labelledby="llm-calls-title">
						<h2 id="llm-calls-title">{m.llm_calls_title()}</h2>
						{#if calls.data.length === 0}
							<p class="muted small">{m.llm_calls_none()}</p>
						{:else}
							<div class="table-wrap">
								<table>
									<thead>
										<tr>
											<th>{m.llm_call_time()}</th>
											<th>{m.llm_call_feature()}</th>
											<th>{m.llm_call_result()}</th>
											<th class="num">{m.llm_call_latency()}</th>
										</tr>
									</thead>
									<tbody>
										{#each calls.data as c (c.id)}
											<tr>
												<td>{new Date(c.created_at).toLocaleString()}</td>
												<td>{llmFeatureLabel(c.feature)}</td>
												<td>
													<span class="badge {c.valid ? 'ok' : 'warn'}" title={c.error ?? ''}>
														{c.valid ? m.llm_call_valid() : m.llm_call_fallback()}
													</span>
													{#if c.error}<span class="muted small">{c.error}</span>{/if}
												</td>
												<td class="num nowrap">{seconds(c.latency_ms)}</td>
											</tr>
										{/each}
									</tbody>
								</table>
							</div>
						{/if}
					</section>
				{/if}
			{/await}
		{/if}
	</div>

	<div class="col">
		<div class="admin">
			<AdminPanel invites={data.invites} users={data.users} />
			<EmailPanel email={data.email} />
		</div>

		{#if data.catalogue.ok}
			{@const cov = data.catalogue.data.coverage}
			<section class="card coverage">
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

				{#if data.catalogue.data.deactivated === null}
					<p class="muted small">{m.status_deactivated_unknown()}</p>
				{:else if data.catalogue.data.deactivated.length}
					{@const gone = data.catalogue.data.deactivated}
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

		{#if data.goals && data.rulesContent}
			<div class="tester-wrap">
				<GoalTester goals={data.goals} rules={data.rulesContent} latestJob={data.goalTestJob} />
			</div>
		{/if}
	</div>
</div>

<style>
	.columns {
		display: grid;
		gap: var(--space-4);
		align-items: start;
	}

	@media (min-width: 1100px) {
		.columns {
			grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
		}
	}

	.col,
	.admin {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		min-width: 0;
	}

	.nowrap {
		white-space: nowrap;
	}

	/* TASK-015 (B1): a wider page on big screens — the four info cards in a row, then the admin
	   cards side by side, the coverage, the calls and the goal tester, each full width */
	:global(main:has(.system-page)) {
		max-width: 1600px;
	}

	@media (min-width: 1400px) {
		.columns {
			grid-template-columns: repeat(4, minmax(0, 1fr));
		}

		.col {
			display: contents;
		}

		.info {
			order: 1;
			align-self: stretch;
		}

		.admin {
			order: 2;
			grid-column: 1 / -1;
			display: grid;
			grid-template-columns: repeat(2, minmax(0, 1fr));
			align-items: start;
		}

		/* TASK-016: side by side, the Users card starts level with the Invites card */
		.admin :global(section + section) {
			margin-top: 0;
		}

		.coverage {
			order: 3;
			grid-column: 1 / -1;
		}

		.calls {
			order: 4;
			grid-column: 1 / -1;
		}

		.tester-wrap {
			order: 5;
			grid-column: 1 / -1;
			min-width: 0;
		}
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
</style>
