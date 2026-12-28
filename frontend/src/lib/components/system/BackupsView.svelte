<script lang="ts">
	// TASK-027: System → Services → Backups → Manage backups (admins only). The list of backups,
	// "Back up now", download (with the password), deleting a manual copy and the restore check.
	// The backup service does the work: the page asks, then looks every 3 s until it is done.
	// There is no restore button: restoring stays a manual step.
	import { onMount } from 'svelte';
	import { invalidate } from '$app/navigation';
	import { ArrowLeft, Download, LoaderCircle, Trash2 } from '@lucide/svelte';
	import { api, ApiError } from '#lib/api/client.js';
	import { errorMessage } from '#lib/api/errors.js';
	import type { BackupAction, BackupItem, BackupsRead } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import RestoreCheckLine from '#lib/components/system/RestoreCheckLine.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import Sheet from '#lib/components/ui/Sheet.svelte';
	import { message } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { requestState, size } from '#lib/system/status.js';

	let { backHref, initial = null }: { backHref: string; initial?: BackupsRead | null } = $props();

	const POLL_MS = 3000;

	// svelte-ignore state_referenced_locally
	let read = $state<BackupsRead | null>(initial);
	let loadError = $state<ApiError | null>(null);
	let note = $state('');
	let sending = $state(false);
	/** the page's own request, until its result is known */
	let asked = $state<{ id: string; action: BackupAction } | null>(null);
	let result = $state<{ ok: boolean; text: string } | null>(null);

	let replaceOpen = $state(false);
	let deleteOpen = $state(false);
	let downloadOpen = $state(false);
	let chosen = $state<BackupItem | null>(null);
	let password = $state('');
	let downloading = $state(false);
	let downloadError = $state<string | null>(null);

	let timer: ReturnType<typeof setTimeout> | undefined;
	let gone = 0; // looks in a row without a job and without a result
	let left = false;

	const status = $derived(read?.status ?? null);
	const plan = $derived(status?.schedule);
	const action = $derived(asked?.action ?? read?.busy?.action ?? 'backup');
	const busy = $derived(sending || asked !== null || !!read?.busy);
	const blocked = $derived(busy || read?.service === 'off');
	const progress = $derived.by(() => {
		if (!busy) return null;
		if (read?.busy?.state === 'running') return message(`backups_running_${read.busy.action}`);
		return m.backups_waiting();
	});

	const when = (iso: string | null | undefined) =>
		iso
			? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
			: '–';

	onMount(() => {
		void look();
		return () => {
			left = true;
			clearTimeout(timer);
		};
	});

	async function look() {
		clearTimeout(timer);
		let next: BackupsRead | null = null;
		try {
			next = await api.backups();
			loadError = null;
		} catch (err) {
			if (!(err instanceof ApiError)) throw err;
			loadError = err;
		}
		if (left) return;
		if (next) {
			const wasBusy = !!read?.busy;
			read = next;
			if (asked) settle(asked, next);
			else if (wasBusy && !next.busy) void invalidate('app:admin'); // the nightly one is done
		}
		// a failed look is tried again while something runs
		if (asked || read?.busy) timer = setTimeout(() => void look(), POLL_MS);
	}

	/** What became of the page's own request. */
	function settle(own: { id: string; action: BackupAction }, next: BackupsRead) {
		const state = requestState(own.id, next);
		if (state === 'busy') {
			gone = 0;
			return;
		}
		if (state === 'gone' && next.service !== 'silent' && ++gone < 3) return;
		asked = null;
		gone = 0;
		if (state === 'ok') {
			result = { ok: true, text: message(`backups_done_${own.action}`) };
			if (own.action === 'backup') note = '';
		} else if (state === 'failed') {
			const error = next.last_request?.error ?? '';
			result = { ok: false, text: message(`backups_error_${own.action}`, { error }) };
		} else {
			// silent: the page says so on its own line
			result = next.service === 'silent' ? null : { ok: false, text: m.backups_gone() };
		}
		void invalidate('app:admin'); // the Overview tile and the Services card
	}

	async function ask(kind: BackupAction, send: () => Promise<{ id: string }>) {
		sending = true;
		result = null;
		try {
			const { id } = await send();
			asked = { id, action: kind };
			gone = 0;
		} catch (err) {
			result = { ok: false, text: errorMessage(err) };
		} finally {
			sending = false;
		}
		await look();
	}

	function backUp(event: SubmitEvent) {
		event.preventDefault();
		if (blocked) return;
		if (read?.replaces.length) replaceOpen = true;
		else void ask('backup', () => api.backUpNow(note.trim(), []));
	}

	function backUpReplacing() {
		const ids = (read?.replaces ?? []).map((b) => b.id);
		replaceOpen = false;
		void ask('backup', () => api.backUpNow(note.trim(), ids));
	}

	function askDelete(item: BackupItem) {
		chosen = item;
		deleteOpen = true;
	}

	function remove() {
		const id = chosen?.id;
		deleteOpen = false;
		if (id) void ask('delete', () => api.deleteBackup(id));
	}

	function askDownload(item: BackupItem) {
		chosen = item;
		password = '';
		downloadError = null;
		downloadOpen = true;
	}

	async function download(event: SubmitEvent) {
		event.preventDefault();
		if (!chosen || downloading) return;
		const { id } = chosen;
		downloading = true;
		downloadError = null;
		try {
			const url = URL.createObjectURL(await api.downloadBackup(id, password));
			const link = document.createElement('a');
			link.href = url;
			link.download = `${id.split('/')[1]}.dump`;
			link.click();
			setTimeout(() => URL.revokeObjectURL(url), 60_000);
			downloadOpen = false;
		} catch (err) {
			downloadError = errorMessage(err);
		} finally {
			downloading = false;
			password = '';
		}
	}
