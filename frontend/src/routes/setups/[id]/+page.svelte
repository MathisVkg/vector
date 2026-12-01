<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ApiError, api } from '#lib/api/client.js';
	import type { Capabilities, LoadsRead, Stability } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import { equipmentLabel, stabilityLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import {
		addable,
		dumbbellDetails,
		itemFromApi,
		itemToApi,
		newItem,
		newPlate,
		type ItemErrors,
		type ItemForm
	} from '#lib/setups/items.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const STABILITIES: Stability[] = ['low', 'medium', 'high'];

	function initialItems(): ItemForm[] {
		return data.setup.ok ? data.setup.data.items.map(itemFromApi) : [];
	}

	let items = $state<ItemForm[]>(initialItems());
	let errors = $state<ItemErrors[]>([]);
	let saving = $state(false);
	let saved = $state(false);
	let saveError = $state<string | null>(null);
	let pick = $state('');
	let caps = $state<Capabilities | null>(null);

	const capabilities = $derived(caps ?? (data.capabilities.ok ? data.capabilities.data : null));
	const vocab = $derived(data.catalogue.ok ? data.catalogue.data.vocab : null);
	const choices = $derived(vocab ? addable(Object.keys(vocab.equipment), items) : []);

	function add() {
		if (!pick) return;
		items.push(newItem(pick));
		pick = '';
		saved = false;
	}

	function remove(index: number) {
		items.splice(index, 1);
		saved = false;
	}

	async function save() {
		saveError = null;
		const results = items.map(itemToApi);
		errors = results.map((r) => r.errors);
		if (results.some((r) => r.item === null)) {
			saveError = m.setups_fix_fields();
			return;
		}
		saving = true;
		try {
			await api.setItems(
				data.id,
				results.map((r) => r.item!)
			);
			caps = await api.capabilities(data.id);
			saved = true;
			await invalidate('app:setups');
		} catch (err) {
			saveError = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		} finally {
			saving = false;
		}
	}

	function bad(index: number, field: ItemErrors['fields'][number]): boolean {
		return errors[index]?.fields.includes(field) ?? false;
	}

	function badPlate(index: number, row: number): boolean {
		return errors[index]?.plateRows.includes(row) ?? false;
	}

	// --- live preview of the dumbbell loads (same calculation as the backend) ---------------
	let preview = $state<LoadsRead | null>(null);
	let previewError = $state(false);
	let timer: ReturnType<typeof setTimeout> | undefined;

	$effect(() => {
		const dumbbell = items.find((i) => i.equipment_id === 'dumbbell');
		if (!dumbbell) {
			preview = null;
			return;
		}
		// Read every field, so the effect re-runs on each change.
		const snapshot = $state.snapshot(dumbbell);
		const { details } = dumbbellDetails(snapshot);
		const quantity = Number(snapshot.quantity);
		clearTimeout(timer);
		if (!details || !Number.isInteger(quantity) || quantity < 1) {
			preview = null;
			return;
		}
		timer = setTimeout(() => {
			api.previewDumbbell(quantity, details).then(
				(loads) => {
					preview = loads;
					previewError = false;
				},
				() => (previewError = true)
			);
		}, 300);
		return () => clearTimeout(timer);
	});

	function kgList(loads: number[]): string {
		return loads.length ? loads.map((l) => l.toFixed(2)).join(' · ') : '–';
	}
</script>

<p><a href={resolve('/setups')}>← {m.setups_title()}</a></p>

{#if !data.setup.ok}
	<ErrorBox error={data.setup.error} />
{:else}
	<h1>{data.setup.data.name}</h1>
	{#if data.setup.data.is_active}<p><span class="badge ok">{m.setups_active()}</span></p>{/if}

	{#if !data.catalogue.ok}<ErrorBox error={data.catalogue.error} />{/if}

	<section class="card">
		<h2>{m.setups_items()}</h2>
		{#if items.length === 0}<p class="muted">{m.setups_empty()}</p>{/if}

		{#each items as item, i (i)}
			<div class="item">
				<div class="item-head">
					<strong>{equipmentLabel(item.equipment_id)}</strong>
					<button type="button" class="danger small-btn" onclick={() => remove(i)}>
						{m.common_remove()}
					</button>
				</div>
				{#if vocab}<p class="muted small">{vocab.equipment[item.equipment_id]}</p>{/if}

				<div class="fields-row">
					{#if item.equipment_id !== 'support'}
						<label class:invalid={bad(i, 'quantity')}>
							<span>{m.setups_quantity()}</span>
							<input type="text" inputmode="numeric" bind:value={item.quantity} />
						</label>
					{/if}

					{#if item.equipment_id === 'support'}
						<label>
							<span>{m.setups_stability()}</span>
							<select bind:value={item.stability}>
								{#each STABILITIES as s (s)}
									<option value={s}>{stabilityLabel(s)}</option>
								{/each}
							</select>
						</label>
						<p class="muted small help">{m.setups_stability_help()}</p>
					{/if}

					{#if item.equipment_id === 'dumbbell'}
						<label class:invalid={bad(i, 'handle')}>
							<span>{m.setups_handle_kg()}</span>
							<input type="text" inputmode="decimal" bind:value={item.handle} placeholder="1.65" />
						</label>
						<label class:invalid={bad(i, 'maxPerSide')}>
							<span>{m.setups_max_per_side()}</span>
							<input type="text" inputmode="numeric" bind:value={item.maxPerSide} />
						</label>
					{/if}

					{#if item.equipment_id === 'barbell'}
						<label class:invalid={bad(i, 'barKg')}>
							<span>{m.setups_bar_kg()}</span>
							<input type="text" inputmode="decimal" bind:value={item.barKg} placeholder="20" />
						</label>
					{/if}

					{#if item.equipment_id === 'kettlebell'}
						<label class="grow" class:invalid={bad(i, 'weights')}>
							<span>{m.setups_weights()}</span>
							<input type="text" bind:value={item.weights} placeholder="8 12 16" />
							<small class="muted">{m.setups_weights_help()}</small>
						</label>
					{/if}
				</div>

				{#if item.equipment_id === 'dumbbell' || item.equipment_id === 'barbell'}
					<table class="plates">
						<thead>
							<tr>
								<th>{m.setups_plate_kg()}</th>
								<th>{m.setups_plate_count()}</th>
								<th><span class="visually-hidden">{m.common_remove()}</span></th>
							</tr>
						</thead>
						<tbody>
							{#each item.plates as plate, r (r)}
								<tr class:invalid={badPlate(i, r)}>
									<td>
										<input type="text" inputmode="decimal" bind:value={plate.kg} placeholder="1" />
									</td>
									<td>
										<input
											type="text"
											inputmode="numeric"
											bind:value={plate.count}
											placeholder="8"
										/>
									</td>
									<td>
										<button
											type="button"
											class="small-btn"
											aria-label={m.common_remove()}
											onclick={() => item.plates.splice(r, 1)}
										>
											×
										</button>
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
					<button type="button" class="small-btn" onclick={() => item.plates.push(newPlate())}>
						+ {m.setups_add_plate()}
					</button>
					<p class="muted small">{m.setups_plates_help()}</p>
				{/if}

				{#if item.equipment_id === 'dumbbell'}
					<div class="preview" aria-live="polite">
						<strong>{m.setups_preview()}</strong>
						{#if preview}
							<p>{m.setups_pair()}: {kgList(preview.dumbbell_pair)} kg</p>
							<p>{m.setups_single()}: {kgList(preview.dumbbell_single)} kg</p>
						{:else if previewError}
							<p class="muted small">{m.setups_preview_error()}</p>
						{:else}
							<p class="muted small">{m.setups_preview_waiting()}</p>
						{/if}
					</div>
				{/if}
			</div>
		{/each}

		<div class="add">
			<label class="grow">
				<span>{m.setups_add_item()}</span>
				<select bind:value={pick}>
					<option value="">{m.setups_pick()}</option>
					{#each choices as id (id)}
						<option value={id}>{equipmentLabel(id)}</option>
					{/each}
				</select>
			</label>
			<button type="button" onclick={add} disabled={!pick}>{m.common_add()}</button>
		</div>

		{#if saveError}<p class="form-error" role="alert">{saveError}</p>{/if}
		<div class="save">
			<button type="button" class="primary" onclick={save} disabled={saving}>
				{m.common_save()}
			</button>
			{#if saved}<span class="ok-text">✓ {m.common_saved()}</span>{/if}
		</div>
	</section>

	<section class="card">
		<h2>{m.setups_capabilities()}</h2>
		{#if capabilities}
			<dl class="fields">
				<dt>{m.ex_equipment()}</dt>
				<dd>
					{capabilities.equipment.length
						? capabilities.equipment.map(equipmentLabel).join(', ')
						: m.common_none()}
				</dd>
				<dt>{m.ex_support()}</dt>
				<dd>{capabilities.support ? stabilityLabel(capabilities.support) : m.common_none()}</dd>
				<dt>{m.setups_pair()}</dt>
				<dd>{kgList(capabilities.loads.dumbbell_pair)} kg</dd>
				<dt>{m.setups_single()}</dt>
				<dd>{kgList(capabilities.loads.dumbbell_single)} kg</dd>
				{#if capabilities.loads.kettlebell.length}
					<dt>{m.equipment_kettlebell()}</dt>
					<dd>{kgList(capabilities.loads.kettlebell)} kg</dd>
				{/if}
			</dl>
			<p class="muted small">{m.setups_capabilities_help()}</p>
		{:else if !data.capabilities.ok}
			<ErrorBox error={data.capabilities.error} />
		{/if}
	</section>
{/if}

<style>
	.item {
		border-top: 1px solid var(--border);
		padding: 0.75rem 0;
	}

	.item-head {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 0.5rem;
	}

	.fields-row {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem 1rem;
		align-items: flex-end;
	}

	.fields-row label {
		display: flex;
		flex-direction: column;
		gap: 0.2rem;
		min-width: 8rem;
	}

	.help {
		flex-basis: 100%;
		margin: 0;
	}

	.plates {
		width: auto;
		margin: 0.5rem 0;
	}

	.plates td,
	.plates th {
		padding: 0.2rem 0.4rem 0.2rem 0;
		border: none;
	}

	.plates input {
		width: 6rem;
	}

	.invalid input,
	label.invalid input {
		border-color: var(--danger);
		background: var(--danger-soft);
	}

	.preview {
		background: var(--accent-soft);
		border-radius: var(--radius);
		padding: 0.5rem 0.75rem;
		margin-top: 0.5rem;
	}

	.preview p {
		margin: 0.2rem 0 0;
		font-variant-numeric: tabular-nums;
	}

	.add,
	.save {
		display: flex;
		align-items: flex-end;
		gap: 0.75rem;
		flex-wrap: wrap;
		border-top: 1px solid var(--border);
		padding-top: 0.75rem;
		margin-top: 0.5rem;
	}

	.ok-text {
		color: var(--ok);
	}
</style>
