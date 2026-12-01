<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { ApiError, api } from '#lib/api/client.js';
	import type { InviteRead } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import { label } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	let email = $state('');
	let error = $state<string | null>(null);
	let copied = $state<number | null>(null);
	let created = $state<InviteRead | null>(null);

	const STATUS_CLASS = { open: 'ok', used: '', expired: 'warn' } as const;

	function date(iso: string | null): string {
		return iso ? new Date(iso).toLocaleDateString() : '–';
	}

	async function create(event: SubmitEvent) {
		event.preventDefault();
		error = null;
		try {
			created = await api.createInvite(email.trim() || null);
			email = '';
			await invalidate('app:admin');
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		}
	}

	async function copy(invite: InviteRead) {
		try {
			await navigator.clipboard.writeText(invite.code);
			copied = invite.id;
			setTimeout(() => (copied = null), 2000);
		} catch {
			// clipboard needs HTTPS or localhost on some browsers: the code is shown to copy by hand
			copied = null;
		}
	}

	async function revoke(invite: InviteRead) {
		if (!confirm(m.admin_revoke_confirm())) return;
		try {
			await api.revokeInvite(invite.id);
			await invalidate('app:admin');
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		}
	}
</script>

<h1>{m.admin_title()}</h1>

<section class="card">
	<h2>{m.admin_invites()}</h2>
	<p class="muted small">{m.admin_invites_help()}</p>
	<form class="row" onsubmit={create}>
		<label class="grow">
			<span>{m.admin_invite_email()}</span>
			<input type="email" placeholder={m.admin_invite_email_placeholder()} bind:value={email} />
		</label>
		<button type="submit" class="primary">{m.admin_create_invite()}</button>
	</form>
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{#if created}
		<div class="new-code" role="status">
			{m.admin_new_code()} <code class="code">{created.code}</code>
			<button type="button" class="small-btn" onclick={() => copy(created!)}>
				{copied === created.id ? m.admin_copied() : m.admin_copy()}
			</button>
		</div>
	{/if}

	{#if !data.invites.ok}
		<ErrorBox error={data.invites.error} />
	{:else if data.invites.data.length === 0}
		<p class="muted">{m.admin_no_invites()}</p>
	{:else}
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>{m.admin_code()}</th>
						<th>{m.admin_status()}</th>
						<th>{m.auth_email()}</th>
						<th>{m.admin_expires()}</th>
						<th>{m.admin_used_by()}</th>
						<th><span class="visually-hidden">{m.admin_actions()}</span></th>
					</tr>
				</thead>
				<tbody>
					{#each data.invites.data as invite (invite.id)}
						<tr>
							<td><code>{invite.code}</code></td>
							<td>
								<span class="badge {STATUS_CLASS[invite.status]}">
									{label('invite_status', invite.status)}
								</span>
							</td>
							<td>{invite.email ?? m.admin_any_email()}</td>
							<td>{date(invite.expires_at)}</td>
							<td>{invite.used_by_email ?? (invite.used_at ? m.admin_deleted_user() : '–')}</td>
							<td class="nowrap">
								{#if invite.status === 'open'}
									<button type="button" class="small-btn" onclick={() => copy(invite)}>
										{copied === invite.id ? m.admin_copied() : m.admin_copy()}
									</button>
									<button type="button" class="small-btn danger" onclick={() => revoke(invite)}>
										{m.admin_revoke()}
									</button>
								{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</section>

<section class="card">
	<h2>{m.admin_users()}</h2>
	{#if !data.users.ok}
		<ErrorBox error={data.users.error} />
	{:else}
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>{m.profile_display_name()}</th>
						<th>{m.auth_email()}</th>
						<th>{m.admin_role()}</th>
						<th>{m.admin_since()}</th>
					</tr>
				</thead>
				<tbody>
					{#each data.users.data as user (user.id)}
						<tr>
							<td>{user.display_name ?? '–'}</td>
							<td>{user.email}</td>
							<td>
								<span class="badge {user.is_superuser ? 'accent' : ''}">
									{user.is_superuser ? m.admin_role_admin() : m.admin_role_user()}
								</span>
								{#if !user.is_active}<span class="badge warn">{m.admin_inactive()}</span>{/if}
							</td>
							<td>{date(user.created_at)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</section>

<style>
	.row {
		display: flex;
		flex-wrap: wrap;
		gap: 0.75rem;
		align-items: flex-end;
	}

	.row label {
		display: flex;
		flex-direction: column;
		gap: 0.2rem;
	}

	.new-code {
		background: var(--ok-soft);
		border-radius: var(--radius);
		padding: 0.5rem 0.75rem;
		margin: 0.75rem 0;
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
		align-items: center;
	}

	.code {
		font-size: 1.05rem;
		font-weight: 700;
		user-select: all;
	}

	.nowrap {
		white-space: nowrap;
	}
</style>
