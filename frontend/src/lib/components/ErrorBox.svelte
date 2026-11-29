<script lang="ts">
	import { refreshAll } from '$app/navigation';
	import type { ApiError } from '../api/client.js';
	import { apiErrorText } from '../i18n.js';
	import { m } from '../paraglide/messages.js';

	let { error, title }: { error: ApiError; title?: string } = $props();
</script>

<div class="error" role="alert">
	<strong>{title ?? m.error_title()}</strong>
	<p>{apiErrorText(error)}</p>
	{#if error.detail}
		<p class="mono small">{error.detail}</p>
	{/if}
	<button type="button" onclick={() => refreshAll()}>{m.common_retry()}</button>
</div>

<style>
	.error {
		background: var(--danger-soft);
		color: var(--text);
		border: 1px solid var(--danger);
		border-radius: var(--radius);
		padding: 0.75rem var(--gap);
		margin-bottom: var(--gap);
	}

	strong {
		color: var(--danger);
	}

	p {
		margin: 0.25rem 0 0.5rem;
	}
</style>
