<script lang="ts">
	import { errorMessage } from '#lib/api/errors.js';
	import { invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ChevronLeft, ChevronRight, Dumbbell, Pencil, Trash2 } from '@lucide/svelte';
	import { ApiError, api } from '#lib/api/client.js';
	import type { Setup } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import Badge from '#lib/components/ui/Badge.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import EmptyState from '#lib/components/ui/EmptyState.svelte';
	import IconButton from '#lib/components/ui/IconButton.svelte';
	import Sheet from '#lib/components/ui/Sheet.svelte';
	import { equipmentLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	let newName = $state('');
	let renaming = $state<Setup | null>(null);
	let renameOpen = $state(false);
	let renameValue = $state('');
	let error = $state<string | null>(null);

	function explain(err: unknown): string {
		if (err instanceof ApiError && err.detail === 'SETUP_NAME_EXISTS')
			return m.setups_name_exists();
		if (err instanceof ApiError) return errorMessage(err);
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
		renaming = setup;
		renameValue = setup.name;
		renameOpen = true;
	}

	async function saveRename(event: SubmitEvent) {
		event.preventDefault();
		if (!renaming) return;
		const id = renaming.id;
		if (await run(() => api.renameSetup(id, renameValue.trim()))) renameOpen = false;
	}

	async function remove(setup: Setup) {
		if (!confirm(m.setups_delete_confirm({ name: setup.name }))) return;
		await run(() => api.deleteSetup(setup.id));
	}

	function summary(setup: Setup): string {
		const names = [...new Set(setup.items.map((i) => equipmentLabel(i.equipment_id)))];
		return names.length ? names.join(' · ') : m.setups_empty();
	}
</script>

<!-- TASK-023: during the first-login steps, the way back to step 2 -->
{#if data.me?.profile.onboarding_done === false}
	<a class="back" href={resolve('/welcome?step=2')}>
		<ChevronLeft aria-hidden="true" />{m.welcome_back_to_steps()}
	</a>
{/if}
<div class="page-head">
	<div>
		<h1>{m.setups_title()}</h1>
		<p class="muted lead">{m.setups_help()}</p>
	</div>
</div>

{#if !data.setups.ok}
	<ErrorBox error={data.setups.error} />
{:else}
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}

	{#if data.setups.data.length === 0}
		<EmptyState title={m.setups_none_title()} text={m.setups_none()}>
			{#snippet icon()}<Dumbbell />{/snippet}
		</EmptyState>
	{/if}

	<ul class="setups">
		{#each data.setups.data as setup (setup.id)}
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

	<Sheet bind:open={renameOpen} title={m.setups_rename()}>
		<form class="rename" onsubmit={saveRename}>
			<label>
				<span>{m.setups_name()}</span>
				<input type="text" maxlength="60" required bind:value={renameValue} />
			</label>
			<Button type="submit" variant="primary" block>{m.common_save()}</Button>
		</form>
	</Sheet>
{/if}

<style>
	.lead {
		margin: 6px 0 0;
	}

	.setups {
		list-style: none;
		margin: 0 0 var(--space-5);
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
