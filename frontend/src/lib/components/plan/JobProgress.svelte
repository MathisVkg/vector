<script lang="ts">
	import { errorMessage, jobErrorText } from '../../api/errors.js';
	// Live progress of a planner job (TASK-011): polls every 2 s until it is done, failed or
	// stopped. Leaving the page is safe: the job keeps running on the server.
	// TASK-014: Stop (the server cancels between steps and aborts a model call; nothing is
	// kept), Close / Retry on a failed or stopped job (never retried automatically).
	import { resolve } from '$app/paths';
	import { CircleAlert, CircleCheck, CircleStop, LoaderCircle } from '@lucide/svelte';
	import { onDestroy, untrack } from 'svelte';
	import { api } from '../../api/client.js';
	import type { JobRead } from '../../api/types.js';
	import { goalLabel, labelWith, message } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import {
		jobActive,
		jobLines,
		jobRetryable,
		jobTarget,
		jobTitleKey
	} from '../../plans/assistant.js';
	import Button from '../ui/Button.svelte';

	let {
		job: initial,
		onfinish,
		onclose,
		onretry
	}: {
		job: JobRead;
		onfinish?: (job: JobRead) => void;
		/** the card was closed (the job is forgotten on the server) */
		onclose?: (job: JobRead) => void;
		/** Retry started a new job with the same request */
		onretry?: (job: JobRead) => void;
	} = $props();

	let job = $state<JobRead>(untrack(() => initial));
	let timer: ReturnType<typeof setTimeout> | null = null;
	let destroyed = false;
	let busy = $state(false);
	let actionError = $state<string | null>(null);

	async function poll() {
		if (destroyed) return;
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
		destroyed = true;
		if (timer) clearTimeout(timer);
	});

	async function act(fn: () => Promise<void>) {
		busy = true;
		actionError = null;
		try {
			await fn();
		} catch (err) {
			actionError = errorMessage(err);
		} finally {
			busy = false;
		}
	}

	const stop = () =>
		act(async () => {
			if (timer) clearTimeout(timer);
			job = await api.stopJob(job.id);
			if (jobActive(job)) timer = setTimeout(() => void poll(), 2000);
			else onfinish?.(job);
		});
	const close = () =>
		act(async () => {
			await api.closeJob(job.id);
			onclose?.(job);
		});
	const retry = () =>
		act(async () => {
			const next = await api.retryJob(job.id);
			onretry?.(next);
		});

	const lines = $derived(jobLines(job));
	const target = $derived(jobTarget(job));
	const text = (key: string, params: Record<string, string>) =>
		key === 'job_step_goal'
			? m.job_step_goal({ goal: goalLabel(params.goal ?? '') })
			: (labelWith('job', key.slice(4), params) ?? key);
</script>

<section class="job" aria-live="polite" aria-busy={jobActive(job)}>
	<h3>
		{message(jobTitleKey(job), { n: String(job.result?.week_index ?? '') })}
		{#if jobActive(job)}<span class="muted small">{m.job_wait()}</span>{/if}
	</h3>
	<ol>
		{#each lines as line, i (i)}
			<li class={job.status === 'stopped' && line.state === 'running' ? 'failed' : line.state}>
				{#if line.state === 'running' && jobActive(job)}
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
		<p class="form-error" role="alert">{m.job_failed({ error: jobErrorText(job.error) })}</p>
	{:else if job.status === 'stopped'}
		<p class="stopped" role="status"><CircleStop aria-hidden="true" />{m.job_stopped()}</p>
	{/if}
	{#if actionError}<p class="form-error" role="alert">{actionError}</p>{/if}
	<div class="row">
		{#if jobActive(job)}
			<Button onclick={stop} disabled={busy}>{m.job_stop()}</Button>
		{:else}
			{#if job.status === 'done' && target?.kind === 'block'}
				<Button variant="primary" href={resolve('/blocks/[id]', { id: String(target.id) })}>
					{m.job_open_block()}
				</Button>
			{:else if job.status === 'done' && target?.kind === 'plan'}
				<Button variant="primary" href={resolve('/plan/[id]', { id: String(target.id) })}>
					{m.job_open_plan()}
				</Button>
			{/if}
			{#if jobRetryable(job)}
				<Button variant="primary" onclick={retry} disabled={busy}>{m.job_retry()}</Button>
			{/if}
			<Button variant="ghost" onclick={close} disabled={busy}>{m.job_close()}</Button>
		{/if}
	</div>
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

	.stopped {
		margin: 0;
		display: flex;
		align-items: center;
		gap: var(--space-2);
		color: var(--text-2);
	}

	.stopped :global(svg) {
		width: 16px;
		height: 16px;
	}
</style>
