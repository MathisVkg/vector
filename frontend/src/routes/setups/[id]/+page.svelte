<script lang="ts">
	import { errorMessage } from '#lib/api/errors.js';
	import { invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ChevronLeft, Pencil, Plus, X } from '@lucide/svelte';
	import { api } from '#lib/api/client.js';
	import type { Capabilities, LoadsRead, Stability } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import Badge from '#lib/components/ui/Badge.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import IconButton from '#lib/components/ui/IconButton.svelte';
	import SegmentedControl from '#lib/components/ui/SegmentedControl.svelte';
	import Sheet from '#lib/components/ui/Sheet.svelte';
	import Toast from '#lib/components/ui/Toast.svelte';
	import { applyPreset, DEFAULT_FILTERS, filterExercises } from '#lib/exercises/filters.js';
	import { equipmentLabel, stabilityLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import {
		SUPPORT_LABEL_MAX,
		addable,
		dumbbellDetails,
		itemFromApi,
		itemToApi,
		newItem,
		newPlate,
		parseNumber,
		type ItemErrors,
		type ItemForm
	} from '#lib/setups/items.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const STABILITY_OPTIONS: { value: Stability; label: string }[] = (
		['low', 'medium', 'high'] as const
	).map((s) => ({ value: s, label: stabilityLabel(s) }));
	const DETAILED = new Set(['dumbbell', 'kettlebell', 'barbell', 'support']);

	function initialItems(): ItemForm[] {
		return data.setup.ok ? data.setup.data.items.map(itemFromApi) : [];
	}

	let items = $state<ItemForm[]>(initialItems());
	let errors = $state<ItemErrors[]>([]);
	let dirty = $state(false);
	let saving = $state(false);
	let saveError = $state<string | null>(null);
	let toast = $state<string | null>(null);
	let caps = $state<Capabilities | null>(null);
	let adding = $state(false);
	let editing = $state<number | null>(null); // index of the item in the details sheet
	let editOpen = $state(false);

	const capabilities = $derived(caps ?? (data.capabilities.ok ? data.capabilities.data : null));
	const vocab = $derived(data.catalogue.ok ? data.catalogue.data.vocab : null);
	const choices = $derived(vocab ? addable(Object.keys(vocab.equipment), items) : []);
	const possible = $derived(
		data.exercises.ok && capabilities
			? filterExercises(data.exercises.data, applyPreset(DEFAULT_FILTERS, 'mine', capabilities))
					.length
			: null
	);
	const dumbbellIndex = $derived(items.findIndex((i) => i.equipment_id === 'dumbbell'));
	const supports = $derived(
		items.map((it, i) => ({ it, i })).filter(({ it }) => it.equipment_id === 'support')
	);
	const others = $derived(
		items
			.map((it, i) => ({ it, i }))
			.filter(({ it }) => it.equipment_id !== 'support' && it.equipment_id !== 'dumbbell')
	);
	const editItem = $derived(editing !== null ? items[editing] : null);

	function changed() {
		dirty = true;
	}

	function add(id: string) {
		items.push(newItem(id));
		adding = false;
		changed();
		if (DETAILED.has(id) && id !== 'support') openEdit(items.length - 1);
	}

	function remove(index: number) {
		items.splice(index, 1);
		if (editing === index) editOpen = false;
		changed();
	}

	function openEdit(index: number) {
		editing = index;
		editOpen = true;
	}

	function removePlate(item: ItemForm, row: number) {
		item.plates.splice(row, 1);
		changed();
	}

	function addPlate(item: ItemForm) {
		item.plates.push(newPlate());
		changed();
	}

	async function save() {
		saveError = null;
		const results = items.map(itemToApi);
		errors = results.map((r) => r.errors);
		const firstBad = results.findIndex((r) => r.item === null);
		if (firstBad >= 0) {
			saveError = m.setups_fix_fields();
			const id = items[firstBad].equipment_id;
			if (id !== 'support' && DETAILED.has(id)) openEdit(firstBad);
			return;
		}
		saving = true;
		try {
			await api.setItems(
				data.id,
				results.map((r) => r.item!)
			);
			caps = await api.capabilities(data.id);
			dirty = false;
			toast = m.common_saved();
			await invalidate('app:setups');
		} catch (err) {
			saveError = errorMessage(err);
		} finally {
			saving = false;
		}
	}

	function bad(index: number, field: ItemErrors['fields'][number]): boolean {
		return errors[index]?.fields.includes(field) ?? false;
	}

	function kg(n: number): string {
		return `${n} kg`;
	}

	function plateTiles(it: ItemForm): string[] {
		return it.plates
			.filter((p) => parseNumber(p.kg) !== null && parseNumber(p.count) !== null)
			.map((p) => `${p.count} × ${parseNumber(p.kg)} kg`);
	}

	function summary(it: ItemForm): string {
		if (it.equipment_id === 'kettlebell')
			return it.weights ? `${it.weights} kg` : m.setups_tap_to_edit();
		if (it.equipment_id === 'barbell')
			return it.barKg ? m.setups_bar_summary({ kg: it.barKg }) : m.setups_tap_to_edit();
		return Number(it.quantity) > 1 ? `× ${it.quantity}` : '';
	}

	function supportName(it: ItemForm): string {
		return it.label.trim() || equipmentLabel('support');
	}

	// --- live preview of the dumbbell loads while editing ---------------------------------
	let preview = $state<LoadsRead | null>(null);
	let timer: ReturnType<typeof setTimeout> | undefined;

	$effect(() => {
		const dumbbell = editItem?.equipment_id === 'dumbbell' ? editItem : null;
		if (!dumbbell) {
			preview = null;
			return;
		}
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
				(loads) => (preview = loads),
				() => (preview = null)
			);
		}, 300);
		return () => clearTimeout(timer);
	});
