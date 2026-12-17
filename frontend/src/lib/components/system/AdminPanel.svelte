<script lang="ts">
	import { errorMessage } from '../../api/errors.js';
	import { invalidate } from '$app/navigation';
	import { api } from '#lib/api/client.js';
	import type { InviteRead, LinkRead, UserListItem } from '#lib/api/types.js';
	import type { Result } from '#lib/api/client.js';
	import { Copy, KeyRound, RotateCcw, Trash2 } from '@lucide/svelte';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import IconButton from '#lib/components/ui/IconButton.svelte';
	import { fullLink } from '#lib/accounts.js';
	import { label } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';

	// Invites and users (TASK-014: in System, admins only). TASK-023: invite links (shown once:
	// only their hash is stored), revoking, reset links for a user, restoring a closed account.
	let { invites, users }: { invites: Result<InviteRead[]>; users: Result<UserListItem[]> } =
		$props();

	let email = $state('');
	let note = $state('');
	let error = $state<string | null>(null);
	let copied = $state<string | null>(null);
	// the newest link, shown once (an invite, or a reset link for one user)
	let shown = $state<{
		kind: 'invite' | 'reset';
		text: string;
		who: string;
		link: LinkRead;
		emailed?: string; // TASK-023 phase 2: the address the link was also mailed to
	} | null>(null);

	const STATUS_CLASS = { pending: 'ok', used: '', expired: 'warn', revoked: 'warn' } as const;
	const STATE_CLASS = { active: 'ok', deletion_pending: 'warn', inactive: 'warn' } as const;

	function date(iso: string | null | undefined): string {
		return iso ? new Date(iso).toLocaleDateString() : '–';
	}
	function dateTime(iso: string | null | undefined): string {
		return iso
			? new Date(iso).toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })
			: m.admin_never();
	}

	async function create(event: SubmitEvent) {
		event.preventDefault();
		error = null;
		try {
			const created = await api.createInvite(email.trim() || null, note.trim() || null);
			shown = {
				kind: 'invite',
				text: fullLink(created.link, location.origin),
				who: created.note ?? created.email ?? '',
				link: created.link,
				...(created.emailed && created.email ? { emailed: created.email } : {})
			};
			email = '';
			note = '';
			await invalidate('app:admin');
		} catch (err) {
			error = errorMessage(err);
		}
	}

	async function copy(text: string) {
		try {
			await navigator.clipboard.writeText(text);
			copied = text;
			setTimeout(() => (copied = null), 2000);
		} catch {
			// clipboard needs HTTPS or localhost on some browsers: the link is shown to copy by hand
			copied = null;
		}
	}

	async function revoke(invite: InviteRead) {
		if (!confirm(m.admin_revoke_confirm())) return;
		try {
			await api.revokeInvite(invite.id);
			await invalidate('app:admin');
		} catch (err) {
			error = errorMessage(err);
		}
	}

	async function resetLink(user: UserListItem) {
		error = null;
		try {
			const link = await api.resetLink(user.id);
			shown = { kind: 'reset', text: fullLink(link, location.origin), who: user.email, link };
		} catch (err) {
			error = errorMessage(err);
		}
	}

	async function restore(user: UserListItem) {
		if (!confirm(m.admin_restore_confirm())) return;
		error = null;
		try {
			await api.restoreUser(user.id);
			await invalidate('app:admin');
		} catch (err) {
			error = errorMessage(err);
		}
	}
</script>

