<script lang="ts">
	// TASK-024: System → Services → Assistant: the current Assistant card, then its calls – the
	// last 5 with "Show all 20"; on a phone each call is a small stacked row.
	import type { Result } from '#lib/api/client.js';
	import type { LlmCallRead, LlmStatus } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import { llmFeatureLabel, message, seconds } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { CALLS_SHOWN, shownCalls } from '#lib/system/status.js';

	let {
		status,
		calls
	}: { status: Promise<Result<LlmStatus>>; calls: Promise<Result<LlmCallRead[]>> | null } =
		$props();

	let all = $state(false);

	/** TASK-018: unix seconds → the local time of day (status checks and calls). */
	const clockTime = (unix: number) =>
		new Date(unix * 1000).toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
</script>

<section class="card" aria-labelledby="llm-title">
	<h2 id="llm-title">{m.llm_title()}</h2>
	{#await status}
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

{#if calls}
	{#await calls then list}
		{#if list.ok}
			<section class="card calls" aria-labelledby="llm-calls-title">
				<h2 id="llm-calls-title">{m.llm_calls_title()}</h2>
				{#if list.data.length === 0}
					<p class="muted small">{m.llm_calls_none()}</p>
				{:else}
					<table class="call-table">
						<thead>
							<tr>
								<th>{m.llm_call_time()}</th>
								<th>{m.llm_call_feature()}</th>
								<th>{m.llm_call_result()}</th>
								<th class="num">{m.llm_call_latency()}</th>
							</tr>
						</thead>
						<tbody>
							{#each shownCalls(list.data, all) as c (c.id)}
								<tr>
									<td class="time">{new Date(c.created_at).toLocaleString()}</td>
									<td class="feature">{llmFeatureLabel(c.feature)}</td>
									<td class="result">
										<span class="badge {c.valid ? 'ok' : 'warn'}" title={c.error ?? ''}>
											{c.valid ? m.llm_call_valid() : m.llm_call_fallback()}
										</span>
										{#if c.error}<span class="muted small err">{c.error}</span>{/if}
									</td>
									<td class="num latency">{seconds(c.latency_ms)}</td>
								</tr>
							{/each}
						</tbody>
					</table>
					{#if list.data.length > CALLS_SHOWN}
						<div>
							<button type="button" class="link-button" onclick={() => (all = !all)}>
								{all
									? m.llm_calls_show_less()
									: m.llm_calls_show_all({ n: String(list.data.length) })}
							</button>
						</div>
					{/if}
				{/if}
			</section>
		{/if}
	{/await}
{/if}

<style>
	h2 {
		margin-top: 0;
	}

	.calls {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.call-table {
		width: 100%;
	}

	.latency {
		white-space: nowrap;
	}

	.err {
		display: block;
		overflow-wrap: anywhere;
	}

	.link-button {
		padding: 0;
		border: 0;
		background: none;
		color: var(--accent);
		font: inherit;
		cursor: pointer;
	}

	/* phone: each call a small stacked row (time and latency, then feature and result) */
	@media (max-width: 599px) {
		.call-table thead {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip: rect(0 0 0 0);
		}

		.call-table tr {
			display: grid;
			grid-template-columns: minmax(0, 1fr) auto;
			gap: 4px var(--space-2);
			padding: var(--space-2) 0;
			border-bottom: 1px solid var(--border-subtle);
		}

		.call-table td {
			padding: 0;
			border: 0;
			min-width: 0;
		}

		.call-table .time {
			grid-column: 1;
			color: var(--muted);
			font-size: 13px;
		}

		.call-table .latency {
			grid-column: 2;
			grid-row: 1;
		}

		.call-table .feature {
			grid-column: 1 / -1;
		}

		.call-table .result {
			grid-column: 1 / -1;
		}
	}
</style>
