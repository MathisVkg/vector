<script lang="ts">
	import { errorMessage } from '#lib/api/errors.js';
	// Past sessions: date, template, sets done / prescribed, effort, duration. Tap one to see its
	// sets (grouped by exercise).
	import { resolve } from '$app/paths';
	import { ChevronLeft, ChevronRight, History } from '@lucide/svelte';
	import { api } from '#lib/api/client.js';
	import type { SessionRead, SessionSummary, SetRead, SetValues } from '#lib/api/types.js';
	import EditSetSheet from '#lib/components/training/EditSetSheet.svelte';
	import { historyItem } from '#lib/training/history.js';
	import { fromServer } from '#lib/training/logic.js';
	import { invalidate } from '$app/navigation';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import Badge from '#lib/components/ui/Badge.svelte';
	import EmptyState from '#lib/components/ui/EmptyState.svelte';
	import Sheet from '#lib/components/ui/Sheet.svelte';
	import { label } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { groupSets } from '#lib/training/history.js';
	import { setText } from '#lib/training/logic.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	let open = $state(false);
	let detail = $state<SessionRead | null>(null);
	let detailError = $state<string | null>(null);
	let picked = $state<SessionSummary | null>(null);

	async function show(s: SessionSummary) {
		picked = s;
		detail = null;
		detailError = null;
		open = true;
		try {
			detail = await api.historySession(s.id);
		} catch (err) {
			detailError = errorMessage(err);
		}
	}

	// TASK-017: edit or delete a set of a past session (by client id, like Today)
	let editOpen = $state(false);
	let editing = $state<SetRead | null>(null);
	const editItem = $derived(editing ? historyItem(editing) : null);
	const editSet = $derived(editing ? fromServer(editing) : null);
	function openEdit(set: SetRead) {
		editing = set;
		editOpen = true;
	}
	async function saveEdit(values: Partial<SetValues>) {
		if (!detail || !editing) return;
		try {
			await api.editSetByClient(detail.id, editing.client_id, values);
			detail = await api.historySession(detail.id);
		} catch (err) {
			detailError = errorMessage(err);
		}
	}
	async function removeEdit() {
		if (!detail || !editing) return;
		try {
			await api.deleteSetByClient(detail.id, editing.client_id);
			detail = await api.historySession(detail.id);
			await invalidate('app:training');
		} catch (err) {
			detailError = errorMessage(err);
		}
	}

	function longDate(iso: string): string {
		const [y, mo, d] = iso.split('-').map(Number);
		return new Date(y, mo - 1, d).toLocaleDateString('en-GB', {
			weekday: 'short',
			day: 'numeric',
			month: 'short'
		});
	}
</script>

<a class="back" href={resolve('/plan')}><ChevronLeft aria-hidden="true" />{m.plan_title()}</a>
<div class="page-head">
	<h1>{m.history_title()}</h1>
</div>

