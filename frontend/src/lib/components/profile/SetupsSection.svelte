<script lang="ts">
	// Profile → Setups (TASK-026; before: the /setups page): the user's equipment setups. One is
	// the default (preselected when planning). A setup a plan uses can't be deleted, only
	// archived: hidden from the pickers, kept for those plans.
	import { invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ChevronRight, Copy, Dumbbell, Pencil, Trash2 } from '@lucide/svelte';
	import { ApiError, api, type attempt } from '../../api/client.js';
	import { errorMessage } from '../../api/errors.js';
	import type { Setup } from '../../api/types.js';
	import ErrorBox from '../ErrorBox.svelte';
	import Badge from '../ui/Badge.svelte';
	import Button from '../ui/Button.svelte';
	import EmptyState from '../ui/EmptyState.svelte';
	import IconButton from '../ui/IconButton.svelte';
	import Sheet from '../ui/Sheet.svelte';
	import { equipmentLabel } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';

	let { setups }: { setups: Awaited<ReturnType<typeof attempt<Setup[]>>> } = $props();

	const all = $derived(setups.ok ? setups.data : []);
	const shown = $derived(all.filter((s) => !s.archived));
	const archived = $derived(all.filter((s) => s.archived));

	let newName = $state('');
	// one sheet for both names: renaming a setup, or naming its copy
	let naming = $state<{ setup: Setup; copy: boolean } | null>(null);
	let nameOpen = $state(false);
	let nameValue = $state('');
	let archiving = $state<Setup | null>(null);
	let archiveOpen = $state(false);
	let error = $state<string | null>(null);

	function explain(err: unknown): string {
		if (err instanceof ApiError && err.detail === 'SETUP_NAME_EXISTS')
			return m.setups_name_exists();
		return errorMessage(err);
	}

	async function run(action: () => Promise<unknown>): Promise<boolean> {
		error = null;
		try {
			await action();
			await invalidate('app:setups');
			return true;
		} catch (err) {
			error = explain(err);
			return false;
		}
	}

	async function create(event: SubmitEvent) {
		event.preventDefault();
		const name = newName.trim();
		if (!name) return;
		if (await run(() => api.createSetup(name))) newName = '';
	}

	function startRename(setup: Setup) {
		naming = { setup, copy: false };
		nameValue = setup.name;
		nameOpen = true;
	}

	function startDuplicate(setup: Setup) {
		naming = { setup, copy: true };
		nameValue = m.setups_copy_name({ name: setup.name }).slice(0, 60);
		nameOpen = true;
	}

	async function saveName(event: SubmitEvent) {
		event.preventDefault();
		const name = nameValue.trim();
		if (!naming || !name) return;
		const { setup, copy } = naming;
		const done = await run(() =>
			copy ? api.duplicateSetup(setup.id, name) : api.renameSetup(setup.id, name)
		);
		if (done) nameOpen = false;
	}

	/** The setup that becomes the default when this one goes (the oldest other one). */
	const nextDefault = (setup: Setup) =>
		setup.is_active ? shown.find((s) => s.id !== setup.id) : undefined;

	async function remove(setup: Setup) {
		error = null;
		if (!setup.archived && shown.length === 1) {
			error = m.setups_last();
			return;
		}
		if (setup.in_use) {
			archiving = setup;
			archiveOpen = true;
			return;
		}
		if (!confirm(m.setups_delete_confirm({ name: setup.name }))) return;
		await run(() => api.deleteSetup(setup.id));
	}

	async function archive() {
		if (!archiving) return;
		const id = archiving.id;
		if (await run(() => api.archiveSetup(id))) archiveOpen = false;
	}

	function summary(setup: Setup): string {
		const names = [...new Set(setup.items.map((i) => equipmentLabel(i.equipment_id)))];
		return names.length ? names.join(' · ') : m.setups_empty();
	}
</script>

<p class="muted lead">{m.setups_help()}</p>

