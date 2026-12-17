<script lang="ts">
	// TASK-021: Profile → Mobility: the settings (the next planned week uses them) and the
	// optional mobility checks every few weeks (toe touch, deep squat hold, overhead wall reach),
	// with a small history. No scores, no comparisons.
	import { Trash2 } from '@lucide/svelte';
	import { untrack } from 'svelte';
	import { errorMessage } from '../api/errors.js';
	import { api } from '../api/client.js';
	import type { MobilityCheck, MobilityRead } from '../api/types.js';
	import { m } from '../paraglide/messages.js';
	import { mobilityFields, mobilityOf, type SheetForm } from '../plans/sheet.js';
	import { dayMonth } from '../plans/view.js';
	import { parseNumber } from '../setups/items.js';
	import MobilityFields from './MobilityFields.svelte';
	import Button from './ui/Button.svelte';
	import Card from './ui/Card.svelte';
	import Chip from './ui/Chip.svelte';
	import IconButton from './ui/IconButton.svelte';

	let { initial }: { initial: MobilityRead } = $props();

	let f = $state(untrack(() => mobilityFields(initial.settings)));
	let checks = $state<MobilityCheck[]>(untrack(() => initial.checks));
	let msg = $state<{ ok: boolean; text: string } | null>(null);
	let busy = $state(false);

	async function save(e: SubmitEvent) {
		e.preventDefault();
		busy = true;
		msg = null;
		try {
			const out = await api.setMobility(mobilityOf(f as SheetForm));
			f = mobilityFields(out.settings);
			msg = { ok: true, text: m.mobility_saved() };
		} catch (err) {
			msg = { ok: false, text: errorMessage(err) };
		} finally {
			busy = false;
		}
	}

	// --- checks ------------------------------------------------------------------------------
	let toe = $state('');
	let squat = $state('');
	let reach = $state<'wall' | 'almost' | 'no' | null>(null);
	let checkMsg = $state<{ ok: boolean; text: string } | null>(null);

	async function addCheck(e: SubmitEvent) {
		e.preventDefault();
		checkMsg = null;
		const toeCm = toe.trim() ? parseNumber(toe.replace('−', '-')) : null;
		const squatS = squat.trim() ? parseNumber(squat) : null;
		try {
			const row = await api.addMobilityCheck({
				toe_touch_cm: toeCm,
				deep_squat_s: squatS === null ? null : Math.round(squatS),
				overhead_reach: reach
			});
			checks = [row, ...checks];
			toe = '';
			squat = '';
			reach = null;
			checkMsg = { ok: true, text: m.mobility_check_saved() };
		} catch (err) {
			checkMsg = { ok: false, text: errorMessage(err) };
		}
	}

	async function remove(c: MobilityCheck) {
		try {
			await api.deleteMobilityCheck(c.id);
			checks = checks.filter((x) => x.id !== c.id);
		} catch (err) {
			checkMsg = { ok: false, text: errorMessage(err) };
		}
	}

	const reachText = (r: string | null) =>
		r === 'wall'
			? m.mobility_reach_wall()
			: r === 'almost'
				? m.mobility_reach_almost()
				: r === 'no'
					? m.mobility_reach_no()
					: '–';
</script>

