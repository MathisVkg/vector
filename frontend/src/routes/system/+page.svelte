<script lang="ts">
	// TASK-024: System in four sections – Overview (default), People, Services, Planner tools –
	// chosen in the URL (`?section=people`). PC: the section menu on the left; phone: a
	// segmented switch (Overview / People / Services / Tools). People has a small orange badge
	// while an account waits to be deleted for good.
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import { ArrowLeft } from '@lucide/svelte';
	import AdminPanel from '#lib/components/system/AdminPanel.svelte';
	import AssistantPanel from '#lib/components/system/AssistantPanel.svelte';
	import BackupsPanel from '#lib/components/system/BackupsPanel.svelte';
	import BackupsView from '#lib/components/system/BackupsView.svelte';
	import EmailPanel from '#lib/components/system/EmailPanel.svelte';
	import OverviewSection from '#lib/components/system/OverviewSection.svelte';
	import ToolsSection from '#lib/components/system/ToolsSection.svelte';
	import SectionLayout from '#lib/components/ui/SectionLayout.svelte';
	import { m } from '#lib/paraglide/messages.js';
	import { sectionFrom, sectionHref, type SectionItem } from '#lib/sections.js';
	import { SYSTEM_SECTIONS, pendingDeletion, type SystemSection } from '#lib/system/status.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const path = resolve('/system');
	const pending = $derived(pendingDeletion(data.users.ok ? data.users.data : null));
	const sections = $derived<SectionItem<SystemSection>[]>([
		{ id: 'overview', label: m.system_section_overview(), note: m.system_section_overview_note() },
		{
			id: 'people',
			label: m.system_section_people(),
			note: m.system_section_people_note(),
			badge: pending ? m.system_people_pending({ n: String(pending) }) : null
		},
		{ id: 'services', label: m.system_section_services(), note: m.system_section_services_note() },
		{
			id: 'tools',
			label: m.system_section_tools(),
			note: m.system_section_tools_note(),
			short: m.system_section_tools_short()
		}
	]);
	const current = $derived(sectionFrom(page.url, SYSTEM_SECTIONS));
	// TASK-027: Services → Backups → Manage backups
	const backups = $derived(page.url.searchParams.get('view') === 'backups');
	const hrefOf = (id: SystemSection) => sectionHref(path, id, SYSTEM_SECTIONS);
</script>

<div class="page-head">
	<div>
		<a class="back" href={resolve('/profile')}>
			<ArrowLeft aria-hidden="true" />{m.system_back_profile()}
		</a>
		<h1>{m.nav_system()}</h1>
	</div>
</div>

<SectionLayout {path} {sections} {current} label={m.system_sections()}>
	{#if current === 'overview'}
		<OverviewSection
			health={data.health}
			system={data.system}
			rules={data.rules}
			catalogue={data.catalogue}
			email={data.email}
			llm={data.llm}
			{hrefOf}
		/>
	{:else if current === 'people'}
		<AdminPanel invites={data.invites} users={data.users} />
	{:else if current === 'services'}
		{#if backups}
			<BackupsView backHref={hrefOf('services')} />
		{:else}
			<EmailPanel email={data.email} />
			<AssistantPanel status={data.llm} calls={data.llmCalls} />
			<BackupsPanel system={data.system} manageHref={`${hrefOf('services')}&view=backups`} />
		{/if}
	{:else}
		<ToolsSection
			rules={data.rules}
			catalogue={data.catalogue}
			goals={data.goals}
			rulesContent={data.rulesContent}
			goalTestJob={data.goalTestJob}
		/>
	{/if}
</SectionLayout>

<style>
	.back {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		margin-bottom: var(--space-1);
		color: var(--muted);
		font-size: 14px;
		text-decoration: none;
	}

	.back:hover {
		color: var(--text);
	}

	.back :global(svg) {
		width: 16px;
		height: 16px;
	}
</style>
