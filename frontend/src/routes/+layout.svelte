<script lang="ts">
	import { page } from '$app/state';
	import favicon from '#lib/assets/favicon.svg';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import BottomTabBar from '#lib/components/ui/BottomTabBar.svelte';
	import TopNav from '#lib/components/ui/TopNav.svelte';
	import { sectionOf, tabOf, topLinks } from '#lib/nav.js';
	import { m } from '#lib/paraglide/messages.js';
	import { logout as endSession } from '#lib/session.js';
	import '../app.css';
	import type { LayoutProps } from './$types';

	let { data, children }: LayoutProps = $props();

	const links = $derived(topLinks(data.me?.is_superuser ?? false));
	let loggingOut = $state(false);

	async function logout() {
		loggingOut = true;
		await endSession();
		loggingOut = false;
	}
</script>

<svelte:head>
	<link rel="icon" href={favicon} />
	<title>{m.app_name()}</title>
</svelte:head>

<a class="skip" href="#content">{m.nav_skip()}</a>

<TopNav
	{links}
	active={sectionOf(page.url.pathname)}
	name={data.me ? data.me.profile.display_name : null}
	onlogout={logout}
	busy={loggingOut}
/>

<main id="content" class:with-tabs={data.me}>
	{#if data.authError}
		<ErrorBox error={data.authError} />
	{:else}
		{@render children()}
	{/if}
</main>

{#if data.me}
	<BottomTabBar active={tabOf(page.url.pathname)} />
{/if}

<style>
	.skip {
		position: absolute;
		left: -999px;
		top: 0;
		z-index: 100;
		padding: var(--space-2) var(--space-3);
		background: var(--accent);
		color: var(--on-accent);
	}

	.skip:focus {
		left: var(--space-2);
	}

	@media (max-width: 799px) {
		.with-tabs {
			/* never hide content behind the tab bar */
			padding-bottom: calc(
				var(--tabbar-height) + env(safe-area-inset-bottom) + var(--space-5) +
					var(--restbar-lift, 0px)
			);
		}

		:global(:root) {
			--tabbar-offset: calc(var(--tabbar-height) + env(safe-area-inset-bottom));
		}
	}
</style>