</script>

<!-- TASK-023: during the first-login steps, the way back to step 2 -->
{#if data.me?.profile.onboarding_done === false}
	<a class="back" href={resolve('/welcome?step=2')}>
		<ChevronLeft aria-hidden="true" />{m.welcome_back_to_steps()}
	</a>
{:else}
	<a class="back" href={resolve('/profile?section=setups')}>
		<ChevronLeft aria-hidden="true" />{m.nav_setups()}
	</a>
{/if}

{#if !data.setup.ok}
	<ErrorBox error={data.setup.error} />
{:else}
	<header class="head">
		<div class="row">
			<h1>{data.setup.data.name}</h1>
			{#if data.setup.data.is_active}<Badge tone="accent">{m.setups_active()}</Badge>{/if}
		</div>
		{#if possible !== null}
			<p class="muted">{m.setups_possible({ n: String(possible) })}</p>
		{/if}
	</header>

	{#if !data.catalogue.ok}<ErrorBox error={data.catalogue.error} />{/if}

	<div class="stack">
		{#if dumbbellIndex >= 0}
			{@const db = items[dumbbellIndex]}
			<section class="box">
				<div class="box-head">
					<h2 class="title">{equipmentLabel('dumbbell')}</h2>
					<span class="muted small">
						{m.setups_handles({ n: db.quantity, kg: db.handle || '–' })}
					</span>
					<IconButton label={m.setups_edit_dumbbells()} onclick={() => openEdit(dumbbellIndex)}>
						<Pencil aria-hidden="true" />
					</IconButton>
					<IconButton
						label={m.setups_remove({ name: equipmentLabel('dumbbell') })}
						onclick={() => remove(dumbbellIndex)}
					>
						<X aria-hidden="true" />
					</IconButton>
				</div>
				<div class="tiles">
					{#each plateTiles(db) as tile, i (i)}
						<div class="tile"><b>{tile}</b><span>{m.setups_plates()}</span></div>
					{/each}
					<button
						type="button"
						class="tile add"
						aria-label={m.setups_add_plate()}
						onclick={() => openEdit(dumbbellIndex)}
					>
						<Plus aria-hidden="true" />
					</button>
				</div>
				{#if capabilities && !dirty}
					<div class="loads">
						<span class="muted small">{m.setups_pair()}</span>
						<div class="pair">
							{#each capabilities.loads.dumbbell_pair as l (l)}<span>{l}</span>{/each}
						</div>
						{#if capabilities.loads.dumbbell_single.length}
							<span class="muted small">
								{m.setups_single_max({
									kg: String(Math.max(...capabilities.loads.dumbbell_single))
								})}
							</span>
							<div class="single-bar" aria-hidden="true"></div>
						{/if}
					</div>
				{:else if dirty}
					<p class="muted small">{m.setups_save_to_update()}</p>
				{/if}
			</section>
		{/if}

		{#each others as { it, i } (i)}
			<div class="row-item" class:invalid={errors[i]?.fields.length}>
				<span class="dot" aria-hidden="true"></span>
				<span class="name">{equipmentLabel(it.equipment_id)}</span>
				<span class="muted small">{summary(it)}</span>
				{#if DETAILED.has(it.equipment_id)}
					<IconButton
						label={m.setups_edit({ name: equipmentLabel(it.equipment_id) })}
						onclick={() => openEdit(i)}
					>
						<Pencil aria-hidden="true" />
					</IconButton>
				{/if}
				<IconButton
					label={m.setups_remove({ name: equipmentLabel(it.equipment_id) })}
					onclick={() => remove(i)}
				>
					<X aria-hidden="true" />
				</IconButton>
			</div>
		{/each}

		{#if supports.length}
			<section class="box">
				<h2 class="title">{m.setups_supports()}</h2>
				<p class="muted small">{m.setups_stability_help()}</p>
				{#each supports as { it, i } (i)}
					<div class="support">
						<div class="support-head">
							<label class="grow">
								<span class="visually-hidden">{m.setups_support_label()}</span>
								<input
									type="text"
									maxlength={SUPPORT_LABEL_MAX}
									placeholder={m.setups_support_label_placeholder()}
									class:bad={bad(i, 'label')}
									bind:value={it.label}
									oninput={changed}
								/>
							</label>
							<IconButton
								label={m.setups_remove({ name: supportName(it) })}
								onclick={() => remove(i)}
							>
								<X aria-hidden="true" />
							</IconButton>
						</div>
						<SegmentedControl
							label={m.setups_stability_of({ name: supportName(it) })}
							options={STABILITY_OPTIONS}
							bind:value={it.stability}
							onchange={changed}
						/>
					</div>
				{/each}
			</section>
		{/if}

		<button
			type="button"
			class="add-equipment"
			onclick={() => (adding = true)}
			disabled={!choices.length}
		>
			<Plus aria-hidden="true" />{m.setups_add_item()}
		</button>

		{#if saveError}<p class="form-error" role="alert">{saveError}</p>{/if}
		<div class="save-bar">
			<Button variant="primary" block onclick={save} disabled={saving || !dirty}>
				{dirty ? m.setups_save_changes() : m.setups_saved_state()}
			</Button>
		</div>
	</div>

	<Sheet bind:open={adding} title={m.setups_add_item()}>
		<ul class="pick">
			{#each choices as id (id)}
				<li>
					<button type="button" onclick={() => add(id)}>
						<span class="name">{equipmentLabel(id)}</span>
						{#if vocab}<span class="muted small">{vocab.equipment[id]}</span>{/if}
					</button>
				</li>
			{/each}
		</ul>
	</Sheet>

	<Sheet bind:open={editOpen} title={editItem ? equipmentLabel(editItem.equipment_id) : ''}>
		{#if editItem && editing !== null}
			{@const it = editItem}
			{@const idx = editing}
			<div class="edit">
				<div class="fields-row">
					{#if it.equipment_id !== 'barbell'}
						<label class:invalid={bad(idx, 'quantity')}>
							<span>{m.setups_quantity()}</span>
							<input type="text" inputmode="numeric" bind:value={it.quantity} oninput={changed} />
						</label>
					{/if}
					{#if it.equipment_id === 'dumbbell'}
						<label class:invalid={bad(idx, 'handle')}>
							<span>{m.setups_handle_kg()}</span>
							<input
								type="text"
								inputmode="decimal"
								placeholder="1.65"
								bind:value={it.handle}
								oninput={changed}
							/>
						</label>
						<label class:invalid={bad(idx, 'maxPerSide')}>
							<span>{m.setups_max_per_side()}</span>
							<input type="text" inputmode="numeric" bind:value={it.maxPerSide} oninput={changed} />
						</label>
					{/if}
					{#if it.equipment_id === 'barbell'}
						<label class:invalid={bad(idx, 'barKg')}>
							<span>{m.setups_bar_kg()}</span>
							<input
								type="text"
								inputmode="decimal"
								placeholder="20"
								bind:value={it.barKg}
								oninput={changed}
							/>
						</label>
					{/if}
					{#if it.equipment_id === 'kettlebell'}
						<label class="grow" class:invalid={bad(idx, 'weights')}>
							<span>{m.setups_weights()}</span>
							<input type="text" placeholder="8 12 16" bind:value={it.weights} oninput={changed} />
							<small class="muted">{m.setups_weights_help()}</small>
						</label>
					{/if}
				</div>

				{#if it.equipment_id === 'dumbbell' || it.equipment_id === 'barbell'}
					<fieldset>
						<legend>{m.setups_plates()}</legend>
						{#each it.plates as plate, r (r)}
							<div class="plate" class:invalid={errors[idx]?.plateRows.includes(r)}>
								<label>
									<span class="visually-hidden">{m.setups_plate_count()}</span>
									<input
										type="text"
										inputmode="numeric"
										placeholder="8"
										bind:value={plate.count}
										oninput={changed}
									/>
								</label>
								<span aria-hidden="true">×</span>
								<label>
									<span class="visually-hidden">{m.setups_plate_kg()}</span>
									<input
										type="text"
										inputmode="decimal"
										placeholder="1"
										bind:value={plate.kg}
										oninput={changed}
									/>
								</label>
								<span>kg</span>
								<IconButton label={m.common_remove()} onclick={() => removePlate(it, r)}>
									<X aria-hidden="true" />
								</IconButton>
							</div>
						{/each}
						<Button onclick={() => addPlate(it)}>
							<Plus aria-hidden="true" size={16} />{m.setups_add_plate()}
						</Button>
						<p class="muted small">{m.setups_plates_help()}</p>
					</fieldset>
				{/if}

				{#if it.equipment_id === 'dumbbell'}
					<div class="preview" aria-live="polite">
						<span class="eyebrow">{m.setups_preview()}</span>
						{#if preview}
							<p>{m.setups_pair()}: {preview.dumbbell_pair.map(kg).join(' · ') || '–'}</p>
							<p>
								{m.setups_single()}:
								{preview.dumbbell_single.length
									? `${preview.dumbbell_single[0]} → ${Math.max(...preview.dumbbell_single)} kg`
									: '–'}
							</p>
						{:else}
							<p class="muted small">{m.setups_preview_waiting()}</p>
						{/if}
					</div>
				{/if}
			</div>
		{/if}
		{#snippet footer()}
			<Button variant="primary" onclick={() => (editOpen = false)}>{m.common_done()}</Button>
		{/snippet}
	</Sheet>

	<section class="caps">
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
				<dd>
					{#if capabilities.supports.length}
						{capabilities.supports
							.map(
								(s) =>
									`${s.label ?? equipmentLabel('support')} (${stabilityLabel(s.stability).toLowerCase()})`
							)
							.join(', ')}
					{:else}
						{m.common_none()}
					{/if}
				</dd>
				{#if capabilities.loads.kettlebell.length}
					<dt>{equipmentLabel('kettlebell')}</dt>
					<dd>{capabilities.loads.kettlebell.map(kg).join(', ')}</dd>
				{/if}
			</dl>
			<p class="muted small">{m.setups_capabilities_help()}</p>
		{:else if !data.capabilities.ok}
			<ErrorBox error={data.capabilities.error} />
		{/if}
	</section>
{/if}

<Toast bind:message={toast} />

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

	.head {
		margin-bottom: var(--space-4);
	}

	.head h1 {
		margin: 0;
	}

	.head p {
		margin: 6px 0 0;
	}

	.box {
		padding: 14px;
		border-radius: 16px;
		background: var(--surface);
		border: 1px solid var(--border);
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.box-head {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.title {
		margin: 0;
		font: 600 16px var(--font);
		letter-spacing: 0;
		flex: 1;
	}

	.tiles {
		display: flex;
		gap: var(--space-2);
		flex-wrap: wrap;
	}

	.tile {
		flex: 1 1 7rem;
		padding: 10px;
		border-radius: 10px;
		background: var(--surface-sunken);
		text-align: center;
		display: flex;
		flex-direction: column;
	}

	.tile b {
		font: 700 22px var(--font-display);
	}

	.tile span {
		font-size: 12px;
		color: var(--muted);
	}

	.tile.add {
		flex: 0 0 48px;
		min-height: 56px;
		border: 1px dashed var(--border-strong);
		background: transparent;
		color: var(--text-2);
		align-items: center;
		justify-content: center;
		padding: 0;
	}

	.loads {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	.pair {
		display: flex;
		gap: 4px;
	}

	.pair span {
		flex: 1;
		padding: 6px 0;
		border-radius: var(--radius-small);
		background: var(--surface-2);
		font-size: 12px;
		text-align: center;
	}

	.single-bar {
		height: 8px;
		border-radius: 4px;
		background: var(--accent);
	}

	.row-item {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		padding: 6px 6px 6px 14px;
		border-radius: 14px;
		background: var(--surface);
		border: 1px solid var(--border);
	}

	.row-item.invalid {
		border-color: var(--danger);
	}

	.dot {
		width: 10px;
		height: 10px;
		border-radius: 50%;
		background: var(--accent);
		flex: none;
	}

	.row-item .name {
		flex: 1;
		font-size: 16px;
		font-weight: 500;
	}

	.support {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	.support + .support {
		border-top: 1px solid var(--border-subtle);
		padding-top: var(--space-3);
	}

	.support-head {
		display: flex;
		gap: var(--space-2);
		align-items: center;
	}

	input.bad,
	.invalid input {
		border-color: var(--danger);
	}

	.add-equipment {
		min-height: 48px;
		border: 1px dashed var(--border-strong);
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-2);
		font-weight: 600;
	}

	.add-equipment :global(svg) {
		width: 18px;
		height: 18px;
	}

	.save-bar {
		position: sticky;
		bottom: calc(var(--tabbar-offset, 0px) + var(--space-3));
		z-index: 5;
	}

	.pick {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	.pick button {
		width: 100%;
		text-align: left;
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 2px;
		padding: var(--space-3) 14px;
		border-radius: 14px;
		background: var(--surface-2);
		border-color: transparent;
	}

	.pick .name {
		font-weight: 600;
	}

	.edit {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.fields-row {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-3);
	}

	.fields-row label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		flex: 1 1 8rem;
	}

	fieldset {
		border: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	legend {
		font-weight: 600;
		font-size: 0.85rem;
		color: var(--text-2);
		margin-bottom: var(--space-2);
	}

	.plate {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.plate label {
		flex: 1;
	}

	.preview {
		padding: var(--space-3) 14px;
		border-radius: var(--radius-control);
		background: var(--surface-sunken);
	}

	.preview p {
		margin: 4px 0 0;
	}

	.caps {
		margin-top: var(--space-6);
	}
</style>
