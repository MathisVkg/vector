<script lang="ts">
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ApiError, api, clearCaches } from '#lib/api/client.js';
	import type { Limitation, Profile, Severity } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import { jointLabel, label, levelLabel, modeLabel, severityLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { parseNumber } from '#lib/setups/items.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const SEVERITIES: Severity[] = ['mild', 'severe'];

	function initialForm() {
		const p = data.me.ok ? data.me.data.profile : null;
		return {
			display_name: p?.display_name ?? '',
			goal_mode: p?.goal_mode ?? 'general_fitness',
			level: p?.level ?? 'beginner',
			sessions_per_week: p?.sessions_per_week ?? 3,
			max_session_min: p?.max_session_min ?? 60,
			finisher: p?.finisher ?? 'auto',
			bodyweight: p?.bodyweight_kg === null || p === null ? '' : String(p.bodyweight_kg)
		};
	}

	function initialLimitations(): Limitation[] {
		return data.limitations.ok ? data.limitations.data.map((l) => ({ ...l })) : [];
	}

	let form = $state(initialForm());
	let limitations = $state<Limitation[]>(initialLimitations());
	let profileMsg = $state<{ ok: boolean; text: string } | null>(null);
	let healthMsg = $state<{ ok: boolean; text: string } | null>(null);
	let consentChecked = $state(false);
	let deletePassword = $state('');
	let deleteMsg = $state<string | null>(null);

	const rules = $derived(data.rules.ok ? data.rules.data : null);
	const consentAt = $derived(data.me.ok ? data.me.data.profile.health_consent_at : null);
	const joints = $derived(data.catalogue.ok ? data.catalogue.data.vocab.joints : []);

	function range(min: number, max: number, step = 1): number[] {
		const out = [];
		for (let n = min; n <= max; n += step) out.push(n);
		return out;
	}

	function errorText(err: unknown): string {
		return err instanceof ApiError ? (err.detail ?? err.message) : String(err);
	}

	async function saveProfile(event: SubmitEvent) {
		event.preventDefault();
		profileMsg = null;
		const bodyweight = form.bodyweight.trim() ? parseNumber(form.bodyweight) : null;
		if (form.bodyweight.trim() && bodyweight === null) {
			profileMsg = { ok: false, text: m.profile_bodyweight_invalid() };
			return;
		}
		const update: Partial<Profile> = {
			display_name: form.display_name.trim(),
			goal_mode: form.goal_mode,
			level: form.level,
			sessions_per_week: Number(form.sessions_per_week),
			max_session_min: Number(form.max_session_min),
			finisher: form.finisher,
			bodyweight_kg: bodyweight
		};
		try {
			await api.updateProfile(update);
			profileMsg = { ok: true, text: m.common_saved() };
			await invalidate('app:auth'); // the name in the top bar
		} catch (err) {
			profileMsg = { ok: false, text: errorText(err) };
		}
	}

	async function giveConsent() {
		healthMsg = null;
		try {
			await api.setConsent(true);
			await invalidate('app:profile');
		} catch (err) {
			healthMsg = { ok: false, text: errorText(err) };
		}
	}

	async function withdrawConsent() {
		if (!confirm(m.health_withdraw_confirm())) return;
		healthMsg = null;
		try {
			await api.setConsent(false);
			limitations = [];
			consentChecked = false;
			await invalidate('app:profile');
		} catch (err) {
			healthMsg = { ok: false, text: errorText(err) };
		}
	}

	function addLimitation() {
		const free = joints.find((j) => !limitations.some((l) => l.joint === j));
		if (free) limitations.push({ joint: free, severity: 'mild', note: null });
	}

	async function saveLimitations() {
		healthMsg = null;
		try {
			limitations = await api.setLimitations(
				limitations.map((l) => ({ ...l, note: l.note?.trim() || null }))
			);
			healthMsg = { ok: true, text: m.common_saved() };
		} catch (err) {
			healthMsg = { ok: false, text: errorText(err) };
		}
	}

	async function exportData() {
		const payload = await api.exportData();
		const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
		const url = URL.createObjectURL(blob);
		const a = document.createElement('a');
		a.href = url;
		a.download = `vector-export-${new Date().toISOString().slice(0, 10)}.json`;
		a.click();
		URL.revokeObjectURL(url);
	}

	async function deleteAccount(event: SubmitEvent) {
		event.preventDefault();
		deleteMsg = null;
		if (!confirm(m.data_delete_confirm())) return;
		try {
			await api.deleteAccount(deletePassword);
			clearCaches();
			await invalidate('app:auth');
			await goto(resolve('/login'));
		} catch (err) {
			deleteMsg =
				err instanceof ApiError && err.detail === 'PASSWORD_INCORRECT'
					? m.data_delete_wrong_password()
					: errorText(err);
		}
	}
</script>

<h1>{m.profile_title()}</h1>

{#if !data.me.ok}
	<ErrorBox error={data.me.error} />
{:else}
	<section class="card">
		<h2>{m.profile_training()}</h2>
		{#if !rules && !data.rules.ok}<ErrorBox error={data.rules.error} />{/if}
		{#if rules}
			<form class="stack" onsubmit={saveProfile}>
				<label>
					<span>{m.profile_display_name()}</span>
					<input type="text" maxlength="80" required bind:value={form.display_name} />
				</label>

				<label>
					<span>{m.profile_goal_mode()}</span>
					<select bind:value={form.goal_mode}>
						{#each rules.rule_set.goal_modes as mode (mode)}
							<option value={mode}>{modeLabel(mode)}</option>
						{/each}
					</select>
					<small class="muted">{label('help_mode', form.goal_mode)}</small>
				</label>

				<label>
					<span>{m.profile_level()}</span>
					<select bind:value={form.level}>
						{#each rules.rule_set.levels as level (level)}
							<option value={level}>{levelLabel(level)}</option>
						{/each}
					</select>
					<small class="muted">{label('help_level', form.level)}</small>
				</label>

				<label>
					<span>{m.profile_sessions_per_week()}</span>
					<select bind:value={form.sessions_per_week}>
						{#each range(rules.rule_set.inputs.sessions_per_week.min, rules.rule_set.inputs.sessions_per_week.max) as n (n)}
							<option value={n}>{n}</option>
						{/each}
					</select>
				</label>

				<label>
					<span>{m.profile_max_session_min()}</span>
					<select bind:value={form.max_session_min}>
						{#each range(rules.rule_set.inputs.max_session_min.min, rules.rule_set.inputs.max_session_min.max, 5) as n (n)}
							<option value={n}>{m.profile_minutes({ n: String(n) })}</option>
						{/each}
					</select>
					<small class="muted">{m.profile_max_session_help()}</small>
				</label>

				<label>
					<span>{m.profile_finisher()}</span>
					<select bind:value={form.finisher}>
						{#each rules.session.finisher.settings as s (s)}
							<option value={s}>{label('finisher', s)}</option>
						{/each}
					</select>
					<small class="muted">{m.profile_finisher_help()}</small>
				</label>

				<label>
					<span>{m.profile_bodyweight()}</span>
					<input type="text" inputmode="decimal" placeholder="70" bind:value={form.bodyweight} />
					<small class="muted">{m.profile_bodyweight_help()}</small>
				</label>

				{#if profileMsg}
					<p class={profileMsg.ok ? 'ok-text' : 'form-error'} role="status">{profileMsg.text}</p>
				{/if}
				<div><button type="submit" class="primary">{m.common_save()}</button></div>
			</form>
		{/if}
	</section>

	<section class="card">
		<h2>{m.health_title()}</h2>
		<div class="notice">
			<p>{m.health_consent_text()}</p>
			<p class="small">{m.health_not_medical()}</p>
		</div>

		{#if !consentAt}
			<label class="check">
				<input type="checkbox" bind:checked={consentChecked} />
				{m.health_consent_checkbox()}
			</label>
			<button type="button" class="primary" disabled={!consentChecked} onclick={giveConsent}>
				{m.health_consent_give()}
			</button>
		{:else}
			<p class="small muted">
				{m.health_consent_given({ date: new Date(consentAt).toLocaleDateString() })}
			</p>
			<h3>{m.health_limitations()}</h3>
			<p class="small muted">{m.health_limitations_help()}</p>
			{#each limitations as lim, i (i)}
				<div class="lim">
					<label>
						<span>{m.health_joint()}</span>
						<select bind:value={lim.joint}>
							{#each joints as j (j)}<option value={j}>{jointLabel(j)}</option>{/each}
						</select>
					</label>
					<label>
						<span>{m.health_severity()}</span>
						<select bind:value={lim.severity}>
							{#each SEVERITIES as s (s)}<option value={s}>{severityLabel(s)}</option>{/each}
						</select>
					</label>
					<label class="grow">
						<span>{m.health_note()}</span>
						<input type="text" maxlength="500" bind:value={lim.note} />
					</label>
					<button type="button" class="small-btn" onclick={() => limitations.splice(i, 1)}>
						{m.common_remove()}
					</button>
				</div>
			{/each}
			<div class="row">
				<button
					type="button"
					onclick={addLimitation}
					disabled={limitations.length >= joints.length}
				>
					+ {m.health_add_limitation()}
				</button>
				<button type="button" class="primary" onclick={saveLimitations}>{m.common_save()}</button>
			</div>
			<p class="small muted">{m.health_severity_help()}</p>
			<div class="row">
				<button type="button" class="danger" onclick={withdrawConsent}>
					{m.health_withdraw()}
				</button>
			</div>
		{/if}
		{#if healthMsg}
			<p class={healthMsg.ok ? 'ok-text' : 'form-error'} role="status">{healthMsg.text}</p>
		{/if}
	</section>

	<section class="card">
		<h2>{m.data_title()}</h2>
		<p>{m.data_export_help()}</p>
		<button type="button" onclick={exportData}>{m.data_export()}</button>

		<h3>{m.data_delete()}</h3>
		<p class="small">{m.data_delete_help()}</p>
		<form class="row" onsubmit={deleteAccount}>
			<label class="grow">
				<span>{m.data_delete_password()}</span>
				<input
					type="password"
					autocomplete="current-password"
					required
					bind:value={deletePassword}
				/>
			</label>
			<button type="submit" class="danger">{m.data_delete()}</button>
		</form>
		{#if deleteMsg}<p class="form-error" role="alert">{deleteMsg}</p>{/if}
	</section>
{/if}

<style>
	.stack {
		display: grid;
		gap: 0.9rem;
		max-width: 32rem;
	}

	.stack label,
	.lim label,
	.row label {
		display: flex;
		flex-direction: column;
		gap: 0.2rem;
	}

	.notice {
		background: var(--surface-2);
		border-radius: var(--radius);
		padding: 0.5rem 0.75rem;
		margin-bottom: 0.75rem;
	}

	.notice p {
		margin: 0.25rem 0;
	}

	.check {
		display: flex;
		gap: 0.5rem;
		align-items: flex-start;
		margin-bottom: 0.75rem;
	}

	.lim {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem 0.75rem;
		align-items: flex-end;
		padding: 0.5rem 0;
		border-bottom: 1px solid var(--border);
	}

	.row {
		display: flex;
		flex-wrap: wrap;
		gap: 0.75rem;
		align-items: flex-end;
		margin-top: 0.75rem;
	}

	.ok-text {
		color: var(--ok);
	}
</style>
