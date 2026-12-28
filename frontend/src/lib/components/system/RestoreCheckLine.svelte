<script lang="ts">
	// TASK-027: the last restore check in one line: passed or failed, when, and what it found.
	import type { RestoreCheck } from '#lib/api/types.js';
	import { m } from '#lib/paraglide/messages.js';

	let { check }: { check: RestoreCheck | null | undefined } = $props();

	const when = (iso: string) =>
		new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
	const rows = (table: string) => String(check?.counts[table]?.backup ?? '–');
</script>

{#if !check}
	<span class="muted">{m.backups_check_none()}</span>
{:else}
	{#if check.status === 'passed'}
		<span class="badge ok">{m.backups_check_passed()}</span>
	{:else}
		<span class="badge warn">{m.backups_check_failed()}</span>
	{/if}
	{check.time ? when(check.time) : ''}
	<span class="muted small detail">
		{check.status === 'failed' && check.error
			? check.error
			: m.backups_check_counts({
					users: rows('users'),
					plans: rows('plans'),
					sets: rows('set_logs')
				})}
	</span>
{/if}

<style>
	.detail {
		display: block;
		overflow-wrap: anywhere;
	}
</style>
