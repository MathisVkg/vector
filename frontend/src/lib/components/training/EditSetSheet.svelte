<script lang="ts">
	// Fix a logged set (mockup CardStates 4): reps or seconds, load, "how hard", or remove it.
	import type { PlanItemRead } from '../../api/types.js';

	/** TASK-017: what the sheet needs of the item (History builds it from the set). */
	type EditItem = Pick<
		PlanItemRead,
		'name' | 'block' | 'measure' | 'reps_min' | 'seconds_min' | 'load_hint'
	>;
	import { m } from '../../paraglide/messages.js';
	import { isTimed, type LocalSet } from '../../training/logic.js';
	import Button from '../ui/Button.svelte';
	import Chip from '../ui/Chip.svelte';
	import SegmentedControl from '../ui/SegmentedControl.svelte';
	import Sheet from '../ui/Sheet.svelte';
	import Stepper from '../ui/Stepper.svelte';

	let {
		open = $bindable(false),
		item,
		set,
		onsave,
		onremove
	}: {
		open?: boolean;
		item: EditItem | null;
		set: LocalSet | null;
		onsave: (values: {
			reps: number | null;
			seconds: number | null;
			load_kg: number | null;
			rir: number | null;
		}) => void;
		onremove: () => void;
	} = $props();

	let reps = $state(8);
	let seconds = $state(30);
	let load = $state<number | null>(null);
	let rir = $state<'0' | '1' | '2' | '3' | 'none'>('none');
	let confirming = $state(false); // TASK-017: delete asks once more

	// (Re)load the form each time the sheet opens for a set.
	$effect(() => {
		if (open && set) {
			confirming = false;
			reps = set.reps ?? item?.reps_min ?? 8;
			seconds = set.seconds ?? item?.seconds_min ?? 30;
			load = set.load_kg;
			rir = set.rir === null ? 'none' : (String(set.rir) as '0' | '1' | '2' | '3');
		}
	});

	const timed = $derived(item ? isTimed(item) : false);
	const loads = $derived(item?.load_hint?.loads_kg ?? []);
	// History has no load list: a free value (the server checks it)
	const freeLoad = $derived(!loads.length && set?.load_kg != null);
	const rirOptions = $derived([
		{ value: '0' as const, label: '0' },
		{ value: '1' as const, label: '1' },
		{ value: '2' as const, label: '2' },
		{ value: '3' as const, label: '3+' },
		{ value: 'none' as const, label: '–' }
	]);

	function save() {
		onsave({
			reps: timed ? null : reps,
			seconds: timed ? seconds : null,
			load_kg: loads.length || freeLoad ? load : null,
			rir: rir === 'none' ? null : Number(rir)
		});
		open = false;
	}

	function remove() {
		if (!confirming) {
			confirming = true;
			return;
		}
		onremove();
		open = false;
	}
</script>

<Sheet
	bind:open
	title={set && item ? m.edit_set_title({ n: String(set.setIndex), name: item.name }) : ''}
>
	{#if set && item}
		<div class="edit">
			{#if timed}
				<Stepper
					bind:value={seconds}
					min={1}
					max={600}
					step={5}
					label={m.edit_seconds()}
					unit="s"
				/>
			{:else}
				<Stepper bind:value={reps} min={1} max={100} label={m.edit_reps()} />
			{/if}
			{#if loads.length}
				<div class="field">
					<span class="label">{m.edit_load()}</span>
					<div class="chips" role="group" aria-label={m.edit_load()}>
						{#each loads as kg (kg)}
							<Chip selected={load === kg} onclick={() => (load = kg)} label={`${kg} kg`}>
								{kg}{load === kg ? ' kg' : ''}
							</Chip>
						{/each}
					</div>
				</div>
			{/if}
			{#if freeLoad && load !== null}
				<Stepper bind:value={load} min={0} max={500} step={0.5} label={m.edit_load()} unit="kg" />
			{/if}
			{#if item.block !== 'finisher'}
				<div class="field">
					<span class="label" id="rir-label">{m.edit_how_hard()}</span>
					<SegmentedControl options={rirOptions} bind:value={rir} label={m.edit_how_hard()} />
				</div>
			{/if}
		</div>
	{/if}
	{#snippet footer()}
		{#if confirming}
			<p class="confirm" role="alert">{m.edit_remove_confirm_text()}</p>
			<div class="actions">
				<Button onclick={() => (confirming = false)}>{m.common_cancel()}</Button>
				<Button variant="danger" onclick={remove}>{m.edit_remove_confirm()}</Button>
			</div>
		{:else}
			<div class="actions">
				<Button variant="danger" onclick={remove}>{m.edit_remove()}</Button>
				<Button variant="primary" onclick={save}>{m.common_save()}</Button>
			</div>
		{/if}
	{/snippet}
</Sheet>

<style>
	.edit {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.field {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.label {
		font-size: 13px;
		font-weight: 600;
		color: var(--text-2);
	}

	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}

	.confirm {
		margin: 0 0 var(--space-2);
		width: 100%;
	}

	.actions {
		display: flex;
		justify-content: space-between;
		gap: var(--space-3);
		width: 100%;
	}
</style>
