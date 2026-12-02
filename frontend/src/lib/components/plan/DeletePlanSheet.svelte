<script lang="ts">
	// Confirm deleting a plan (any status). With logged sessions, the sheet says how many sessions
	// and sets go with it, and the red button names the sets.
	import { ApiError, api } from '../../api/client.js';
	import { m } from '../../paraglide/messages.js';
	import { deleteInfo } from '../../plans/delete.js';
	import Button from '../ui/Button.svelte';
	import Sheet from '../ui/Sheet.svelte';

	let {
		open = $bindable(false),
		plan,
		ondeleted
	}: {
		open?: boolean;
		plan: { id: number; week_start: string; logged_sessions?: number; logged_sets?: number } | null;
		ondeleted: () => void;
	} = $props();

	const info = $derived(plan ? deleteInfo(plan) : null);
	let busy = $state(false);
	let error = $state<string | null>(null);

	$effect(() => {
		if (open) error = null;
	});

	function buttonText(): string {
		if (!info) return '';
		if (info.button.key === 'plan_delete') return m.plan_delete();
		if (info.button.key === 'plan_delete_with_set') return m.plan_delete_with_set();
		return m.plan_delete_with_sets({ n: info.button.n });
	}

	async function remove() {
		if (!plan || !info) return;
		busy = true;
		error = null;
		try {
			await api.deletePlan(plan.id, info.confirm);
			open = false;
			ondeleted();
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		} finally {
			busy = false;
		}
	}
</script>

<Sheet bind:open title={m.plan_delete_title()}>
	{#if plan && info}
		<div class="del">
			<p>{m.plan_delete_text({ date: plan.week_start })}</p>
			{#if info.notice}
				<p class="warn" role="alert">
					{info.notice.key === 'plan_delete_logs_one'
						? m.plan_delete_logs_one({ sets: info.notice.sets })
						: m.plan_delete_logs({ sessions: info.notice.sessions, sets: info.notice.sets })}
				</p>
			{/if}
			{#if error}<p class="form-error" role="alert">{error}</p>{/if}
		</div>
	{/if}
	{#snippet footer()}
		<div class="actions">
			<Button onclick={() => (open = false)}>{m.common_cancel()}</Button>
			<Button variant="danger" disabled={busy} onclick={remove}>{buttonText()}</Button>
		</div>
	{/snippet}
</Sheet>

<style>
	.del {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.del p {
		margin: 0;
	}

	.warn {
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-control);
		background: var(--danger-soft);
		border: 1px solid var(--danger-border);
	}

	.actions {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-3);
		width: 100%;
	}
</style>