<Card>
	<h2 id="mobility">{m.mobility_title()}</h2>
	<form class="fields" onsubmit={save}>
		<MobilityFields
			bind:on={f.mobilityOn}
			bind:areas={f.mobilityAreas}
			bind:inSessions={f.mobilityInSessions}
			bind:restDays={f.mobilityRestDays}
			bind:restMin={f.mobilityRestMin}
		/>
		<div class="actions">
			<Button type="submit" variant="primary" disabled={busy}>{m.common_save()}</Button>
			{#if msg}
				<p class={msg.ok ? 'ok-text' : 'form-error'} role="status">{msg.text}</p>
			{/if}
		</div>
	</form>
</Card>

<!-- TASK-024: the checks are their own card in Profile → Mobility -->
<Card>
	<h3>{m.mobility_checks()}</h3>
	<p class="small muted">
		{m.mobility_checks_help({ weeks: String(initial.check_every_weeks) })}
	</p>
	<form class="fields check-form" onsubmit={addCheck}>
		<label>
			<span>{m.mobility_check_toe_touch()}</span>
			<input type="text" inputmode="decimal" placeholder="-5" bind:value={toe} />
			<small class="muted">{m.mobility_check_toe_touch_help()}</small>
		</label>
		<label>
			<span>{m.mobility_check_deep_squat()}</span>
			<input type="text" inputmode="numeric" placeholder="30" bind:value={squat} />
			<small class="muted">{m.mobility_check_deep_squat_help()}</small>
		</label>
		<div class="reach" role="group" aria-label={m.mobility_check_overhead()}>
			<span>{m.mobility_check_overhead()}</span>
			<div class="chips">
				{#each ['wall', 'almost', 'no'] as const as r (r)}
					<Chip
						shape="pill"
						selected={reach === r}
						onclick={() => (reach = reach === r ? null : r)}
					>
						{reachText(r)}
					</Chip>
				{/each}
			</div>
			<small class="muted">{m.mobility_check_overhead_help()}</small>
		</div>
		<div class="actions">
			<Button type="submit" disabled={!toe.trim() && !squat.trim() && reach === null}>
				{m.mobility_check_save()}
			</Button>
			{#if checkMsg}
				<p class={checkMsg.ok ? 'ok-text' : 'form-error'} role="status">{checkMsg.text}</p>
			{/if}
		</div>
	</form>

	{#if checks.length}
		<table class="checks">
			<thead>
				<tr>
					<th scope="col"><span class="visually-hidden">Date</span></th>
					<th scope="col">{m.mobility_check_toe_touch()}</th>
					<th scope="col">{m.mobility_check_deep_squat()}</th>
					<th scope="col">{m.mobility_check_overhead()}</th>
					<th scope="col"><span class="visually-hidden">–</span></th>
				</tr>
			</thead>
			<tbody>
				{#each checks as c (c.id)}
					<tr>
						<td class="date">{dayMonth(c.date)}</td>
						<td data-label={m.mobility_check_toe_touch()}>
							{c.toe_touch_cm === null ? '–' : m.mobility_check_cm({ cm: String(c.toe_touch_cm) })}
						</td>
						<td data-label={m.mobility_check_deep_squat()}>
							{c.deep_squat_s === null ? '–' : m.mobility_check_s({ s: String(c.deep_squat_s) })}
						</td>
						<td data-label={m.mobility_check_overhead()}>{reachText(c.overhead_reach)}</td>
						<td class="del">
							<IconButton
								label={m.mobility_check_delete({ date: dayMonth(c.date) })}
								onclick={() => remove(c)}
							>
								<Trash2 aria-hidden="true" />
							</IconButton>
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="small muted">{m.mobility_checks_none()}</p>
	{/if}
</Card>

<style>
	.fields {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.fields label,
	.reach {
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	/* TASK-024: on PC the three checks side by side, inputs at a sensible width */
	@media (min-width: 800px) {
		.check-form {
			display: grid;
			grid-template-columns: repeat(3, minmax(0, 1fr));
			gap: var(--space-3) var(--space-4);
			align-items: start;
		}

		.check-form input {
			max-width: 10rem;
		}

		.check-form .actions {
			grid-column: 1 / -1;
		}
	}

	h3 {
		margin: 0;
	}

	.chips {
		display: flex;
		gap: 6px;
		flex-wrap: wrap;
	}

	.actions {
		display: flex;
		gap: var(--space-3);
		align-items: center;
		flex-wrap: wrap;
	}

	.checks {
		width: 100%;
		border-collapse: collapse;
		font-size: 14px;
	}

	.checks th,
	.checks td {
		text-align: left;
		padding: 6px 4px;
		border-bottom: 1px solid var(--border);
	}

	.checks th {
		font-weight: 500;
		color: var(--text-2);
	}

	/* TASK-022: on a phone each check is a small block (date and delete, then the three values
	   with their names), instead of four squeezed columns */
	@media (max-width: 599px) {
		.checks thead {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip: rect(0 0 0 0);
		}

		.checks tr {
			display: grid;
			grid-template-columns: 1fr auto;
			column-gap: var(--space-3);
			padding: var(--space-2) 0;
			border-bottom: 1px solid var(--border);
		}

		.checks td {
			display: flex;
			justify-content: space-between;
			gap: var(--space-3);
			padding: 2px 0;
			border: none;
			grid-column: 1;
		}

		.checks td[data-label]::before {
			content: attr(data-label);
			color: var(--text-2);
		}

		.checks td.date {
			font-weight: 600;
		}

		.checks td.del {
			grid-column: 2;
			grid-row: 1;
			padding: 0;
		}
	}
</style>
