<script lang="ts">
	// TASK-024: Profile → Account. Your details (name, email, time zone), Security (change the
	// password, log out other devices), your data and the app, System (admins), closing the
	// account (kept last, apart), Log out.
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { untrack } from 'svelte';
	import {
		ChevronRight,
		Download,
		KeyRound,
		LogOut,
		MonitorSmartphone,
		Smartphone
	} from '@lucide/svelte';
	import { errorMessage } from '../../api/errors.js';
	import { ApiError, api, clearCaches } from '../../api/client.js';
	import type { Me } from '../../api/types.js';
	import { m } from '../../paraglide/messages.js';
	import { logout as endSession } from '../../session.js';
	import Button from '../ui/Button.svelte';
	import Card from '../ui/Card.svelte';
	import Sheet from '../ui/Sheet.svelte';

	let { me }: { me: Me } = $props();

	// --- your details --------------------------------------------------------------------------
	let details = $state(
		untrack(() => ({
			display_name: me.profile.display_name ?? '',
			timezone: me.profile.timezone ?? ''
		}))
	);
	let detailsMsg = $state<{ ok: boolean; text: string } | null>(null);

	/** TASK-017: the browser's list of zones (the profile's own first when missing). */
	function timezones(current: string): string[] {
		const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
		const all = intl.supportedValuesOf?.('timeZone') ?? ['Europe/Brussels', 'UTC'];
		return current && !all.includes(current) ? [current, ...all] : all;
	}

	async function saveDetails(event: SubmitEvent) {
		event.preventDefault();
		detailsMsg = null;
		try {
			await api.updateProfile({
				display_name: details.display_name.trim(),
				...(details.timezone ? { timezone: details.timezone } : {})
			});
			detailsMsg = { ok: true, text: m.common_saved() };
			await invalidate('app:auth'); // the name in the top bar
		} catch (err) {
			detailsMsg = { ok: false, text: errorMessage(err) };
		}
	}

	// --- security ------------------------------------------------------------------------------
	let open = $state<'password' | 'homescreen' | null>(null);
	const toggle = (what: 'password' | 'homescreen') => (open = open === what ? null : what);

	let pw = $state({ current: '', next: '', repeat: '' });
	let pwMsg = $state<{ ok: boolean; text: string } | null>(null);
	let pwBusy = $state(false);

	async function changePassword(event: SubmitEvent) {
		event.preventDefault();
		pwMsg = null;
		if (pw.next.length < 10) {
			pwMsg = { ok: false, text: m.register_password_short({ n: '10' }) };
			return;
		}
		if (pw.next !== pw.repeat) {
			pwMsg = { ok: false, text: m.register_password_mismatch() };
			return;
		}
		pwBusy = true;
		try {
			await api.changePassword(pw.current, pw.next);
			pw = { current: '', next: '', repeat: '' };
			pwMsg = { ok: true, text: m.password_changed() };
		} catch (err) {
			pwMsg = { ok: false, text: errorMessage(err) };
		} finally {
			pwBusy = false;
		}
	}

	let othersMsg = $state<{ ok: boolean; text: string } | null>(null);
	let othersBusy = $state(false);
	async function logoutOthers() {
		if (!confirm(m.account_logout_others_confirm())) return;
		othersMsg = null;
		othersBusy = true;
		try {
			const { ended } = await api.logoutOthers();
			othersMsg = {
				ok: true,
				text:
					ended === 0
						? m.account_logout_others_none()
						: m.account_logout_others_done({ n: String(ended) })
			};
		} catch (err) {
			othersMsg = { ok: false, text: errorMessage(err) };
		} finally {
			othersBusy = false;
		}
	}

	// --- closing the account -------------------------------------------------------------------
	let deleteOpen = $state(false);
	let deletePassword = $state('');
	let deleteMsg = $state<string | null>(null);
	let deleting = $state(false);

	function openDelete() {
		deletePassword = '';
		deleteMsg = null;
		deleteOpen = true;
	}

	async function deleteAccount(event: SubmitEvent) {
		event.preventDefault();
		deleteMsg = null;
		deleting = true;
		try {
			await api.deleteAccount(deletePassword);
			deleteOpen = false;
			clearCaches();
			await invalidate('app:auth');
			await goto(resolve('/login'));
		} catch (err) {
			deleteMsg =
				err instanceof ApiError && err.detail === 'PASSWORD_INCORRECT'
					? m.data_delete_wrong_password()
					: errorMessage(err);
		} finally {
			deleting = false;
		}
	}

	let loggingOut = $state(false);
	async function logout() {
		loggingOut = true;
		await endSession();
		loggingOut = false;
	}
