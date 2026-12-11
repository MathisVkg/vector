<script lang="ts">
	// TASK-020: the running app on the System page – version, how this browser reaches it
	// (checks the proxy setup), Cloudflare Access, the last backup, sign-in waits, server errors.
	import type { Result } from '#lib/api/client.js';
	import type { SystemRead } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import { m } from '#lib/paraglide/messages.js';

	let { system }: { system: Result<SystemRead> } = $props();

	const when = (iso: string | undefined) =>
		iso
			? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
			: '–';

	function size(bytes: number | undefined): string {
		if (!bytes) return '0 B';
		if (bytes < 1024) return `${bytes} B`;
		if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
		return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
	}
</script>

<section class="card info" aria-labelledby="running-title">
	<h2 id="running-title">{m.status_running_title()}</h2>
	{#if system.ok}
		{@const s = system.data}
		<dl class="fields">
			<dt>{m.status_app_version()}</dt>
			<dd><span class="badge accent">{s.version}</span></dd>
			<dt>{m.status_rules_version()}</dt>
			<dd>{s.rules_version}</dd>
			<dt>{m.status_connection()}</dt>
			<dd>
				{m.status_connection_value({ ip: s.client_ip, scheme: s.scheme.toUpperCase() })}
				<span class="badge {s.lan ? 'ok' : 'accent'}">
					{s.lan ? m.status_lan() : m.status_outside()}
				</span>
			</dd>
			<dt>{m.status_access()}</dt>
			<dd>
				{s.access.enabled
					? m.status_access_on({ team: s.access.team ?? '' })
					: m.status_access_off()}
			</dd>
			<dt>{m.status_allowed_hosts()}</dt>
			<dd class="mono">{s.allowed_hosts.join(', ')}</dd>
			<dt>{m.status_backup()}</dt>
			<dd>
				{#if s.backup === null}
					<span class="muted">{m.status_backup_off()}</span>
				{:else if s.backup.status === 'ok'}
					<span class="badge ok">
						{m.status_backup_ok({ time: when(s.backup.time), size: size(s.backup.size_bytes) })}
					</span>
				{:else if s.backup.status === 'error'}
					<span class="badge danger">
						{m.status_backup_failed({
							time: when(s.backup.time),
							message: s.backup.message ?? ''
						})}
					</span>
					{#if s.backup.last_ok_time}
						<span class="muted small">
							{m.status_backup_last_ok({
								time: when(s.backup.last_ok_time),
								size: size(s.backup.last_ok_size)
							})}
						</span>
					{/if}
				{:else if s.backup.status === 'none'}
					<span class="badge warn">{m.status_backup_none()}</span>
				{:else}
					<span class="badge danger">{m.status_backup_unreadable()}</span>
				{/if}
			</dd>
			{#if s.signin_locks.length}
				<dt>{m.status_signin_locks()}</dt>
				<dd>
					{#each s.signin_locks as lock (lock.key)}
						<div class="mono small">
							{m.status_signin_lock_row({
								key: lock.key,
								seconds: String(lock.seconds),
								failures: String(lock.failures)
							})}
						</div>
					{/each}
				</dd>
			{/if}
		</dl>
		<h3>{m.status_errors()}</h3>
		<p class="muted small">{m.status_errors_help()}</p>
		{#if s.errors.length}
			<ul class="errors">
				{#each s.errors as e, i (i)}
					<li>
						<span class="muted small">{when(e.time)}</span>
						<span class="mono small">{e.logger}</span>
						<span>{e.message}{e.exception ? ` (${e.exception})` : ''}</span>
					</li>
				{/each}
			</ul>
		{:else}
			<p class="small">{m.status_errors_none()}</p>
		{/if}
	{:else}
		<ErrorBox error={system.error} />
	{/if}
</section>

<style>
	h3 {
		margin-top: var(--space-4);
		font-size: 1rem;
	}

	.errors {
		list-style: none;
		padding: 0;
		margin: 0;
		display: grid;
		gap: var(--space-2);
	}

	.errors li {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-1) var(--space-2);
	}
</style>
