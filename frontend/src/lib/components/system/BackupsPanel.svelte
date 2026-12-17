<script lang="ts">
	// TASK-024: System → Services → Backups (read only): the last backup, when it runs, what is
	// kept and the last manual backup – from the backup service's status.json. No buttons.
	import type { Result } from '#lib/api/client.js';
	import type { SystemRead } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import { m } from '#lib/paraglide/messages.js';
	import { size } from '#lib/system/status.js';

	let { system }: { system: Result<SystemRead> } = $props();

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
	{/if}
</section>

<style>
	h2 {
		margin-top: 0;
	}

	dd {
		overflow-wrap: anywhere;
	}
</style>