{#if !data.sessions.ok}
	<ErrorBox error={data.sessions.error} />
{:else if data.sessions.data.length === 0}
	<EmptyState title={m.history_empty_title()} text={m.history_empty()}>
		{#snippet icon()}<History />{/snippet}
	</EmptyState>
{:else}
	<ul class="sessions">
		{#each data.sessions.data as s (s.id)}
			<li>
				<button type="button" onclick={() => show(s)}>
					<span class="when">{longDate(s.date)}</span>
					{#if s.kind === 'mobility'}
						<!-- TASK-021: a rest-day mobility session, with its duration -->
						<span class="tpl">{m.history_mobility()}</span>
					{:else if s.template}<span class="tpl">{m.plan_session({ name: s.template })}</span>{/if}
					{#if s.status === 'abandoned'}<Badge tone="warn">{m.history_abandoned()}</Badge>{/if}
					<span class="meta">
						{#if s.kind !== 'mobility'}
							<span>
								{m.history_sets({ done: String(s.sets_done), total: String(s.sets_prescribed) })}
							</span>
						{/if}
						{#if s.feeling}<span>{label('mobility_feeling', s.feeling)}</span>{/if}
						{#if s.effort !== null}<span>{m.history_effort({ n: String(s.effort) })}</span>{/if}
						{#if s.duration_min !== null}<span>{s.duration_min} min</span>{/if}
					</span>
					<ChevronRight aria-hidden="true" class="chev" />
				</button>
			</li>
		{/each}
	</ul>
{/if}

<Sheet bind:open title={picked ? longDate(picked.date) : m.history_title()}>
	{#if detailError}
		<p class="form-error" role="alert">{detailError}</p>
	{:else if !detail}
		<p class="muted">{m.common_loading()}</p>
	{:else}
		<div class="detail">
			{#if detail.note}<p class="note">{detail.note}</p>{/if}
			{#each groupSets(detail.sets) as g (g.exerciseId)}
				<section>
					<h3>
						<a href={resolve('/exercises/[id]', { id: g.exerciseId })}>{g.name}</a>
					</h3>
					<ol>
						{#each g.sets as set (set.id)}
							<li>
								<!-- TASK-017: tap a set to fix or delete it -->
								<button
									type="button"
									class="set-line"
									aria-label={m.card_edit_set({ n: String(set.set_index) })}
									onclick={() => openEdit(set)}
								>
									<span>
										{m.card_set_n({ n: String(set.set_index) })} · {setText(
											set
										)}{#if set.rir !== null}
											<span class="muted"> · RIR {set.rir === 3 ? '3+' : set.rir}</span>{/if}
									</span>
								</button>
							</li>
						{/each}
					</ol>
				</section>
			{/each}
			{#if detail.pain.length}
				<p class="muted small">{m.history_pain({ n: String(detail.pain.length) })}</p>
			{/if}
		</div>
	{/if}
</Sheet>

<EditSetSheet
	bind:open={editOpen}
	item={editItem}
	set={editSet}
	onsave={saveEdit}
	onremove={removeEdit}
/>

<style>
	.back {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		min-height: var(--touch);
		color: var(--text-2);
		text-decoration: none;
		font-size: 14px;
	}

	.back :global(svg) {
		width: 16px;
		height: 16px;
	}

	.sessions {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.sessions button {
		width: 100%;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2) var(--space-3);
		padding: var(--space-3) 14px;
		min-height: 56px;
		border-radius: 14px;
		background: var(--surface);
		border: 1px solid var(--border);
		text-align: left;
		font: inherit;
	}

	.sessions button:hover {
		border-color: var(--border-strong);
	}

	.when {
		font-weight: 600;
	}

	.tpl {
		color: var(--text-2);
	}

	.meta {
		margin-left: auto;
		display: flex;
		gap: var(--space-3);
		color: var(--muted);
		font-size: 14px;
	}

	.sessions :global(.chev) {
		width: 16px;
		height: 16px;
		color: var(--faint);
	}

	.detail {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.detail h3 {
		margin: 0 0 var(--space-1);
		font-size: 15px;
	}

	.detail ol {
		margin: 0;
		padding-left: 0;
		list-style: none;
		color: var(--text-2);
		font-size: 14px;
	}

	.set-line {
		display: flex;
		align-items: center;
		box-sizing: border-box;
		width: calc(100% + 2 * var(--space-2));
		min-height: 44px;
		margin: 0 calc(-1 * var(--space-2));
		padding: 0 var(--space-2);
		border: 0;
		border-radius: var(--radius-small);
		background: none;
		color: inherit;
		font: inherit;
		text-align: left;
		cursor: pointer;
		touch-action: manipulation;
	}

	.set-line:hover {
		background: var(--surface-2, rgba(127, 127, 127, 0.08));
	}

	.note {
		margin: 0;
		font-style: italic;
		color: var(--text-2);
	}
</style>
