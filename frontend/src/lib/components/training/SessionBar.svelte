<script lang="ts">
	// TASK-017: while a session is open, every page but Today shows this bar (Today has its own,
	// with the buttons). The whole bar is a link back to Today.
	import { resolve } from '$app/paths';
	import { m } from '../../paraglide/messages.js';
	import { formatClock } from '../../training/logic.js';
	import { openSession } from '../../training/session.svelte.js';

	const phase = $derived(openSession.phase);

	$effect(() => {
		const root = document.documentElement;
		root.style.setProperty('--restbar-lift', '68px');
		return () => root.style.removeProperty('--restbar-lift');
	});
</script>

<a
	class="sessionbar"
	class:over={phase === 'done'}
	href={resolve('/')}
	aria-label={m.session_back()}
>
	<span class="label">{phase === 'none' ? m.session_in_progress() : m.card_rest()}</span>
	<span class="clock" role={phase === 'running' ? 'timer' : 'status'}>
		{#if phase === 'running'}
			{formatClock(openSession.left)}
		{:else if phase === 'done'}
			{m.rest_done()}
		{:else}
			{m.session_bar()}
		{/if}
	</span>
	<span class="go">{m.session_back_short()}</span>
</a>

<style>
	.sessionbar {
		position: fixed;
		left: 50%;
		transform: translateX(-50%);
		bottom: calc(var(--tabbar-offset, 0px) + var(--space-3));
		z-index: 30;
		width: min(560px, calc(100% - 24px));
		min-height: 56px;
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding: 6px 14px;
		border-radius: 14px;
		background: var(--surface-raised);
		border: 1px solid var(--border-strong);
		box-shadow: 0 8px 24px rgb(0 0 0 / 0.4);
		color: var(--text);
		text-decoration: none;
	}

	.sessionbar.over {
		background: var(--accent-soft);
		border-color: var(--accent);
	}

	.label {
		font-size: 11px;
		text-transform: uppercase;
		letter-spacing: 0.06em;
		color: var(--muted);
	}

	.clock {
		flex: 1;
		min-width: 0;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		font: 700 20px var(--font-display);
		font-variant-numeric: tabular-nums;
	}

	.go {
		font-weight: 700;
		color: var(--accent);
		white-space: nowrap;
	}
</style>
