<script lang="ts">
	import { errorMessage } from '#lib/api/errors.js';
	import { goto, invalidate } from '$app/navigation';
	import {
		Activity,
		ChevronRight,
		Download,
		Dumbbell,
		HeartPulse,
		KeyRound,
		LogOut,
		Plus,
		Smartphone,
		X
	} from '@lucide/svelte';
	import { resolve } from '$app/paths';
	import { ApiError, api, clearCaches } from '#lib/api/client.js';
	import type { Limitation, Profile, Severity } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import MobilityCard from '#lib/components/MobilityCard.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import Card from '#lib/components/ui/Card.svelte';
	import IconButton from '#lib/components/ui/IconButton.svelte';
	import Sheet from '#lib/components/ui/Sheet.svelte';
	import { goalLabel, jointLabel, label, levelLabel, message, severityLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { logout as endSession } from '#lib/session.js';
	import { parseNumber } from '#lib/setups/items.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const SEVERITIES: Severity[] = ['mild', 'severe'];

	function initialForm() {
		const p = data.me.ok ? data.me.data.profile : null;
		return {
			display_name: p?.display_name ?? '',
			goal_id: p?.goal_id ?? data.goals?.profile_goal ?? 'general_fitness',
			level: p?.level ?? 'beginner',
			sessions_per_week: p?.sessions_per_week ?? 3,
			max_session_min: p?.max_session_min ?? 60,
			finisher: p?.finisher ?? 'auto',
			rest_mode: p?.rest_mode ?? 'planned',
			timezone: p?.timezone ?? '',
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
	let deleteOpen = $state(false);
	let deleting = $state(false);
	// TASK-023: change password (the other sessions are logged out)
	let pw = $state({ current: '', next: '', repeat: '' });
	let pwMsg = $state<{ ok: boolean; text: string } | null>(null);
	let pwBusy = $state(false);

	const rules = $derived(data.rules.ok ? data.rules.data : null);
	const consentAt = $derived(data.me.ok ? data.me.data.profile.health_consent_at : null);
	const joints = $derived(data.catalogue.ok ? data.catalogue.data.vocab.joints : []);

	/** TASK-017: the browser's list of zones (the profile's own first when missing). */
	function timezones(current: string): string[] {
		const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
		const all = intl.supportedValuesOf?.('timeZone') ?? ['Europe/Brussels', 'UTC'];
		return current && !all.includes(current) ? [current, ...all] : all;
	}

	function range(min: number, max: number, step = 1): number[] {
		const out = [];
		for (let n = min; n <= max; n += step) out.push(n);
		return out;
	}

	function errorText(err: unknown): string {
		return errorMessage(err);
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
			goal_id: form.goal_id,
			level: form.level,
			sessions_per_week: Number(form.sessions_per_week),
			max_session_min: Number(form.max_session_min),
			finisher: form.finisher,
			rest_mode: form.rest_mode,
			...(form.timezone ? { timezone: form.timezone } : {}),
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

	async function changePassword(event: SubmitEvent) {
		event.preventDefault();
		pwMsg = null;
		if (pw.next.length < 10) {
			pwMsg = { ok: false, text: m.register_password_short({ n: '10' }) };
			return;
		}
		if (pw.next !== pw.repeat) {
			pwMsg = { ok: false, text: m.register_password_mismatch() };
			return;
		}
		pwBusy = true;
		try {
			await api.changePassword(pw.current, pw.next);
			pw = { current: '', next: '', repeat: '' };
			pwMsg = { ok: true, text: m.password_changed() };
		} catch (err) {
			pwMsg = { ok: false, text: errorText(err) };
		} finally {
			pwBusy = false;
		}
	}

	function openDelete() {
		deletePassword = '';
		deleteMsg = null;
		deleteOpen = true;
	}

	async function deleteAccount(event: SubmitEvent) {
		event.preventDefault();
		deleteMsg = null;
		deleting = true;
		try {
			await api.deleteAccount(deletePassword);
			deleteOpen = false;
			clearCaches();
			await invalidate('app:auth');
			await goto(resolve('/login'));
		} catch (err) {
			deleteMsg =
				err instanceof ApiError && err.detail === 'PASSWORD_INCORRECT'
					? m.data_delete_wrong_password()
					: errorText(err);
		} finally {
			deleting = false;
		}
	}

	let loggingOut = $state(false);
	async function logout() {
		loggingOut = true;
		await endSession();
		loggingOut = false;
	}
</script>

<div class="page-head">
	<div>
		<p class="eyebrow">{data.me.ok ? data.me.data.email : ''}</p>
		<h1>{m.profile_title()}</h1>
	</div>
</div>

{#if !data.me.ok}
	<ErrorBox error={data.me.error} />
{:else}
	<nav class="more" aria-label={m.profile_more()}>
		<ul>
			<li>
				<a href={resolve('/setups')}>
					<Dumbbell aria-hidden="true" /><span>{m.nav_setups()}</span><ChevronRight
						aria-hidden="true"
						class="chev"
					/>
				</a>
			</li>
			{#if data.me.data.is_superuser}
				<li>
					<a href={resolve('/system')}>
						<Activity aria-hidden="true" /><span>{m.nav_system()}</span><ChevronRight
							aria-hidden="true"
							class="chev"
						/>
					</a>
				</li>
			{/if}
			<li class="phone-only">
				<button type="button" onclick={logout} disabled={loggingOut}>
					<LogOut aria-hidden="true" /><span>{m.nav_logout()}</span>
				</button>
			</li>
		</ul>
	</nav>

	<div class="cards">
		<Card>
			<h2>{m.profile_training()}</h2>
			{#if !rules && !data.rules.ok}<ErrorBox error={data.rules.error} />{/if}
			{#if rules}
				<form class="fields" onsubmit={saveProfile}>
					<label class="wide">
						<span>{m.profile_display_name()}</span>
						<input type="text" maxlength="80" required bind:value={form.display_name} />
					</label>

					{#if data.goals}
						<label>
							<span>{m.profile_goal()}</span>
							<select bind:value={form.goal_id}>
								{#each data.goals.goals as g (g.id)}
									<option value={g.id}>{goalLabel(g.id)}</option>
								{/each}
							</select>
							<small class="muted">{message(`goal_${form.goal_id}_description`)}</small>
						</label>
					{/if}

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
						<span>{m.profile_rest()}</span>
						<select bind:value={form.rest_mode}>
							{#each ['planned', 'shorter', 'longer'] as const as r (r)}
								<option value={r}>{label('profile_rest', r)}</option>
							{/each}
						</select>
						<small class="muted">{m.profile_rest_help()}</small>
					</label>

					<label>
						<span>{m.profile_timezone()}</span>
						<select bind:value={form.timezone}>
							{#each timezones(form.timezone) as tz (tz)}
								<option value={tz}>{tz}</option>
							{/each}
						</select>
						<small class="muted">{m.profile_timezone_help()}</small>
					</label>

					<label>
						<span>{m.profile_bodyweight()}</span>
						<input type="text" inputmode="decimal" placeholder="70" bind:value={form.bodyweight} />
						<small class="muted">{m.profile_bodyweight_help()}</small>
					</label>

					<div class="wide actions">
						<Button type="submit" variant="primary">{m.common_save()}</Button>
						{#if profileMsg}
							<p class={profileMsg.ok ? 'ok-text' : 'form-error'} role="status">
								{profileMsg.text}
							</p>
						{/if}
					</div>
				</form>
			{/if}
		</Card>

		{#if data.mobility}<MobilityCard initial={data.mobility} />{/if}

		<!-- TASK-023: password, home screen, data export and closing the account -->
		<Card>
			<h2><KeyRound aria-hidden="true" class="h-icon" />{m.password_title()}</h2>
			<form class="pw" onsubmit={changePassword}>
				<!-- the account name, for password managers -->
				<input
					class="visually-hidden"
					type="email"
					autocomplete="username"
					value={data.me.ok ? data.me.data.email : ''}
					readonly
					tabindex="-1"
					aria-hidden="true"
				/>
				<label>
					<span>{m.password_current()}</span>
					<input type="password" autocomplete="current-password" required bind:value={pw.current} />
				</label>
				<label>
					<span>{m.password_new()}</span>
					<input
						type="password"
						autocomplete="new-password"
						required
						minlength="10"
						bind:value={pw.next}
					/>
					<small class="muted">{m.register_password_hint({ n: '10' })}</small>
				</label>
				<label>
					<span>{m.password_repeat()}</span>
					<input type="password" autocomplete="new-password" required bind:value={pw.repeat} />
				</label>
				<div class="actions">
					<Button type="submit" disabled={pwBusy}>{m.password_submit()}</Button>
					{#if pwMsg}
						<p class={pwMsg.ok ? 'ok-text' : 'form-error'} role="status">{pwMsg.text}</p>
					{/if}
				</div>
			</form>
		</Card>

		<Card>
			<h2><Smartphone aria-hidden="true" class="h-icon" />{m.homescreen_title()}</h2>
			<ul class="plain small">
				<li>{m.homescreen_iphone()}</li>
				<li>{m.homescreen_android()}</li>
			</ul>
		</Card>

		<Card>
			<h2>{m.data_title()}</h2>
			<p class="muted">{m.data_export_help()}</p>
			<div>
				<Button href={api.exportZipUrl} download>
					<Download aria-hidden="true" />{m.data_export()}
				</Button>
			</div>

			<h3>{m.data_delete()}</h3>
			<p class="small muted">{m.data_delete_help()}</p>
			<div>
				<Button variant="danger" onclick={openDelete}>{m.data_delete_open()}</Button>
			</div>
		</Card>
	</div>

	<!-- Health data is special-category data: kept apart, behind explicit consent. -->
	<section class="health" aria-labelledby="health-title">
		<p class="overline"><HeartPulse aria-hidden="true" />{m.health_separate()}</p>
		<h2 id="health-title">{m.health_title()}</h2>
		<div class="notice">
			<p>{m.health_consent_text()}</p>
			<p class="small">{m.health_not_medical()}</p>
		</div>

		{#if !consentAt}
			<label class="check">
				<input type="checkbox" bind:checked={consentChecked} />
				{m.health_consent_checkbox()}
			</label>
			<div>
				<Button variant="primary" disabled={!consentChecked} onclick={giveConsent}>
					{m.health_consent_give()}
				</Button>
			</div>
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
					<IconButton
						label={m.health_remove_limitation({ joint: jointLabel(lim.joint) })}
						onclick={() => limitations.splice(i, 1)}
					>
						<X aria-hidden="true" />
					</IconButton>
				</div>
			{/each}
			<div class="row">
				<Button onclick={addLimitation} disabled={limitations.length >= joints.length}>
					<Plus aria-hidden="true" />{m.health_add_limitation()}
				</Button>
				<Button variant="primary" onclick={saveLimitations}>{m.common_save()}</Button>
			</div>
			<p class="small muted">{m.health_severity_help()}</p>
			<div class="row">
				<Button variant="danger" onclick={withdrawConsent}>{m.health_withdraw()}</Button>
			</div>
		{/if}
		{#if healthMsg}
			<p class={healthMsg.ok ? 'ok-text' : 'form-error'} role="status">{healthMsg.text}</p>
		{/if}
	</section>
{/if}

<Sheet bind:open={deleteOpen} title={m.data_delete_title()}>
	<form class="del" onsubmit={deleteAccount}>
		<p>{m.data_delete_text()}</p>
		<p class="small muted">{m.data_delete_steps()}</p>
		<label>
			<span>{m.data_delete_password()}</span>
			<input type="password" autocomplete="current-password" required bind:value={deletePassword} />
		</label>
		{#if deleteMsg}<p class="form-error" role="alert">{deleteMsg}</p>{/if}
		<div class="del-actions">
			<Button type="button" onclick={() => (deleteOpen = false)}>{m.data_delete_cancel()}</Button>
			<Button type="submit" variant="danger" disabled={deleting}>
				{m.data_delete_confirm_button()}
			</Button>
		</div>
	</form>
</Sheet>

<style>
	.pw {
		display: grid;
		gap: var(--space-3);
		max-width: 420px;
	}

	.pw label,
	.del label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.del {
		display: grid;
		gap: var(--space-3);
	}

	.del p {
		margin: 0;
	}

	.del-actions {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		justify-content: flex-end;
	}

	ul.plain {
		margin: 0;
		padding-left: 1.1em;
		display: grid;
		gap: var(--space-1);
	}

	:global(.h-icon) {
		width: 1em;
		height: 1em;
		vertical-align: -0.12em;
		margin-right: 0.35em;
	}

	h2,
	h3 {
		margin: 0;
	}

	h3 {
		margin-top: var(--space-2);
		font-size: 16px;
	}

	.more ul {
		list-style: none;
		margin: 0 0 var(--space-4);
		padding: 0;
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: var(--radius-card);
		overflow: hidden;
	}

	.more li + li {
		border-top: 1px solid var(--border-subtle);
	}

	.more a,
	.more button {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		width: 100%;
		min-height: 52px;
		padding: 0 18px;
		background: none;
		border: 0;
		border-radius: 0;
		color: var(--text);
		text-decoration: none;
		font: inherit;
		font-size: 15px;
		text-align: left;
	}

	.more a:hover,
	.more button:hover {
		background: var(--surface-2);
		color: var(--text);
	}

	.more span {
		flex: 1;
	}

	.more :global(svg) {
		width: 18px;
		height: 18px;
		color: var(--text-2);
	}

	.more :global(.chev) {
		width: 16px;
		height: 16px;
		color: var(--faint);
	}

	@media (min-width: 800px) {
		.phone-only {
			display: none;
		}
	}

	.fields {
		display: grid;
		gap: var(--space-4);
		grid-template-columns: repeat(auto-fit, minmax(min(100%, 16rem), 1fr));
	}

	.fields .wide {
		grid-column: 1 / -1;
	}

	.fields label,
	.lim label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.cards {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.actions {
		display: flex;
		align-items: center;
		gap: var(--space-3);
	}

	.actions p {
		margin: 0;
	}

	.health {
		margin-top: var(--space-6);
		padding: var(--space-4) 18px;
		border: 1px dashed var(--border-strong);
		border-radius: var(--radius-card);
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.health .overline {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		margin: 0;
	}

	.health .overline :global(svg) {
		width: 14px;
		height: 14px;
	}

	.notice {
		background: var(--surface-2);
		border-radius: var(--radius-control);
		padding: 10px 14px;
	}

	.notice p {
		margin: var(--space-1) 0;
	}

	.check {
		display: flex;
		gap: var(--space-2);
		align-items: flex-start;
	}

	.lim {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2) var(--space-3);
		align-items: flex-end;
		padding: var(--space-2) 0;
		border-bottom: 1px solid var(--border);
	}

	.row {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-3);
		align-items: flex-end;
	}

	.health p {
		margin: 0;
	}
</style>
