<script lang="ts">
	import { errorMessage } from '#lib/api/errors.js';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import LoggedInCard from '#lib/components/LoggedInCard.svelte';
	import type { Me } from '#lib/api/types.js';
	import { onMount } from 'svelte';
	import { ApiError, api } from '#lib/api/client.js';
	import type { TokenCheck } from '#lib/api/types.js';
	import Button from '#lib/components/ui/Button.svelte';
	import { m } from '#lib/paraglide/messages.js';
	import { linkToken } from '#lib/accounts.js';

	// TASK-023: a password-reset link from the admin (`/reset#token=<token>`, 1 hour, once).
	const MIN_PASSWORD = 10;

	// TASK-024: a logged-in user gets a card instead of the form
	const me = $derived((page.data.me ?? null) as Me | null);

	let token = $state('');
	let check = $state<TokenCheck | null>(null);
	let checking = $state(true);
	let password = $state('');
	let confirm = $state('');
	let busy = $state(false);
	let done = $state(false);
	let error = $state<string | null>(null);
	let resetByEmail = $state(false); // TASK-023 phase 2: ask for a new link by email

	const closed = $derived(!checking && (!token || (check !== null && check.state !== 'pending')));
	const closedText = $derived.by(() => {
		if (!token) return m.reset_no_link();
		switch (check?.state) {
			case 'expired':
				return m.reset_expired();
			case 'used':
				return m.reset_used();
			case 'revoked':
				return m.reset_revoked();
			default:
				return m.reset_unknown();
		}
	});

	onMount(async () => {
		token = linkToken(location.hash, 'token');
		void api
			.authOptions()
			.then((o) => (resetByEmail = o.password_reset_by_email))
			.catch(() => (resetByEmail = false));
		if (!token) {
			checking = false;
			return;
		}
		try {
			check = await api.checkReset(token);
		} catch (err) {
			error = errorMessage(err);
		} finally {
			checking = false;
		}
	});

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		error = null;
		if (password.length < MIN_PASSWORD) {
			error = m.register_password_short({ n: String(MIN_PASSWORD) });
			return;
		}
		if (password !== confirm) {
			error = m.register_password_mismatch();
			return;
		}
		busy = true;
		try {
			await api.resetPassword(token, password);
			done = true;
			// the link is used: don't leave its token in the address bar or history
			history.replaceState(history.state, '', location.pathname);
		} catch (err) {
			error =
				err instanceof ApiError && (err.detail ?? '').startsWith('RESET_INVALID_PASSWORD')
					? m.register_password_weak()
					: errorMessage(err);
		} finally {
			busy = false;
		}
	}
</script>

<div class="auth">
	<p class="brand" aria-hidden="true">vector<span>.</span></p>
	<div class="card">
		<h1>{m.reset_title()}</h1>
		{#if me}
			<LoggedInCard name={me.profile.display_name || me.email} />
		{:else if checking}
			<p class="muted" role="status">{m.reset_checking()}</p>
		{:else if done}
			<p role="status">{m.reset_done()}</p>
			<Button href={resolve('/login')} variant="primary" block>{m.login_submit()}</Button>
		{:else if closed}
			<p class="closed" role="alert">{closedText}</p>
			{#if resetByEmail}
				<p><a href={resolve('/forgot')}>{m.reset_new_by_email()}</a></p>
			{/if}
		{:else if error && !check}
			<p class="form-error" role="alert">{error}</p>
		{:else}
			<p class="muted small">{m.reset_help()}</p>
			<form onsubmit={submit}>
				<label>
					<span>{m.password_new()}</span>
					<input
						type="password"
						autocomplete="new-password"
						required
						minlength={MIN_PASSWORD}
						bind:value={password}
					/>
					<small class="muted">{m.register_password_hint({ n: String(MIN_PASSWORD) })}</small>
				</label>
				<label>
					<span>{m.password_repeat()}</span>
					<input type="password" autocomplete="new-password" required bind:value={confirm} />
				</label>
				{#if error}<p class="form-error" role="alert">{error}</p>{/if}
				<Button type="submit" variant="primary" block disabled={busy}>{m.reset_submit()}</Button>
			</form>
		{/if}
		{#if !done}
			<p class="muted small"><a href={resolve('/login')}>{m.login_submit()}</a></p>
		{/if}
	</div>
</div>

<style>
	.closed {
		font-size: 1.05rem;
		margin: var(--space-3) 0;
	}
</style>
