<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { ApiError, api } from '#lib/api/client.js';
	import type { InviteRead, UserListItem } from '#lib/api/types.js';
	import type { Result } from '#lib/api/client.js';
	import { Copy, Trash2 } from '@lucide/svelte';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import IconButton from '#lib/components/ui/IconButton.svelte';
	import { label } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';

	// Invites and users (TASK-014: moved from the Admin page into System, admins only).
	let { invites, users }: { invites: Result<InviteRead[]>; users: Result<UserListItem[]> } =
		$props();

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

<section class="card">
	<h2>{m.admin_invites()}</h2>
	<p class="muted small">{m.admin_invites_help()}</p>
	<form class="row" onsubmit={create}>
		<label class="grow">
			<span>{m.admin_invite_email()}</span>
			<input type="email" placeholder={m.admin_invite_email_placeholder()} bind:value={email} />
		</label>
		<Button type="submit" variant="primary">{m.admin_create_invite()}</Button>
	</form>
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{#if created}
		<div class="new-code" role="status">
			{m.admin_new_code()} <code class="code">{created.code}</code>
			<Button variant="ghost" onclick={() => copy(created!)}>
				<Copy aria-hidden="true" />{copied === created.id ? m.admin_copied() : m.admin_copy()}
			</Button>
		</div>
	{/if}

	{#if !invites.ok}
		<ErrorBox error={invites.error} />
	{:else if invites.data.length === 0}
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
					{#each invites.data as invite (invite.id)}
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
									<IconButton
										label={copied === invite.id ? m.admin_copied() : m.admin_copy()}
										active={copied === invite.id}
										onclick={() => copy(invite)}
									>
										<Copy aria-hidden="true" />
									</IconButton>
									<IconButton label={m.admin_revoke()} onclick={() => revoke(invite)}>
										<Trash2 aria-hidden="true" />
									</IconButton>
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
	{#if !users.ok}
		<ErrorBox error={users.error} />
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
					{#each users.data as user (user.id)}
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
	section + section {
		margin-top: var(--space-4);
	}

	h2 {
		margin-top: 0;
	}

	.row {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-3);
		align-items: flex-end;
	}

	.row label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.new-code {
		background: var(--accent-soft);
		border: 1px solid var(--accent);
		border-radius: var(--radius-control);
		padding: var(--space-2) var(--space-3);
		margin: var(--space-3) 0;
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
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