</script>

<div class="top">
	<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- the page resolved it -->
	<a class="back" href={backHref}><ArrowLeft aria-hidden="true" />{m.backups_back()}</a>
	<h2>{m.backups_title()}</h2>
</div>

{#if !read}
	{#if loadError}
		<ErrorBox error={loadError} />
	{:else}
		<p class="muted" role="status">{m.backups_loading()}</p>
	{/if}
{:else if !read.configured}
	<section class="card"><p class="muted small">{m.backups_off()}</p></section>
{:else}
	<section class="card" aria-label={m.backups_now()}>
		<dl class="fields">
			<dt>{m.status_backup()}</dt>
			<dd>
				{#if status?.status === 'ok'}
					<span class="badge ok">{m.backups_ok()}</span>
					{m.status_backup_ok({ time: when(status.time), size: size(status.size_bytes) })}
				{:else if status?.status === 'error'}
					<span class="badge danger">
						{m.status_backup_failed({ time: when(status.time), message: status.message ?? '' })}
					</span>
				{:else if status?.status === 'none'}
					<span class="badge warn">{m.status_backup_none()}</span>
				{:else}
					<span class="badge danger">{m.status_backup_unreadable()}</span>
				{/if}
			</dd>
			{#if plan}
				<dt>{m.backups_schedule()}</dt>
				<dd>
					{m.backups_schedule_value({ time: plan.time, tz: plan.tz })}
					{#if plan.next_run}
						<span class="muted small">· {m.backups_next({ time: when(plan.next_run) })}</span>
					{/if}
				</dd>
				<dt>{m.backups_kept()}</dt>
				<dd>
					{m.backups_kept_value({
						daily: String(plan.keep_daily),
						weekly: String(plan.keep_weekly),
						manual: String(plan.keep_manual)
					})}
				</dd>
			{/if}
		</dl>

		<form class="now" onsubmit={backUp}>
			<label>
				<span>{m.backups_note()}</span>
				<input
					type="text"
					maxlength="120"
					autocomplete="off"
					placeholder={m.backups_note_hint()}
					disabled={blocked}
					bind:value={note}
				/>
			</label>
			<Button type="submit" variant="primary" disabled={blocked}>
				{#if busy && action === 'backup'}
					<LoaderCircle class="spin" aria-hidden="true" />
				{/if}
				{m.backups_now()}
			</Button>
		</form>

		<div class="live" aria-live="polite">
			{#if progress}
				<p class="small progress">
					<LoaderCircle class="spin" aria-hidden="true" />{progress}
				</p>
			{:else if result}
				<p class="small" class:form-error={!result.ok}>{result.text}</p>
			{:else if read.service === 'off'}
				<p class="small muted">{m.backups_off_actions()}</p>
			{:else if read.service === 'silent'}
				<p class="small form-error">{m.backups_silent()}</p>
			{/if}
		</div>
	</section>

	<section class="card" aria-labelledby="check-title">
		<h3 id="check-title">{m.backups_check()}</h3>
		<p class="check"><RestoreCheckLine check={status?.restore_check} /></p>
		<p class="small muted">{m.backups_check_text()}</p>
		<div>
			<Button disabled={blocked} onclick={() => ask('restore_check', api.runRestoreCheck)}>
				{m.backups_check_run()}
			</Button>
		</div>
	</section>

	<section class="card" aria-labelledby="all-title">
		<h3 id="all-title">{m.backups_all()}</h3>
		{#if !read.items.length}
			<p class="muted small">{m.backups_empty()}</p>
		{:else}
			<ul class="list">
				{#each read.items as b (b.id)}
					<li class="item">
						<div class="what">
							<span class="name">
								{when(b.created_at)}
								<span class="badge">{message(`backups_kind_${b.kind}`)}</span>
								{#if !b.ok}<span class="badge danger">{m.backups_failed()}</span>{/if}
							</span>
							{#if b.note}<span class="note">{b.note}</span>{/if}
							<span class="small muted">
								{#if b.ok}
									{size(b.size)}{b.duration_s !== null
										? ` · ${m.backups_seconds({ n: String(b.duration_s) })}`
										: ''}
								{:else}
									{b.error ?? ''}
								{/if}
							</span>
							{#if b.ok && !b.downloadable}
								<span class="small muted">{m.backups_not_readable()}</span>
							{/if}
						</div>
						<div class="act">
							{#if b.downloadable}
								<Button
									onclick={() => askDownload(b)}
									aria-label={m.backups_download_of({ time: when(b.created_at) })}
								>
									<Download aria-hidden="true" />{m.backups_download()}
								</Button>
							{/if}
							{#if b.deletable && b.ok}
								<Button
									variant="ghost"
									disabled={blocked}
									onclick={() => askDelete(b)}
									aria-label={m.backups_delete_of({ time: when(b.created_at) })}
								>
									<Trash2 aria-hidden="true" />{m.backups_delete()}
								</Button>
							{/if}
						</div>
					</li>
				{/each}
			</ul>
		{/if}
		<p class="small muted">{m.backups_restore_hint()}</p>
	</section>
{/if}

{#snippet facts(b: BackupItem)}
	<p class="facts">
		<strong>{when(b.created_at)}</strong> · {size(b.size)}{b.note ? ` · ${b.note}` : ''}
	</p>
{/snippet}

<Sheet bind:open={replaceOpen} title={m.backups_replace_title()}>
	<div class="ask">
		<p>{m.backups_replace_text({ keep: String(plan?.keep_manual ?? 5) })}</p>
		{#each read?.replaces ?? [] as b (b.id)}{@render facts(b)}{/each}
		<div class="ask-actions">
			<Button onclick={() => (replaceOpen = false)}>{m.common_cancel()}</Button>
			<Button variant="primary" onclick={backUpReplacing}>{m.backups_replace_confirm()}</Button>
		</div>
	</div>
</Sheet>

<Sheet bind:open={deleteOpen} title={m.backups_delete_title()}>
	<div class="ask">
		{#if chosen}{@render facts(chosen)}{/if}
		<p>{m.backups_delete_text()}</p>
		<div class="ask-actions">
			<Button onclick={() => (deleteOpen = false)}>{m.common_cancel()}</Button>
			<Button variant="danger" onclick={remove}>{m.backups_delete()}</Button>
		</div>
	</div>
</Sheet>

<Sheet bind:open={downloadOpen} title={m.backups_download_title()}>
	<form class="ask" onsubmit={download}>
		{#if chosen}{@render facts(chosen)}{/if}
		<p>{m.backups_download_text()}</p>
		<label>
			<span>{m.backups_password()}</span>
			<input type="password" autocomplete="current-password" required bind:value={password} />
		</label>
		{#if downloadError}<p class="form-error" role="alert">{downloadError}</p>{/if}
		<div class="ask-actions">
			<Button onclick={() => (downloadOpen = false)}>{m.common_cancel()}</Button>
			<Button type="submit" variant="primary" disabled={downloading}>
				{downloading ? m.backups_downloading() : m.backups_download()}
			</Button>
		</div>
	</form>
</Sheet>

<style>
	h2,
	h3 {
		margin: 0;
	}

	.back {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		min-height: 44px;
		color: var(--muted);
		font-size: 14px;
		text-decoration: none;
	}

	.back:hover {
		color: var(--text);
	}

	.back :global(svg),
	.progress :global(svg) {
		width: 16px;
		height: 16px;
		flex: none;
	}

	.card,
	.ask {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.card p,
	.ask p {
		margin: 0;
	}

	dd,
	.facts {
		overflow-wrap: anywhere;
	}

	label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-width: 0;
	}

	.now {
		display: grid;
		grid-template-columns: minmax(0, 24rem) auto;
		justify-content: start;
		gap: var(--space-3);
		align-items: end;
	}

	.live:empty {
		display: none;
	}

	.progress {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.now :global(.spin),
	.live :global(.spin) {
		animation: backup-spin 1s linear infinite;
	}

	@keyframes -global-backup-spin {
		to {
			transform: rotate(360deg);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.now :global(.spin),
		.live :global(.spin) {
			animation: none;
		}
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
		grid-template-columns: minmax(0, 1fr) auto;
		gap: var(--space-2) var(--space-4);
		align-items: center;
		padding: var(--space-3) 0;
	}

	.what {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 4px;
		min-width: 0;
		overflow-wrap: anywhere;
	}

	.name {
		display: inline-flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
		font-weight: 600;
	}

	.act {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		justify-content: flex-end;
	}

	.ask-actions {
		display: flex;
		flex-wrap: wrap;
		justify-content: flex-end;
		gap: var(--space-2);
	}

	/* phone: the field above its button, a backup above its actions */
	@media (max-width: 599px) {
		.now,
		.item {
			grid-template-columns: minmax(0, 1fr);
		}

		.act {
			justify-content: flex-start;
		}
	}
</style>
