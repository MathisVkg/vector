<script lang="ts">
	// Live progress of a planner job (TASK-011): polls every 2 s until it is done or failed.
	// Leaving the page is safe: the job keeps running on the server.
	import { resolve } from '$app/paths';
	import { CircleAlert, CircleCheck, LoaderCircle } from '@lucide/svelte';
	import { onDestroy, untrack } from 'svelte';
	import { api } from '../../api/client.js';
	import type { JobRead } from '../../api/types.js';
	import { labelWith } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import { jobActive, jobLines, jobTarget } from '../../plans/assistant.js';
	import Button from '../ui/Button.svelte';

	let { job: initial, onfinish }: { job: JobRead; onfinish?: (job: JobRead) => void } = $props();

	let job = $state<JobRead>(untrack(() => initial));
	let timer: ReturnType<typeof setTimeout> | null = null;
	let stopped = false;

	async function poll() {
		if (stopped) return;
		try {
			job = await api.job(job.id);
		} catch {
			// a short network hiccup: try again on the next tick
		}
		if (jobActive(job)) timer = setTimeout(() => void poll(), 2000);
		else onfinish?.(job);
	}

	$effect(() => {
		job = initial;
		if (timer) clearTimeout(timer);
		if (jobActive(initial)) timer = setTimeout(() => void poll(), 2000);
	});

	onDestroy(() => {
		stopped = true;
		if (timer) clearTimeout(timer);
	});

	const lines = $derived(jobLines(job));
	const target = $derived(jobTarget(job));
	const text = (key: string, params: Record<string, string>) =>
		labelWith('job', key.slice(4), params) ?? key;
</script>

<section class="job" aria-live="polite" aria-busy={jobActive(job)}>
	<h3>
		{job.kind === 'compare'
			? m.job_title_compare()
			: job.kind === 'strategy'
				? m.job_title_strategy()
				: m.job_title_block()}
		{#if jobActive(job)}<span class="muted small">{m.job_wait()}</span>{/if}
	</h3>
	<ol>
		{#each lines as line, i (i)}
			<li class={line.state}>
				{#if line.state === 'running'}
					<LoaderCircle aria-hidden="true" class="spin" />
				{:else if line.state === 'done'}
					<CircleCheck aria-hidden="true" />
				{:else}
					<CircleAlert aria-hidden="true" />
				{/if}
				<span>{text(line.key, line.params)}</span>
			</li>
		{/each}
	</ol>
	{#if job.status === 'failed'}
		<p class="form-error" role="alert">{m.job_failed({ error: job.error ?? '' })}</p>
	{:else if job.status === 'done'}
		{#if job.result?.fallback}
			<p class="fallback">{m.job_fallback()}</p>
		{/if}
		{#if target?.kind === 'block'}
			<Button variant="primary" href={resolve('/blocks/[id]', { id: String(target.id) })}>
				{m.job_open_block()}
			</Button>
		{:else if target?.kind === 'compare'}
			<Button variant="primary" href={resolve('/plan/compare/[job]', { job: String(target.id) })}>
				{m.job_open_compare()}
			</Button>
		{:else if target?.kind === 'plan'}
			<Button variant="primary" href={resolve('/plan/[id]', { id: String(target.id) })}>
				{m.job_open_plan()}
			</Button>
		{/if}
	{/if}
</section>

<style>
	.job {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		padding: var(--space-4);
		border-radius: var(--radius-card);
		border: 1px solid var(--accent);
		background: var(--surface);
	}

	h3 {
		margin: 0;
		display: flex;
		gap: var(--space-2);
		align-items: baseline;
		flex-wrap: wrap;
	}

	ol {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	li {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		color: var(--text-2);
	}

	li.done {
		color: var(--text);
	}

	li.failed {
		color: var(--warn);
	}

	li :global(svg) {
		width: 16px;
		height: 16px;
		flex: none;
	}

	li.done :global(svg) {
		color: var(--accent);
	}

	li :global(.spin) {
		animation: spin 1s linear infinite;
	}

	@keyframes spin {
		to {
			transform: rotate(360deg);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		li :global(.spin) {
			animation: none;
		}
	}

	.fallback {
		margin: 0;
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-control);
		background: var(--warn-soft);
	}
</style>
