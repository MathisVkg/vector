<script lang="ts">
	// TASK-024 / 026: Profile in five sections – Training (default), Setups, Mobility, Health,
	// Account – chosen in the URL (`?section=mobility`). PC: the section menu on the left (admins:
	// System under "Admin"); phone: a switch under the title that scrolls sideways.
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { ChevronRight } from '@lucide/svelte';
	import type { Limitation } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import MobilityCard from '#lib/components/MobilityCard.svelte';
	import AccountSection from '#lib/components/profile/AccountSection.svelte';
	import HealthSection from '#lib/components/profile/HealthSection.svelte';
	import SetupsSection from '#lib/components/profile/SetupsSection.svelte';
	import TrainingSection from '#lib/components/profile/TrainingSection.svelte';
	import SectionLayout from '#lib/components/ui/SectionLayout.svelte';
	import { m } from '#lib/paraglide/messages.js';
	import { sectionFrom, type SectionItem } from '#lib/sections.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const IDS = ['training', 'setups', 'mobility', 'health', 'account'] as const;
	type SectionId = (typeof IDS)[number];

	const sections = $derived<SectionItem<SectionId>[]>([
		{
			id: 'training',
			label: m.profile_section_training(),
			note: m.profile_section_training_note()
		},
		{ id: 'setups', label: m.profile_section_setups(), note: m.profile_section_setups_note() },
		{
			id: 'mobility',
			label: m.profile_section_mobility(),
			note: m.profile_section_mobility_note()
		},
		{ id: 'health', label: m.profile_section_health(), note: m.profile_section_health_note() },
		{ id: 'account', label: m.profile_section_account(), note: m.profile_section_account_note() }
	]);
	const current = $derived(sectionFrom(page.url, IDS));

	function initialLimitations(): Limitation[] {
		return data.limitations.ok ? data.limitations.data.map((l) => ({ ...l })) : [];
	}

	let limitations = $state<Limitation[]>(initialLimitations());

	const rules = $derived(data.rules.ok ? data.rules.data : null);
	const consentAt = $derived(data.me.ok ? data.me.data.profile.health_consent_at : null);
	const joints = $derived(data.catalogue.ok ? data.catalogue.data.vocab.joints : []);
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
		{:else if current === 'setups'}
			<SetupsSection setups={data.setups} />
		{:else if current === 'mobility'}
			{#if data.mobility}<MobilityCard initial={data.mobility} />{/if}
		{:else if current === 'health'}
			<HealthSection bind:limitations {consentAt} {joints} />
		{:else}
			<AccountSection {me} />
		{/if}
	</SectionLayout>
{/if}

<style>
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
</style>
