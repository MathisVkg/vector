<script lang="ts">
	// TASK-024: System → Services → Backups (read only): the last backup, when it runs, what is
	// kept and the last manual backup – from the backup service's status.json. TASK-027: the
	// list and the actions are in their own view (BackupsView).
	import { ChevronRight } from '@lucide/svelte';
	import type { Result } from '#lib/api/client.js';
	import type { SystemRead } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import RestoreCheckLine from '#lib/components/system/RestoreCheckLine.svelte';
	import { m } from '#lib/paraglide/messages.js';
	import { size } from '#lib/system/status.js';

	let { system, manageHref }: { system: Result<SystemRead>; manageHref: string } = $props();

	const when = (iso: string | null | undefined) =>
		iso
			? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
			: '–';
</script>

<section class="card" aria-labelledby="backups-title">
	<h2 id="backups-title">{m.backups_title()}</h2>
	{#if !system.ok}
		<ErrorBox error={system.error} />
	{:else if system.data.backup === null}
		<p class="muted small">{m.backups_off()}</p>
	{:else}
		{@const b = system.data.backup}
		{@const plan = b.schedule}
		<dl class="fields">
			<dt>{m.status_backup()}</dt>
			<dd>
				{#if b.status === 'ok'}
					<span class="badge ok">{m.backups_ok()}</span>
					{m.status_backup_ok({ time: when(b.time), size: size(b.size_bytes) })}
				{:else if b.status === 'error'}
					<span class="badge danger">
						{m.status_backup_failed({ time: when(b.time), message: b.message ?? '' })}
					</span>
					{#if b.last_ok_time}
						<span class="muted small">
							{m.status_backup_last_ok({
								time: when(b.last_ok_time),
								size: size(b.last_ok_size)
							})}
						</span>
					{/if}
				{:else if b.status === 'none'}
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
			{#if b.restore_check}
				<dt>{m.backups_check()}</dt>
				<dd><RestoreCheckLine check={b.restore_check} /></dd>
			{/if}
			<dt>{m.backups_last_manual()}</dt>
			<dd>
				{#if b.last_manual_time}
					{m.status_backup_ok({ time: when(b.last_manual_time), size: size(b.last_manual_size) })}
				{:else}
					<span class="muted">{m.backups_last_manual_none()}</span>
				{/if}
			</dd>
		</dl>
		{#if plan && !plan.known}
			<p class="muted small">{m.backups_defaults()}</p>
		{/if}
		<p class="manage">
			<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- the page resolved it -->
			<a href={manageHref}>{m.backups_manage()}<ChevronRight aria-hidden="true" /></a>
		</p>
	{/if}
</section>

<style>
	h2 {
		margin-top: 0;
	}

	dd {
		overflow-wrap: anywhere;
	}

	.manage {
		margin: var(--space-3) 0 0;
	}

	.manage a {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		min-height: 44px;
		font-weight: 600;
	}

	.manage :global(svg) {
		width: 16px;
		height: 16px;
	}
</style>
