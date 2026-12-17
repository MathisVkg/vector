<script lang="ts">
	// TASK-024: Profile in three sections – Training (default), Mobility, Account – chosen in the
	// URL (`?section=mobility`). PC: the section menu on the left (admins: System under "Admin");
	// phone: a segmented switch under the title.
	import { errorMessage } from '#lib/api/errors.js';
	import { invalidate } from '$app/navigation';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { ChevronRight, Dumbbell, HeartPulse, Plus, X } from '@lucide/svelte';
	import { api } from '#lib/api/client.js';
	import type { Limitation, Severity } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import MobilityCard from '#lib/components/MobilityCard.svelte';
	import AccountSection from '#lib/components/profile/AccountSection.svelte';
	import TrainingSection from '#lib/components/profile/TrainingSection.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import IconButton from '#lib/components/ui/IconButton.svelte';
	import SectionLayout from '#lib/components/ui/SectionLayout.svelte';
	import { jointLabel, severityLabel } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { sectionFrom, type SectionItem } from '#lib/sections.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const SEVERITIES: Severity[] = ['mild', 'severe'];
	const IDS = ['training', 'mobility', 'account'] as const;
	type SectionId = (typeof IDS)[number];

	const sections = $derived<SectionItem<SectionId>[]>([
		{
			id: 'training',
			label: m.profile_section_training(),
			note: m.profile_section_training_note()
		},
		{
			id: 'mobility',
			label: m.profile_section_mobility(),
			note: m.profile_section_mobility_note()
		},
		{ id: 'account', label: m.profile_section_account(), note: m.profile_section_account_note() }
	]);
	const current = $derived(sectionFrom(page.url, IDS));

	function initialLimitations(): Limitation[] {
		return data.limitations.ok ? data.limitations.data.map((l) => ({ ...l })) : [];
	}

	let limitations = $state<Limitation[]>(initialLimitations());
	let healthMsg = $state<{ ok: boolean; text: string } | null>(null);
	let consentChecked = $state(false);

	const rules = $derived(data.rules.ok ? data.rules.data : null);
	const consentAt = $derived(data.me.ok ? data.me.data.profile.health_consent_at : null);
	const joints = $derived(data.catalogue.ok ? data.catalogue.data.vocab.joints : []);

	async function giveConsent() {
		healthMsg = null;
		try {
			await api.setConsent(true);
			await invalidate('app:profile');
		} catch (err) {
			healthMsg = { ok: false, text: errorMessage(err) };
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
			healthMsg = { ok: false, text: errorMessage(err) };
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
			healthMsg = { ok: false, text: errorMessage(err) };
		}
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
	{@const me = data.me.data}
	<SectionLayout path={resolve('/profile')} {sections} {current} label={m.profile_sections()}>
		{#snippet menuFooter()}
			{#if me.is_superuser}
				<div class="admin-menu">
					<p class="overline">{m.admin_role_admin()}</p>
					<a href={resolve('/system')} data-admin-link>
						<span>{m.nav_system()}</span>
						<ChevronRight aria-hidden="true" />
					</a>
				</div>
			{/if}
		{/snippet}

		{#if current === 'training'}
			{#if !rules}
				{#if !data.rules.ok}<ErrorBox error={data.rules.error} />{/if}
			{:else}
				{#key me.id}
					<TrainingSection profile={me.profile} {rules} goals={data.goals} />
				{/key}
			{/if}

			<a class="setups-row" href={resolve('/setups')}>
				<Dumbbell aria-hidden="true" /><span>{m.nav_setups()}</span><ChevronRight
					aria-hidden="true"
					class="chev"
				/>
			</a>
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
		{:else if current === 'mobility'}
			{#if data.mobility}<MobilityCard initial={data.mobility} />{/if}
		{:else}
			<AccountSection {me} />
		{/if}
	</SectionLayout>
{/if}

<style>
	h2,
	h3 {
		margin: 0;
	}

	h3 {
		margin-top: var(--space-2);
		font-size: 16px;
	}

	/* the Setups link under the training cards */
	.setups-row {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		min-height: 52px;
		padding: 0 18px;
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: var(--radius-card);
		color: var(--text);
		text-decoration: none;
		font-size: 15px;
	}

	.setups-row:hover {
		background: var(--surface-2);
		color: var(--text);
	}

	.setups-row span {
		flex: 1;
	}

	.setups-row :global(svg) {
		width: 18px;
		height: 18px;
		color: var(--text-2);
	}

	.setups-row :global(.chev) {
		width: 16px;
		height: 16px;
		color: var(--faint);
	}

	/* PC menu: System under a small "Admin" label */
	.admin-menu {
		border-top: 1px solid var(--border-subtle);
		padding-top: var(--space-3);
	}

	.admin-menu .overline {
		margin: 0 0 var(--space-1) 14px;
	}

	.admin-menu a {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 10px 14px;
		border-radius: var(--radius-control);
		color: var(--text);
		text-decoration: none;
		font-weight: 600;
		font-size: 15px;
	}

	.admin-menu a:hover {
		background: var(--surface);
		color: var(--text);
	}

	.admin-menu :global(svg) {
		width: 16px;
		height: 16px;
		color: var(--faint);
	}

	.lim label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.health {
		margin-top: var(--space-2);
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
