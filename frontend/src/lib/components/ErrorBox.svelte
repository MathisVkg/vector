<script lang="ts">
	import { goto, invalidate, refreshAll } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import type { ApiError } from '../api/client.js';
	import { loginUrl } from '../auth.js';
	import { errorMessage } from '../api/errors.js';
	import { apiErrorText } from '../i18n.js';
	import { m } from '../paraglide/messages.js';

	let { error, title }: { error: ApiError; title?: string } = $props();

	// The session expired while the page was open: offer to log in again and come back.
	async function relogin() {
		await invalidate('app:auth');
		await goto(resolve(loginUrl(page.url.pathname, page.url.search) as '/login'));
	}
</script>

<div class="error" role="alert">
	{#if error.unauthorized}
		<strong>{m.error_session_expired()}</strong>
		<p><button type="button" onclick={relogin}>{m.login_submit()}</button></p>
	{:else}
		<strong>{title ?? m.error_title()}</strong>
		<p>{error.detail || error.kind !== 'http' ? errorMessage(error) : apiErrorText(error)}</p>
		<button type="button" onclick={() => refreshAll()}>{m.common_retry()}</button>
	{/if}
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
