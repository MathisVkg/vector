<script lang="ts">
	import { errorMessage } from '#lib/api/errors.js';
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { Check, Pencil, Plus } from '@lucide/svelte';
	import { api } from '#lib/api/client.js';
	import type { Level, ProfileUpdate, Weekday } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import Badge from '#lib/components/ui/Badge.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import Card from '#lib/components/ui/Card.svelte';
	import Chip from '#lib/components/ui/Chip.svelte';
	import SegmentedControl from '#lib/components/ui/SegmentedControl.svelte';
	import { label, levelLabel, message } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { layoutDays, sortDays } from '#lib/plans/form.js';
	import { MINUTE_OPTIONS, maxMinutes, nearestMinutes } from '#lib/plans/sheet.js';
	import { WEEKDAYS } from '#lib/plans/view.js';
	import type { PageProps } from './$types';

	// TASK-023: three short steps on a new user's first login, each skippable. The answers go
	// to the profile; the last step opens the Plan sheet with them. Mobility stays off.
	let { data }: PageProps = $props();

	const me = $derived(data.me);
	const rules = $derived(data.rules.ok ? data.rules.data : null);
	const setups = $derived(data.setups.ok ? data.setups.data.filter((s) => !s.archived) : []);

	// svelte-ignore state_referenced_locally
	let step = $state(data.step);
	// svelte-ignore state_referenced_locally
	const start = data.me?.profile;
	let level = $state<Level>(start?.level ?? 'beginner');
	let sessions = $state(start?.sessions_per_week ?? 3);
	let minutes = $state(nearestMinutes(start?.max_session_min ?? 60));
	let days = $state<Weekday[]>([]);
	let setupName = $state(m.welcome_setup_name_default());
	let busy = $state(false);
	let error = $state<string | null>(null);

	$effect(() => {
		if (rules && days.length === 0) days = layoutDays(rules.templates.weekly_layouts, sessions);
	});

	const levels: Level[] = $derived(rules?.rule_set.levels ?? ['beginner', 'intermediate']);
	const sessionRange = $derived.by(() => {
		const r = rules?.rule_set.inputs.sessions_per_week ?? { min: 2, max: 4 };
		return Array.from({ length: r.max - r.min + 1 }, (_, i) => r.min + i);
	});
	const top = $derived(rules ? maxMinutes(rules.rule_set.inputs, sessions) : 75);

	function setSessions(n: number) {
		sessions = n;
		if (rules) days = layoutDays(rules.templates.weekly_layouts, n);
		if (minutes > top) minutes = MINUTE_OPTIONS.filter((x) => x <= top).at(-1) ?? 60;
	}

	function toggleDay(d: Weekday) {
		days = days.includes(d) ? days.filter((x) => x !== d) : sortDays([...days, d]);
	}

	async function save(update: ProfileUpdate): Promise<boolean> {
		busy = true;
		error = null;
		try {
			await api.updateProfile(update);
			return true;
		} catch (err) {
			error = errorMessage(err);
			return false;
		} finally {
			busy = false;
		}
	}

	async function next(saveIt: boolean) {
		if (saveIt && step === 1 && !(await save({ level }))) return;
		step += 1;
	}

	async function useSetup(id: number) {
		busy = true;
		error = null;
		try {
			await api.activateSetup(id);
			await invalidate('app:setups');
		} catch (err) {
			error = errorMessage(err);
		} finally {
			busy = false;
		}
	}

	async function createSetup(event: SubmitEvent) {
		event.preventDefault();
		const name = setupName.trim();
		if (!name) return;
		busy = true;
		error = null;
		try {
			const setup = await api.createSetup(name);
			if (!setups.some((s) => s.is_active)) await api.activateSetup(setup.id);
			await goto(resolve('/setups/[id]', { id: String(setup.id) }));
		} catch (err) {
			error = errorMessage(err);
		} finally {
			busy = false;
		}
	}

	/** The end: the profile is done; the Plan sheet opens with the answers (or the defaults). */
	async function finish(withTraining: boolean) {
		const update: ProfileUpdate = { onboarding_done: true };
		if (withTraining)
			Object.assign(update, { sessions_per_week: sessions, max_session_min: minutes });
		if (!(await save(update))) return;
		await invalidate('app:auth');
		const query: `?${string}` =
			withTraining && days.length === sessions
				? `?sheet=open&days=${days.join(',')}`
				: '?sheet=open';
		await goto(resolve(`/plan${query}`));
	}

	async function skipAll() {
		if (!(await save({ onboarding_done: true }))) return;
		await invalidate('app:auth');
		await goto(resolve('/'));
	}
</script>

