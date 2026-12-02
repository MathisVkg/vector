<script lang="ts">
	// "Log activity" (§7): another sport on a day, e.g. Climbing · today · intensity 2.
	import { ApiError, api } from '../../api/client.js';
	import type { Activity, Sport } from '../../api/types.js';
	import { label } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import Button from '../ui/Button.svelte';
	import SegmentedControl from '../ui/SegmentedControl.svelte';
	import Sheet from '../ui/Sheet.svelte';

	let {
		open = $bindable(false),
		today,
		onadded
	}: { open?: boolean; today: string; onadded: (a: Activity) => void } = $props();

	const SPORTS: Sport[] = ['climbing', 'running', 'cycling', 'other'];
	let sport = $state<Sport>('climbing');
	let date = $state('');
	let intensity = $state<'1' | '2' | '3'>('2');
	let minutes = $state('');
	let error = $state<string | null>(null);
	let busy = $state(false);

	$effect(() => {
		if (open) {
			date = today;
			error = null;
		}
	});

	async function save(event: SubmitEvent) {
		event.preventDefault();
		error = null;
		const mins = minutes.trim() ? Number(minutes) : null;
		if (mins !== null && (!Number.isInteger(mins) || mins < 1 || mins > 1440)) {
			error = m.activity_minutes_invalid();
			return;
		}
		busy = true;
		try {
			onadded(await api.addActivity({ date, sport, intensity: Number(intensity), minutes: mins }));
			open = false;
		} catch (err) {
			error = err instanceof ApiError ? (err.detail ?? err.message) : String(err);
		} finally {
			busy = false;
		}
	}
</script>

<Sheet bind:open title={m.activity_title()}>
	<form id="activity-form" class="activity" onsubmit={save}>
		<div class="field">
			<span class="label">{m.activity_sport()}</span>
			<SegmentedControl
				options={SPORTS.map((s) => ({ value: s, label: label('sport', s) }))}
				bind:value={sport}
				label={m.activity_sport()}
			/>
		</div>
		<label class="field">
			<span class="label">{m.activity_date()}</span>
			<input type="date" bind:value={date} required />
		</label>
		<div class="field">
			<span class="label">{m.activity_intensity()}</span>
			<SegmentedControl
				options={[
					{ value: '1', label: m.activity_intensity_1() },
					{ value: '2', label: m.activity_intensity_2() },
					{ value: '3', label: m.activity_intensity_3() }
				]}
				bind:value={intensity}
				label={m.activity_intensity()}
			/>
		</div>
		<label class="field">
			<span class="label">{m.activity_minutes()}</span>
			<input type="text" inputmode="numeric" placeholder="90" bind:value={minutes} />
		</label>
		{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	</form>
	{#snippet footer()}
		<Button type="submit" form="activity-form" variant="primary" block disabled={busy}>
			{m.activity_save()}
		</Button>
	{/snippet}
</Sheet>

<style>
	.activity {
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
</style>
