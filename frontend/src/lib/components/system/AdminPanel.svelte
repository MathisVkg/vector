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
	import SegmentedControl from '#lib/components/ui/SegmentedControl.svelte';
	import { shownInvites } from '#lib/system/status.js';
	import { m } from '#lib/paraglide/messages.js';

	// Invites and users (TASK-014: in System, admins only). TASK-023: invite links (shown once:
	// only their hash is stored), revoking, reset links for a user, restoring a closed account.
	// TASK-024: System → People – users and invites as rows (nothing scrolls sideways), the
	// invite form in one row, the invites filtered Open (default) / All.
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
	let filter = $state<'open' | 'all'>('open');
	const listed = $derived(invites.ok ? shownInvites(invites.data, filter) : []);
	const STATE_CLASS = { active: 'ok', deletion_pending: 'warn', inactive: 'warn' } as const;

	function date(iso: string | null | undefined): string {
		return iso ? new Date(iso).toLocaleDateString() : '–';
	}
	/** "17/12" (day and month, the user's locale order) */
	function short(iso: string | null | undefined): string {
		return iso
			? new Date(iso).toLocaleDateString(undefined, { day: '2-digit', month: '2-digit' })
			: '–';
	}
	function inviteMeta(invite: InviteRead): string {
		if (invite.used_at) {
			return m.admin_invite_used_meta({
				who: invite.used_by_email ?? m.admin_deleted_user(),
				date: short(invite.used_at)
			});
		}
		if (invite.status === 'revoked')
			return m.admin_invite_revoked_meta({ date: short(invite.revoked_at) });
		if (invite.status === 'expired')
			return m.admin_invite_expired_meta({ date: short(invite.expires_at) });
		return m.admin_invite_expires_meta({ date: short(invite.expires_at) });
	}
	function userMeta(user: UserListItem): string {
		if ((user.state ?? 'active') === 'deletion_pending') {
			return m.admin_purge_on({ date: date(user.purge_after) });
		}
		return m.admin_user_meta({
			since: short(user.created_at),
			login: user.last_login_at ? dateTime(user.last_login_at) : m.admin_never()
		});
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

<section class="card" aria-labelledby="users-title">
	<h2 id="users-title">{m.admin_users()}</h2>
	{#if !users.ok}
		<ErrorBox error={users.error} />
	{:else}
		<ul class="list users">
			{#each users.data as user (user.id)}
				{@const state = user.state ?? 'active'}
				<li data-user={user.id}>
					<div class="item">
						<div class="who">
							<span class="name">
								{user.display_name ?? '–'}
								{#if user.is_superuser}<span class="badge accent">{m.admin_role_admin()}</span>{/if}
							</span>
							<span class="muted small email">{user.email}</span>
						</div>
						<div class="state">
							<span class="badge {STATE_CLASS[state]}">{label('admin_state', state)}</span>
							<span class="muted small">{userMeta(user)}</span>
						</div>
						<div class="act">
							{#if state === 'deletion_pending'}
								<button type="button" class="outline-accent" onclick={() => restore(user)}>
									<RotateCcw aria-hidden="true" />{m.admin_restore()}
								</button>
							{:else}
								<Button variant="ghost" onclick={() => resetLink(user)}>
									<KeyRound aria-hidden="true" />{m.admin_reset_link()}
								</Button>
							{/if}
						</div>
					</div>
					{#if shown?.kind === 'reset' && shown.who === user.email}{@render linkBox()}{/if}
				</li>
			{/each}
		</ul>
	{/if}
</section>

<section class="card" aria-labelledby="invite-title">
	<h2 id="invite-title">{m.admin_invite_someone()}</h2>
	<p class="muted small">{m.admin_invites_help()}</p>
	<form class="invite-form" onsubmit={create}>
		<label>
			<span>{m.admin_invite_email()}</span>
			<input type="email" placeholder={m.admin_invite_email_placeholder()} bind:value={email} />
		</label>
		<label>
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
</section>

<section class="card" aria-labelledby="invites-title">
	<div class="head">
		<h2 id="invites-title">{m.admin_invites()}</h2>
		<div class="filter">
			<SegmentedControl
				label={m.admin_invites_filter()}
				bind:value={filter}
				options={[
					{ value: 'open', label: m.admin_invites_open() },
					{ value: 'all', label: m.admin_invites_all() }
				]}
			/>
		</div>
	</div>
	{#if !invites.ok}
		<ErrorBox error={invites.error} />
	{:else if listed.length === 0}
		<p class="muted small">
			{filter === 'open' && invites.data.length ? m.admin_no_open_invites() : m.admin_no_invites()}
		</p>
	{:else}
		<ul class="list invites">
			{#each listed as invite (invite.id)}
				<li data-invite={invite.id}>
					<div class="item">
						<div class="who">
							<span class="name">{invite.email ?? m.admin_any_email()}</span>
							<span class="muted small">{invite.note ?? ''}</span>
						</div>
						<div class="state">
							<span class="badge {STATUS_CLASS[invite.status]}">
								{label('invite_status', invite.status)}
							</span>
							<span class="muted small">{inviteMeta(invite)}</span>
						</div>
						<div class="act">
							{#if invite.status === 'pending'}
								<IconButton label={m.admin_revoke()} onclick={() => revoke(invite)}>
									<Trash2 aria-hidden="true" />
								</IconButton>
							{/if}
						</div>
					</div>
				</li>
			{/each}
		</ul>
	{/if}
</section>

<style>
	h2 {
		margin: 0;
	}

	.card {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.card p {
		margin: 0;
	}

	.head {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2) var(--space-3);
	}

	.filter {
		width: 11rem;
	}

	.list {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	.list > li + li {
		border-top: 1px solid var(--border-subtle);
	}

	.item {
		display: grid;
		grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr) auto;
		gap: var(--space-2) var(--space-4);
		align-items: center;
		padding: var(--space-3) 0;
	}

	.who,
	.state {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 4px;
		min-width: 0;
	}

	.name {
		display: inline-flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
		font-weight: 600;
		overflow-wrap: anywhere;
	}

	.email,
	.state span {
		overflow-wrap: anywhere;
	}

	.act {
		justify-self: end;
	}

	/* phone: each row a small stacked block – name and state on one line, email, then the meta
	   and the action */
	@media (max-width: 599px) {
		.item {
			grid-template-columns: minmax(0, 1fr) auto;
			grid-template-areas:
				'who state'
				'meta act';
		}

		.who {
			grid-area: who;
		}

		.state {
			display: contents;
		}

		.state .badge {
			grid-area: state;
			justify-self: end;
			align-self: start;
		}

		.state .muted {
			grid-area: meta;
		}

		.act {
			grid-area: act;
		}
	}

	.outline-accent {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		min-height: 40px;
		padding: 0 var(--space-3);
		border: 1px solid var(--accent);
		border-radius: var(--radius-control);
		background: transparent;
		color: var(--accent);
		font: 600 14px var(--font);
		white-space: nowrap;
		cursor: pointer;
	}

	.outline-accent:hover {
		background: var(--accent-soft);
	}

	.outline-accent :global(svg) {
		width: 16px;
		height: 16px;
	}

	.invite-form {
		display: grid;
		grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto;
		gap: var(--space-3);
		align-items: end;
	}

	@media (max-width: 599px) {
		.invite-form {
			grid-template-columns: minmax(0, 1fr);
		}
	}

	.invite-form label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-width: 0;
	}

	.new-link {
		background: var(--accent-soft);
		border: 1px solid var(--accent);
		border-radius: var(--radius-control);
		padding: var(--space-2) var(--space-3);
		margin: 0 0 var(--space-3);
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
</style>
