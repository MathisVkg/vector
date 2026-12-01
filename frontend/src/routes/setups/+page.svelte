<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ApiError, api } from '#lib/api/client.js';
	import type { Setup } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import { equipmentLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	let newName = $state('');
	let renaming = $state<number | null>(null);
	let renameValue = $state('');
	let error = $state<string | null>(null);

	function explain(err: unknown): string {
		if (err instanceof ApiError && err.detail === 'SETUP_NAME_EXISTS')
			return m.setups_name_exists();
		if (err instanceof ApiError) return err.detail ?? err.message;
		return String(err);
	}

	async function run(action: () => Promise<unknown>) {
		error = null;
		try {
			await action();
			await invalidate('app:setups');
		} catch (err) {
			error = explain(err);
		}
	}

	async function create(event: SubmitEvent) {
		event.preventDefault();
		const name = newName.trim();
		if (!name) return;
		await run(() => api.createSetup(name));
		if (!error) newName = '';
	}

	function startRename(setup: Setup) {
		renaming = setup.id;
		renameValue = setup.name;
	}

	async function saveRename(event: SubmitEvent, setup: Setup) {
		event.preventDefault();
		await run(() => api.renameSetup(setup.id, renameValue.trim()));
		if (!error) renaming = null;
	}

	async function remove(setup: Setup) {
		if (!confirm(m.setups_delete_confirm({ name: setup.name }))) return;
		await run(() => api.deleteSetup(setup.id));
	}

	function summary(setup: Setup): string {
		return setup.items.length
			? setup.items.map((i) => equipmentLabel(i.equipment_id)).join(', ')
			: m.setups_empty();
	}
</script>

<h1>{m.setups_title()}</h1>
<p class="muted">{m.setups_help()}</p>

{#if !data.setups.ok}
	<ErrorBox error={data.setups.error} />
{:else}
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}

	{#if data.setups.data.length === 0}
		<p class="card">{m.setups_none()}</p>
	{/if}

	<ul class="setups">
		{#each data.setups.data as setup (setup.id)}
			<li class="card">
				<div class="head">
					{#if renaming === setup.id}
						<form class="inline" onsubmit={(e) => saveRename(e, setup)}>
							<input type="text" maxlength="60" required bind:value={renameValue} />
							<button type="submit" class="primary">{m.common_save()}</button>
							<button type="button" onclick={() => (renaming = null)}>{m.common_cancel()}</button>
						</form>
					{:else}
						<h2><a href={resolve('/setups/[id]', { id: String(setup.id) })}>{setup.name}</a></h2>
						{#if setup.is_active}<span class="badge ok">{m.setups_active()}</span>{/if}
					{/if}
				</div>
				<p class="muted small">{summary(setup)}</p>
				<div class="actions">
					<a class="button" href={resolve('/setups/[id]', { id: String(setup.id) })}>
						{m.setups_edit_items()}
					</a>
					{#if !setup.is_active}
						<button type="button" onclick={() => run(() => api.activateSetup(setup.id))}>
							{m.setups_make_active()}
						</button>
					{/if}
					<button type="button" onclick={() => startRename(setup)}>{m.setups_rename()}</button>
					<button type="button" class="danger" onclick={() => remove(setup)}>
						{m.common_delete()}
					</button>
				</div>
			</li>
		{/each}
	</ul>

	<form class="card inline" onsubmit={create}>
		<label class="grow">
			<span>{m.setups_new()}</span>
			<input
				type="text"
				maxlength="60"
				placeholder={m.setups_new_placeholder()}
				bind:value={newName}
			/>
		</label>
		<button type="submit" class="primary">{m.setups_create()}</button>
	</form>
{/if}

<style>
	.setups {
		list-style: none;
		padding: 0;
		margin: 0;
	}

	.head {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		flex-wrap: wrap;
	}

	.head h2 {
		margin: 0;
	}

	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
	}
</style>
