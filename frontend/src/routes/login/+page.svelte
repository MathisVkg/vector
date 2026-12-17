<script lang="ts">
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { onMount } from 'svelte';
	import { ApiError, api, clearCaches } from '#lib/api/client.js';
	import { safeNext } from '#lib/auth.js';
	import Button from '#lib/components/ui/Button.svelte';
	import { m } from '#lib/paraglide/messages.js';

	let email = $state('');
	let password = $state('');
	let busy = $state(false);
	let error = $state<string | null>(null);
	// TASK-023 phase 2: "Forgot password?" only while the server can mail reset links
	let resetByEmail = $state(false);

	onMount(async () => {
		try {
			resetByEmail = (await api.authOptions()).password_reset_by_email;
		} catch {
			resetByEmail = false; // the sentence about the admin stays
		}
	});

	function message(err: unknown): string {
		if (err instanceof ApiError && err.kind === 'http') {
			if (err.status === 429) return m.login_too_many();
			if (err.status === 400) return m.login_bad_credentials();
		}
		return m.error_network({ path: '/api/auth/login' });
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		busy = true;
		error = null;
		// Read before invalidating: the layout may already navigate to `next` during it.
		const next = safeNext(page.url.searchParams.get('next'));
		try {
			await api.login(email.trim(), password);
			clearCaches();
			await invalidate('app:auth');
			await goto(resolve(next as '/'));
		} catch (err) {
			error = message(err);
		} finally {
			busy = false;
		}
	}
</script>

<div class="auth">
	<p class="brand" aria-hidden="true">vector<span>.</span></p>
	<div class="card">
		<h1>{m.login_title()}</h1>
		<form onsubmit={submit}>
			<label>
				<span>{m.auth_email()}</span>
				<input type="email" autocomplete="username" required bind:value={email} />
			</label>
			<label>
				<span>{m.auth_password()}</span>
				<input type="password" autocomplete="current-password" required bind:value={password} />
			</label>
			{#if error}<p class="form-error" role="alert">{error}</p>{/if}
			<Button type="submit" variant="primary" block disabled={busy}>{m.login_submit()}</Button>
		</form>
		<!-- TASK-023: sign-up only through an invite link; a reset link by email (phase 2) or
		     from the admin -->
		{#if resetByEmail}
			<p class="small"><a href={resolve('/forgot')}>{m.login_forgot_link()}</a></p>
		{:else}
			<p class="muted small">{m.login_forgot()}</p>
		{/if}
		<p class="muted small">{m.login_no_account()}</p>
	</div>
</div>