<div class="welcome">
	<div class="head">
		<div>
			<p class="overline">{m.welcome_step({ n: String(step) })}</p>
			<h1>{m.welcome_title()}{me?.profile.display_name ? `, ${me.profile.display_name}` : ''}</h1>
		</div>
		<Button variant="ghost" onclick={skipAll} disabled={busy}>{m.welcome_skip_all()}</Button>
	</div>
	<ol class="dots" aria-hidden="true">
		{#each [1, 2, 3] as n (n)}<li class:on={n <= step}></li>{/each}
	</ol>

	{#if !rules && !data.rules.ok}
		<ErrorBox error={data.rules.error} />
	{/if}

	<Card>
		{#if step === 1}
			<h2>{m.welcome_level_title()}</h2>
			<p class="muted">{m.welcome_level_help()}</p>
			<div class="choices" role="radiogroup" aria-label={m.welcome_level_title()}>
				{#each levels as lv (lv)}
					<label class="choice" class:selected={level === lv}>
						<input type="radio" name="level" value={lv} bind:group={level} />
						<span>
							<strong>{levelLabel(lv)}</strong>
							<small class="muted">{message(`welcome_level_${lv}`)}</small>
						</span>
					</label>
				{/each}
			</div>
		{:else if step === 2}
			<h2>{m.welcome_equipment_title()}</h2>
			<p class="muted">{m.welcome_equipment_help()}</p>
			{#if !data.setups.ok}
				<ErrorBox error={data.setups.error} />
			{:else if setups.length === 0}
				<p class="small muted">{m.welcome_equipment_none()}</p>
			{:else}
				<ul class="setups">
					{#each setups as setup (setup.id)}
						<li>
							<span class="name">
								<strong>{setup.name}</strong>
								{#if setup.is_active}<Badge tone="accent">{m.welcome_in_use()}</Badge>{/if}
							</span>
							<span class="row">
								<Button variant="ghost" href={resolve('/setups/[id]', { id: String(setup.id) })}>
									<Pencil aria-hidden="true" />{m.welcome_edit_setup()}
								</Button>
								{#if !setup.is_active}
									<Button onclick={() => useSetup(setup.id)} disabled={busy}>
										<Check aria-hidden="true" />{m.welcome_use_setup()}
									</Button>
								{/if}
							</span>
						</li>
					{/each}
				</ul>
			{/if}
			<form class="create" onsubmit={createSetup}>
				<label>
					<span>{m.welcome_setup_name()}</span>
					<input type="text" maxlength="60" required bind:value={setupName} />
				</label>
				<Button type="submit" disabled={busy}>
					<Plus aria-hidden="true" />{m.welcome_create_setup()}
				</Button>
			</form>
		{:else}
			<h2>{m.welcome_training_title()}</h2>
			<p class="muted">{m.welcome_training_help()}</p>
			<div class="field">
				<span class="field-label">{m.profile_sessions_per_week()}</span>
				<SegmentedControl
					label={m.profile_sessions_per_week()}
					value={String(sessions)}
					options={sessionRange.map((n) => ({ value: String(n), label: String(n) }))}
					onchange={(v) => setSessions(Number(v))}
				/>
			</div>
			<div class="field">
				<span class="field-label">{m.sheet_session_length()}</span>
				<SegmentedControl
					label={m.sheet_session_length()}
					value={String(minutes)}
					options={MINUTE_OPTIONS.map((n) => ({
						value: String(n),
						label: m.profile_minutes({ n: String(n) }),
						disabled: n > top
					}))}
					onchange={(v) => (minutes = Number(v))}
				/>
			</div>
			<fieldset class="field">
				<legend>{m.plan_days({ n: String(sessions) })}</legend>
				<div class="days">
					{#each WEEKDAYS as day (day)}
						<Chip shape="pill" selected={days.includes(day)} onclick={() => toggleDay(day)}>
							{label('weekday', day)}
						</Chip>
					{/each}
				</div>
			</fieldset>
			<p class="small muted">{m.welcome_mobility_off()}</p>
		{/if}

		{#if error}<p class="form-error" role="alert">{error}</p>{/if}

		<div class="nav">
			{#if step > 1}
				<Button variant="ghost" onclick={() => (step -= 1)} disabled={busy}>
					{m.welcome_back()}
				</Button>
			{/if}
			<span class="grow"></span>
			{#if step < 3}
				<Button variant="ghost" onclick={() => next(false)} disabled={busy}>
					{m.welcome_skip()}
				</Button>
				<Button variant="primary" onclick={() => next(true)} disabled={busy}>
					{m.welcome_next()}
				</Button>
			{:else}
				<Button variant="ghost" onclick={() => finish(false)} disabled={busy}>
					{m.welcome_skip()}
				</Button>
				<Button variant="primary" onclick={() => finish(true)} disabled={busy}>
					{m.welcome_finish()}
				</Button>
			{/if}
		</div>
	</Card>
</div>

<style>
	.welcome {
		max-width: 640px;
		margin: 0 auto;
		display: grid;
		gap: var(--space-4);
	}

	.head {
		display: flex;
		justify-content: space-between;
		align-items: flex-start;
		gap: var(--space-3);
	}

	h1 {
		margin: 0;
	}

	h2 {
		margin-top: 0;
	}

	.dots {
		display: flex;
		gap: var(--space-2);
		list-style: none;
		margin: 0;
		padding: 0;
	}

	.dots li {
		flex: 1;
		height: 4px;
		border-radius: 2px;
		background: var(--border-strong);
	}

	.dots li.on {
		background: var(--accent);
	}

	.choices {
		display: grid;
		gap: var(--space-2);
	}

	.choice {
		display: flex;
		gap: var(--space-3);
		align-items: flex-start;
		padding: var(--space-3);
		border: 1px solid var(--border-strong);
		border-radius: var(--radius-control);
		cursor: pointer;
	}

	.choice.selected {
		border-color: var(--accent);
		background: var(--accent-soft);
	}

	.choice span {
		display: grid;
		gap: 2px;
	}

	.setups {
		list-style: none;
		margin: 0 0 var(--space-3);
		padding: 0;
		display: grid;
		gap: var(--space-2);
	}

	.setups li {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		align-items: center;
		gap: var(--space-2);
		padding: var(--space-2) 0;
		border-bottom: 1px solid var(--border);
	}

	.name,
	.row {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.create {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: var(--space-3);
	}

	.create label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		flex: 1 1 200px;
	}

	.field {
		display: grid;
		gap: var(--space-2);
		margin: 0 0 var(--space-4);
		padding: 0;
		border: 0;
	}

	.field-label,
	legend {
		font-weight: 600;
		padding: 0;
		margin-bottom: var(--space-2);
	}

	.days {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.nav {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		margin-top: var(--space-4);
	}

	.grow {
		flex: 1;
	}
</style>
