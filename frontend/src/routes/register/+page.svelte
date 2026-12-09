<script lang="ts">
	import { errorMessage } from '#lib/api/errors.js';
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { ApiError, api, clearCaches } from '#lib/api/client.js';
	import Button from '#lib/components/ui/Button.svelte';
	import { m } from '#lib/paraglide/messages.js';

	const MIN_PASSWORD = 10;

	let code = $state(page.url.searchParams.get('code') ?? '');
	let email = $state('');
	let password = $state('');
	let confirm = $state('');
	let busy = $state(false);
	let error = $state<string | null>(null);

	function message(err: unknown): string {
		if (err instanceof ApiError && err.kind === 'http' && err.detail) {
			if (err.detail === 'INVITE_INVALID') return m.register_invite_invalid();
			if (err.detail === 'INVITE_EMAIL_MISMATCH') return m.register_invite_email();
			if (err.detail === 'REGISTER_USER_ALREADY_EXISTS') return m.register_exists();
			if (err.detail.startsWith('REGISTER_INVALID_PASSWORD')) return m.register_password_weak();
			return errorMessage(err);
		}
		return m.error_network({ path: '/api/auth/register' });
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
			await api.register(code.trim(), email.trim(), password);
			await api.login(email.trim(), password);
			clearCaches();
			await invalidate('app:auth');
			await goto(resolve('/profile'));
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
		<p class="muted small">{m.register_help()}</p>
		<form onsubmit={submit}>
			<label>
				<span>{m.register_code()}</span>
				<input type="text" autocomplete="off" required bind:value={code} />
			</label>
			<label>
				<span>{m.auth_email()}</span>
				<input type="email" autocomplete="username" required bind:value={email} />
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
		<p class="muted small">
			{m.register_have_account()} <a href={resolve('/login')}>{m.login_submit()}</a>
		</p>
	</div>
</div>
