<script lang="ts">
	import { errorMessage } from '#lib/api/errors.js';
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import LoggedInCard from '#lib/components/LoggedInCard.svelte';
	import type { Me } from '#lib/api/types.js';
	import { onMount } from 'svelte';
	import { ApiError, api, clearCaches } from '#lib/api/client.js';
	import type { TokenCheck } from '#lib/api/types.js';
	import Button from '#lib/components/ui/Button.svelte';
	import { m } from '#lib/paraglide/messages.js';
	import { linkToken } from '#lib/accounts.js';

	// TASK-023: sign-up only with an invite link (`/register#invite=<token>`). The token is in
	// the fragment, so it never reaches a server log; the page checks it first and shows either
	// the form or one sentence.
	const MIN_PASSWORD = 10;

	// TASK-024: a logged-in user gets a card instead of the form
	const me = $derived((page.data.me ?? null) as Me | null);

	let token = $state('');
	let check = $state<TokenCheck | null>(null);
	let checking = $state(true);
	let name = $state('');
	let email = $state('');
	let password = $state('');
	let confirm = $state('');
	let busy = $state(false);
	let error = $state<string | null>(null);

	const locked = $derived(Boolean(check?.email));
	const closed = $derived(!checking && (!token || (check !== null && check.state !== 'pending')));
	const closedText = $derived.by(() => {
		if (!token) return m.register_no_link();
		switch (check?.state) {
			case 'expired':
				return m.register_invite_expired();
			case 'used':
				return m.register_invite_used();
			case 'revoked':
				return m.register_invite_revoked();
			default:
				return m.register_invite_unknown();
		}
	});

	onMount(async () => {
		token = linkToken(location.hash, 'invite');
		if (!token) {
			checking = false;
			return;
		}
		try {
			check = await api.checkInvite(token);
			if (check.email) email = check.email;
		} catch (err) {
			error = errorMessage(err);
		} finally {
			checking = false;
		}
	});

	function message(err: unknown): string {
		if (err instanceof ApiError && err.kind === 'http' && err.detail) {
			if (err.detail.startsWith('INVITE_INVALID')) return m.register_invite_invalid();
			if (err.detail === 'INVITE_EMAIL_MISMATCH') return m.register_invite_email();
			if (err.detail === 'REGISTER_USER_ALREADY_EXISTS') return m.register_exists();
			if (err.detail.startsWith('REGISTER_INVALID_PASSWORD')) return m.register_password_weak();
		}
		return errorMessage(err);
	}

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
			await api.register(token, name.trim(), email.trim(), password);
			await api.login(email.trim(), password);
			clearCaches();
			await invalidate('app:auth');
			// a new user starts with the first-login steps
			await goto(resolve('/welcome'));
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
		<h1>{m.register_title()}</h1>
		{#if me}
			<LoggedInCard name={me.profile.display_name || me.email} />
		{:else if checking}
			<p class="muted" role="status">{m.register_checking()}</p>
		{:else if closed}
			<p class="closed" role="alert">{closedText}</p>
		{:else if error && !check}
			<p class="form-error" role="alert">{error}</p>
		{:else}
			<p class="muted small">{m.register_invited()}</p>
			<form onsubmit={submit}>
				<label>
					<span>{m.register_name()}</span>
					<input type="text" autocomplete="name" required maxlength="80" bind:value={name} />
				</label>
				<label>
					<span>{m.auth_email()}</span>
					<input
						type="email"
						autocomplete="username"
						required
						readonly={locked}
						aria-describedby={locked ? 'email-locked' : undefined}
						bind:value={email}
					/>
					{#if locked}<small id="email-locked" class="muted">
							{m.register_email_locked()}
						</small>{/if}
				</label>
				<label>
					<span>{m.auth_password()}</span>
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
					<span>{m.register_confirm()}</span>
					<input type="password" autocomplete="new-password" required bind:value={confirm} />
				</label>
				{#if error}<p class="form-error" role="alert">{error}</p>{/if}
				<Button type="submit" variant="primary" block disabled={busy}>{m.register_submit()}</Button>
			</form>
		{/if}
		<p class="muted small">
			{m.register_have_account()} <a href={resolve('/login')}>{m.login_submit()}</a>
		</p>
	</div>
</div>

<style>
	.closed {
		font-size: 1.05rem;
		margin: var(--space-3) 0;
	}

	input[readonly] {
		opacity: 0.75;
		cursor: not-allowed;
	}
</style>
