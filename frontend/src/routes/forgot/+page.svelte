<script lang="ts">
	import { errorMessage } from '#lib/api/errors.js';
	import { resolve } from '$app/paths';
	import { onMount } from 'svelte';
	import { ApiError, api } from '#lib/api/client.js';
	import Button from '#lib/components/ui/Button.svelte';
	import { m } from '#lib/paraglide/messages.js';

	// TASK-023 phase 2: "Forgot password?" – mails a reset link (1 hour, once). The answer is
	// the same whether the address has an account or not. Without email: ask the admin.
	let available = $state<boolean | null>(null);
	let email = $state('');
	let busy = $state(false);
	let sent = $state(false);
	let error = $state<string | null>(null);

	onMount(async () => {
		try {
			available = (await api.authOptions()).password_reset_by_email;
		} catch {
			available = false;
		}
	});

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		busy = true;
		error = null;
		try {
			await api.forgotPassword(email.trim());
			sent = true;
		} catch (err) {
			if (err instanceof ApiError && err.kind === 'http' && err.status === 429) {
				error = m.forgot_too_many();
			} else if (err instanceof ApiError && err.detail === 'EMAIL_OFF') {
				available = false;
			} else {
				error = errorMessage(err);
			}
		} finally {
			busy = false;
		}
	}
</script>

<div class="auth">
	<p class="brand" aria-hidden="true">vector<span>.</span></p>
	<div class="card">
		<h1>{m.forgot_title()}</h1>
		{#if available === null}
			<p class="muted" role="status">{m.reset_checking()}</p>
		{:else if !available}
			<p class="closed">{m.forgot_ask_admin()}</p>
		{:else if sent}
			<p role="status">{m.forgot_sent()}</p>
			<p class="muted small">{m.forgot_sent_help()}</p>
		{:else}
			<p class="muted small">{m.forgot_help()}</p>
			<form onsubmit={submit}>
				<label>
					<span>{m.auth_email()}</span>
					<input type="email" autocomplete="username" required bind:value={email} />
				</label>
				{#if error}<p class="form-error" role="alert">{error}</p>{/if}
				<Button type="submit" variant="primary" block disabled={busy}>{m.forgot_submit()}</Button>
			</form>
		{/if}
		<p class="muted small"><a href={resolve('/login')}>{m.forgot_back()}</a></p>
	</div>
</div>

<style>
	.closed {
		font-size: 1.05rem;
		margin: var(--space-3) 0;
	}
</style>