{#if !setups.ok}
	<ErrorBox error={setups.error} />
{:else}
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}

	{#if all.length === 0}
		<EmptyState title={m.setups_none_title()} text={m.setups_none()}>
			{#snippet icon()}<Dumbbell />{/snippet}
		</EmptyState>
	{/if}

	<ul class="setups">
		{#each shown as setup (setup.id)}
			<li class:active={setup.is_active}>
				<a class="main" href={resolve('/setups/[id]', { id: String(setup.id) })}>
					<span class="name">
						{setup.name}
						{#if setup.is_active}<Badge tone="accent">{m.setups_active()}</Badge>{/if}
					</span>
					<span class="muted small">{summary(setup)}</span>
					<ChevronRight aria-hidden="true" class="chev" />
				</a>
				<div class="actions">
					{#if !setup.is_active}
						<Button onclick={() => run(() => api.activateSetup(setup.id))}>
							{m.setups_make_active()}
						</Button>
					{/if}
					<IconButton
						label={m.setups_duplicate_named({ name: setup.name })}
						onclick={() => startDuplicate(setup)}
					>
						<Copy aria-hidden="true" />
					</IconButton>
					<IconButton
						label={m.setups_rename_named({ name: setup.name })}
						onclick={() => startRename(setup)}
					>
						<Pencil aria-hidden="true" />
					</IconButton>
					<IconButton
						label={m.setups_delete_named({ name: setup.name })}
						onclick={() => remove(setup)}
					>
						<Trash2 aria-hidden="true" />
					</IconButton>
				</div>
			</li>
		{/each}
	</ul>

	<form class="new" onsubmit={create}>
		<label class="grow">
			<span>{m.setups_new()}</span>
			<input
				type="text"
				maxlength="60"
				placeholder={m.setups_new_placeholder()}
				bind:value={newName}
			/>
		</label>
		<Button type="submit" variant="primary">{m.setups_create()}</Button>
	</form>

	{#if archived.length}
		<details class="archived">
			<summary>{m.setups_archived({ n: String(archived.length) })}</summary>
			<ul class="setups">
				{#each archived as setup (setup.id)}
					<li>
						<a class="main" href={resolve('/setups/[id]', { id: String(setup.id) })}>
							<span class="name">{setup.name}</span>
							<span class="muted small">{summary(setup)}</span>
							<ChevronRight aria-hidden="true" class="chev" />
						</a>
						<div class="actions">
							<Button onclick={() => run(() => api.restoreSetup(setup.id))}>
								{m.setups_restore()}
							</Button>
							{#if !setup.in_use}
								<IconButton
									label={m.setups_delete_named({ name: setup.name })}
									onclick={() => remove(setup)}
								>
									<Trash2 aria-hidden="true" />
								</IconButton>
							{/if}
						</div>
					</li>
				{/each}
			</ul>
		</details>
	{/if}

	<Sheet
		bind:open={nameOpen}
		title={naming?.copy ? m.setups_duplicate_named({ name: naming.setup.name }) : m.setups_rename()}
	>
		<form class="rename" onsubmit={saveName}>
			<label>
				<span>{m.setups_name()}</span>
				<input type="text" maxlength="60" required bind:value={nameValue} />
			</label>
			{#if error}<p class="form-error" role="alert">{error}</p>{/if}
			<Button type="submit" variant="primary" block>
				{naming?.copy ? m.setups_duplicate() : m.common_save()}
			</Button>
		</form>
	</Sheet>

	<Sheet bind:open={archiveOpen} title={m.setups_archive_title({ name: archiving?.name ?? '' })}>
		<p>{m.setups_archive_text()}</p>
		{#if archiving && nextDefault(archiving)}
			<p>{m.setups_archive_default({ name: nextDefault(archiving)?.name ?? '' })}</p>
		{/if}
		{#if error}<p class="form-error" role="alert">{error}</p>{/if}
		{#snippet footer()}
			<Button onclick={() => (archiveOpen = false)}>{m.common_cancel()}</Button>
			<Button variant="primary" onclick={archive}>{m.setups_archive()}</Button>
		{/snippet}
	</Sheet>
{/if}

<style>
	.lead {
		margin: 0;
	}

	.archived summary {
		cursor: pointer;
		min-height: var(--touch);
		display: list-item;
		align-content: center;
		color: var(--text-2);
		font-weight: 600;
	}

	.setups {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 10px;
	}

	.setups li {
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: 16px;
		padding: 6px;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
	}

	.setups li.active {
		border-color: var(--accent);
	}

	.main {
		flex: 1 1 16rem;
		display: grid;
		grid-template-columns: 1fr auto;
		gap: 2px var(--space-2);
		padding: var(--space-2) 10px;
		color: var(--text);
		text-decoration: none;
		min-height: var(--touch);
	}

	.main:hover {
		color: var(--text);
	}

	.name {
		font-size: 17px;
		font-weight: 600;
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.main .small {
		grid-column: 1;
	}

	.main :global(.chev) {
		grid-row: 1 / span 2;
		grid-column: 2;
		align-self: center;
		width: 16px;
		height: 16px;
		color: var(--faint);
	}

	.actions {
		display: flex;
		gap: 6px;
		padding-right: 4px;
	}

	.new {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: var(--space-3);
	}

	.new label,
	.rename label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.rename {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}
</style>
