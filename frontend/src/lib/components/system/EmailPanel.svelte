<script lang="ts">
	// TASK-023 phase 2: System → Email – on or off (and which setting is missing), the SMTP
	// server and sender, the last send since the backend started, and a test mail to the admin.
	import { errorMessage } from '../../api/errors.js';
	import { api } from '#lib/api/client.js';
	import type { Result } from '#lib/api/client.js';
	import type { EmailStatus } from '#lib/api/types.js';
	import { Send } from '@lucide/svelte';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import { label } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';

	let { email }: { email: Result<EmailStatus> } = $props();

	// the page's status, then the newer one after a test mail
	let fresh = $state<EmailStatus | null>(null);
	const status = $derived(fresh ?? (email.ok ? email.data : null));
	let busy = $state(false);
	let error = $state<string | null>(null);
	let note = $state<string | null>(null);

	const when = (iso: string) =>
		new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });

	const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

	async function sendTest() {
		busy = true;
		error = null;
		note = null;
		const before = status?.last?.at ?? null;
		try {
			const { to } = await api.sendTestEmail();
			note = m.email_test_sending({ email: to });
			// sent in the background (3 tries): watch for its result for up to 40 s
			for (let i = 0; i < 20; i++) {
				await wait(2000);
				const next = await api.emailStatus();
				fresh = next;
				if (next.last && next.last.at !== before) {
					note = next.last.ok ? m.email_test_sent({ email: to }) : null;
					break;
				}
			}
		} catch (err) {
			error = errorMessage(err);
		} finally {
			busy = false;
		}
	}
</script>

<section class="card info" aria-labelledby="email-title">
	<h2 id="email-title">{m.email_title()}</h2>
	{#if !email.ok && !fresh}
		<ErrorBox error={email.error} />
	{:else if status}
		<dl class="fields">
			<dt>{m.email_state()}</dt>
			<dd>
				{#if status.enabled}
					<span class="badge ok">{m.email_on()}</span>
				{:else}
					<span class="badge">{m.email_off()}</span>
				{/if}
			</dd>
			{#if status.enabled}
				<dt>{m.email_server()}</dt>
				<dd class="mono">{status.host}:{status.port}</dd>
				<dt>{m.email_sender()}</dt>
				<dd>{status.sender}</dd>
				{#if status.reply_to}
					<dt>{m.email_reply_to()}</dt>
					<dd>{status.reply_to}</dd>
				{/if}
				<dt>{m.email_last()}</dt>
				<dd>
					{#if status.last === null}
						<span class="muted">{m.email_last_none()}</span>
					{:else if status.last.ok}
						<span class="badge ok">
							{m.email_last_ok({
								kind: label('email_kind', status.last.kind),
								time: when(status.last.at)
							})}
						</span>
					{:else}
						<span class="badge danger">
							{m.email_last_failed({
								kind: label('email_kind', status.last.kind),
								time: when(status.last.at),
								tries: status.last.tries
							})}
						</span>
						<small class="error-text">{status.last.error}</small>
					{/if}
				</dd>
				<dt>{m.email_counts()}</dt>
				<dd>{m.email_counts_value({ sent: status.sent, failed: status.failed })}</dd>
			{/if}
		</dl>
		{#if !status.enabled}
			<p class="muted small">{m.email_off_help({ missing: status.missing.join(', ') })}</p>
		{:else if !status.links}
			<p class="muted small warn">{m.email_no_public_url()}</p>
		{/if}
		{#if status.enabled}
			<div class="actions">
				<Button variant="ghost" onclick={sendTest} disabled={busy}>
					<Send aria-hidden="true" />{m.email_test()}
				</Button>
			</div>
			{#if note}<p class="small" role="status">{note}</p>{/if}
		{/if}
		{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{/if}
</section>

<style>
	.actions {
		margin-top: var(--space-3);
	}

	.error-text {
		display: block;
		margin-top: var(--space-1);
		color: var(--danger);
		overflow-wrap: anywhere;
	}

	.warn {
		color: var(--warn);
	}
</style>