</script>

<Card>
	<h2>{m.account_details()}</h2>
	<form class="fields" onsubmit={saveDetails}>
		<label>
			<span>{m.profile_display_name()}</span>
			<input type="text" maxlength="80" required bind:value={details.display_name} />
		</label>
		<label>
			<span>{m.auth_email()}</span>
			<input type="email" value={me.email} readonly aria-readonly="true" class="readonly" />
		</label>
		<label>
			<span>{m.profile_timezone()}</span>
			<select bind:value={details.timezone}>
				{#each timezones(details.timezone) as tz (tz)}
					<option value={tz}>{tz}</option>
				{/each}
			</select>
			<small class="muted">{m.profile_timezone_help()}</small>
		</label>
		<div class="actions">
			<Button type="submit" variant="primary">{m.common_save()}</Button>
			{#if detailsMsg}
				<p class={detailsMsg.ok ? 'ok-text' : 'form-error'} role="status">{detailsMsg.text}</p>
			{/if}
		</div>
	</form>
</Card>

<Card>
	<h2>{m.account_security()}</h2>
	<ul class="rows">
		<li>
			<button
				type="button"
				class="row"
				aria-expanded={open === 'password'}
				aria-controls="pw-form"
				onclick={() => toggle('password')}
			>
				<KeyRound aria-hidden="true" />
				<span class="text">
					<span>{m.account_change_password()}</span>
					<small class="muted">{m.account_password_note()}</small>
				</span>
				<ChevronRight aria-hidden="true" class="chev" />
			</button>
			{#if open === 'password'}
				<form id="pw-form" class="pw" onsubmit={changePassword}>
					<!-- the account name, for password managers -->
					<input
						class="visually-hidden"
						type="email"
						autocomplete="username"
						value={me.email}
						readonly
						tabindex="-1"
						aria-hidden="true"
					/>
					<label>
						<span>{m.password_current()}</span>
						<input
							type="password"
							autocomplete="current-password"
							required
							bind:value={pw.current}
						/>
					</label>
					<label>
						<span>{m.password_new()}</span>
						<input
							type="password"
							autocomplete="new-password"
							required
							minlength="10"
							bind:value={pw.next}
						/>
						<small class="muted">{m.register_password_hint({ n: '10' })}</small>
					</label>
					<label>
						<span>{m.password_repeat()}</span>
						<input type="password" autocomplete="new-password" required bind:value={pw.repeat} />
					</label>
					<div class="actions">
						<Button type="submit" disabled={pwBusy}>{m.password_submit()}</Button>
						{#if pwMsg}
							<p class={pwMsg.ok ? 'ok-text' : 'form-error'} role="status">{pwMsg.text}</p>
						{/if}
					</div>
				</form>
			{/if}
		</li>
		<li>
			<button
				type="button"
				class="row"
				data-action="logout-others"
				disabled={othersBusy}
				onclick={logoutOthers}
			>
				<MonitorSmartphone aria-hidden="true" />
				<span class="text">
					<span>{m.account_logout_others()}</span>
					<small class="muted">{m.account_logout_others_note()}</small>
				</span>
				<ChevronRight aria-hidden="true" class="chev" />
			</button>
			{#if othersMsg}
				<p class="row-msg {othersMsg.ok ? 'ok-text' : 'form-error'}" role="status">
					{othersMsg.text}
				</p>
			{/if}
		</li>
	</ul>
</Card>

<Card>
	<h2>{m.account_data_app()}</h2>
	<ul class="rows">
		<li>
			<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- an API download, not a page -->
			<a class="row" href={api.exportZipUrl} download>
				<Download aria-hidden="true" />
				<span class="text">
					<span>{m.data_export()}</span>
					<small class="muted">{m.data_export_help()}</small>
				</span>
				<ChevronRight aria-hidden="true" class="chev" />
			</a>
		</li>
		<li>
			<button
				type="button"
				class="row"
				aria-expanded={open === 'homescreen'}
				onclick={() => toggle('homescreen')}
			>
				<Smartphone aria-hidden="true" />
				<span class="text">
					<span>{m.homescreen_title()}</span>
					<small class="muted">{m.account_homescreen_note()}</small>
				</span>
				<ChevronRight aria-hidden="true" class="chev" />
			</button>
			{#if open === 'homescreen'}
				<ul class="plain small">
					<li>{m.homescreen_iphone()}</li>
					<li>{m.homescreen_android()}</li>
				</ul>
			{/if}
		</li>
	</ul>
</Card>

{#if me.is_superuser}
	<Card>
		<ul class="rows">
			<li>
				<a class="row" href={resolve('/system')} data-admin-link>
					<span class="badge accent">{m.admin_role_admin()}</span>
					<span class="text">
						<span>{m.nav_system()}</span>
						<small class="muted">{m.account_system_note()}</small>
					</span>
					<ChevronRight aria-hidden="true" class="chev" />
				</a>
			</li>
		</ul>
	</Card>
{/if}

<Card class="danger-card">
	<h2>{m.data_delete()}</h2>
	<p class="small muted">{m.data_delete_help()}</p>
	<div>
		<button type="button" class="danger-outline" onclick={openDelete}>
			{m.data_delete_open()}
		</button>
	</div>
</Card>

<div>
	<Button onclick={logout} disabled={loggingOut}>
		<LogOut aria-hidden="true" />{m.nav_logout()}
	</Button>
</div>

<Sheet bind:open={deleteOpen} title={m.data_delete_title()}>
	<form class="del" onsubmit={deleteAccount}>
		<p>{m.data_delete_text()}</p>
		<p class="small muted">{m.data_delete_steps()}</p>
		<label>
			<span>{m.data_delete_password()}</span>
			<input type="password" autocomplete="current-password" required bind:value={deletePassword} />
		</label>
		{#if deleteMsg}<p class="form-error" role="alert">{deleteMsg}</p>{/if}
		<div class="del-actions">
			<Button type="button" onclick={() => (deleteOpen = false)}>{m.data_delete_cancel()}</Button>
			<Button type="submit" variant="danger" disabled={deleting}>
				{m.data_delete_confirm_button()}
			</Button>
		</div>
	</form>
</Sheet>

<style>
	h2 {
		margin: 0;
	}

	.fields,
	.pw,
	.del {
		display: grid;
		gap: var(--space-3);
	}

	.fields,
	.pw {
		max-width: 420px;
	}

	.fields label,
	.pw label,
	.del label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.readonly {
		color: var(--muted);
	}

	.pw {
		padding: var(--space-2) 0 var(--space-3) 34px;
	}

	.actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-3);
	}

	.actions p,
	.del p {
		margin: 0;
	}

	.del-actions {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		justify-content: flex-end;
	}

	.rows {
		list-style: none;
		margin: 0 -18px;
		padding: 0;
	}

	.rows > li + li {
		border-top: 1px solid var(--border-subtle);
	}

	.row {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		width: 100%;
		min-height: 56px;
		padding: var(--space-2) 18px;
		background: none;
		border: 0;
		border-radius: 0;
		color: var(--text);
		text-decoration: none;
		font: inherit;
		font-size: 15px;
		text-align: left;
		cursor: pointer;
	}

	.row:hover {
		background: var(--surface-2);
		color: var(--text);
	}

	.row .text {
		flex: 1;
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}

	.row :global(svg) {
		width: 18px;
		height: 18px;
		flex: none;
		color: var(--text-2);
	}

	.row :global(.chev) {
		width: 16px;
		height: 16px;
		color: var(--faint);
		transition: transform 0.15s;
	}

	.row[aria-expanded='true'] :global(.chev) {
		transform: rotate(90deg);
	}

	.row-msg {
		margin: 0;
		padding: 0 18px var(--space-3) 52px;
	}

	ul.plain {
		margin: 0;
		padding: 0 18px var(--space-3) calc(52px + 1.1em);
		display: grid;
		gap: var(--space-1);
	}

	:global(.ui-card.danger-card) {
		margin-top: var(--space-4);
		border-color: var(--warn);
	}

	.danger-outline {
		min-height: 40px;
		padding: 0 var(--space-4);
		border: 1px solid var(--warn);
		border-radius: var(--radius-control);
		background: transparent;
		color: var(--warn);
		font: 600 14px var(--font);
		cursor: pointer;
	}

	.danger-outline:hover {
		background: var(--warn-soft);
	}
</style>