{#snippet linkBox()}
	{#if shown}
		<div class="new-link" role="status">
			<p>
				{shown.kind === 'invite'
					? m.admin_new_link()
					: m.admin_reset_link_for({ email: shown.who })}
			</p>
			{#if shown.emailed}
				<p class="small">{m.admin_invite_emailed({ email: shown.emailed })}</p>
			{/if}
			<code class="link">{shown.text}</code>
			<div class="link-row">
				<Button variant="ghost" onclick={() => copy(shown!.text)}>
					<Copy aria-hidden="true" />{copied === shown.text ? m.admin_copied() : m.admin_copy()}
				</Button>
				<small class="muted">
					{m.admin_link_expires({ date: dateTime(shown.link.expires_at) })}
				</small>
			</div>
		</div>
	{/if}
{/snippet}

<section class="card">
	<h2>{m.admin_invites()}</h2>
	<p class="muted small">{m.admin_invites_help()}</p>
	<form class="row" onsubmit={create}>
		<label class="grow">
			<span>{m.admin_invite_email()}</span>
			<input type="email" placeholder={m.admin_invite_email_placeholder()} bind:value={email} />
		</label>
		<label class="grow">
			<span>{m.admin_invite_note()}</span>
			<input
				type="text"
				maxlength="80"
				placeholder={m.admin_invite_note_placeholder()}
				bind:value={note}
			/>
		</label>
		<Button type="submit" variant="primary">{m.admin_create_invite()}</Button>
	</form>
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{#if shown?.kind === 'invite'}{@render linkBox()}{/if}

	{#if !invites.ok}
		<ErrorBox error={invites.error} />
	{:else if invites.data.length === 0}
		<p class="muted">{m.admin_no_invites()}</p>
	{:else}
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>{m.admin_note()}</th>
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
							<td>{invite.note ?? '–'}</td>
							<td>
								<span class="badge {STATUS_CLASS[invite.status]}">
									{label('invite_status', invite.status)}
								</span>
							</td>
							<td>{invite.email ?? m.admin_any_email()}</td>
							<td>{date(invite.expires_at)}</td>
							<td>
								{#if invite.used_at}
									{invite.used_by_email ?? m.admin_deleted_user()}
									<small class="muted">· {date(invite.used_at)}</small>
								{:else}
									–
								{/if}
							</td>
							<td class="nowrap">
								{#if invite.status === 'pending'}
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
	{#if shown?.kind === 'reset'}{@render linkBox()}{/if}
	{#if !users.ok}
		<ErrorBox error={users.error} />
	{:else}
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>{m.profile_display_name()}</th>
						<th>{m.auth_email()}</th>
						<th>{m.admin_created()}</th>
						<th>{m.admin_last_login()}</th>
						<th>{m.admin_state()}</th>
						<th><span class="visually-hidden">{m.admin_actions()}</span></th>
					</tr>
				</thead>
				<tbody>
					{#each users.data as user (user.id)}
						{@const state = user.state ?? 'active'}
						<tr>
							<td>
								{user.display_name ?? '–'}
								{#if user.is_superuser}<span class="badge accent">{m.admin_role_admin()}</span>{/if}
							</td>
							<td>{user.email}</td>
							<td>{date(user.created_at)}</td>
							<td>{dateTime(user.last_login_at)}</td>
							<td>
								<span class="badge {STATE_CLASS[state]}">{label('admin_state', state)}</span>
								{#if state === 'deletion_pending'}
									<small class="muted">{m.admin_purge_on({ date: date(user.purge_after) })}</small>
								{/if}
							</td>
							<td class="nowrap">
								{#if state === 'deletion_pending'}
									<Button variant="ghost" onclick={() => restore(user)}>
										<RotateCcw aria-hidden="true" />{m.admin_restore()}
									</Button>
								{:else}
									<Button variant="ghost" onclick={() => resetLink(user)}>
										<KeyRound aria-hidden="true" />{m.admin_reset_link()}
									</Button>
								{/if}
							</td>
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

	.new-link {
		background: var(--accent-soft);
		border: 1px solid var(--accent);
		border-radius: var(--radius-control);
		padding: var(--space-2) var(--space-3);
		margin: var(--space-3) 0;
	}

	.new-link p {
		margin: 0 0 var(--space-2);
	}

	.link {
		display: block;
		font-size: 0.9rem;
		word-break: break-all;
		user-select: all;
	}

	.link-row {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		align-items: center;
		margin-top: var(--space-2);
	}

	.nowrap {
		white-space: nowrap;
	}
</style>
