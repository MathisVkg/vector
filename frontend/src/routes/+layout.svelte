<script lang="ts">
	import { page } from '$app/state';
	import { onMount } from 'svelte';
	import { accessState } from '#lib/api/access.svelte.js';
	import { api, ApiError } from '#lib/api/client.js';
	import favicon from '#lib/assets/favicon.svg';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import SessionBar from '#lib/components/training/SessionBar.svelte';
	import BottomTabBar from '#lib/components/ui/BottomTabBar.svelte';
	import Button from '#lib/components/ui/Button.svelte';
	import TopNav from '#lib/components/ui/TopNav.svelte';
	import { sectionOf, tabOf, topLinks } from '#lib/nav.js';
	import { m } from '#lib/paraglide/messages.js';
	import { logout as endSession } from '#lib/session.js';
	import { openSession } from '#lib/training/session.svelte.js';
	import '../app.css';
	import type { LayoutProps } from './$types';

	let { data, children }: LayoutProps = $props();

	const links = topLinks();
	let loggingOut = $state(false);
	// TASK-017: a session open on Today keeps its bar on every other page (Today shows its own)
	// the stored open session may have ended elsewhere (another device): check once
	onMount(() => {
		if (!data.me || !openSession.open) return;
		api.currentSession().then(
			(s) =>
				s.status === 'in_progress' ? openSession.begin(s.id, s.plan_session_id) : openSession.end(),
			(err) => {
				if (err instanceof ApiError && err.status === 404) openSession.end();
			}
		);
	});
	// TASK-017: the time zone is set from the browser the first time (Europe/Brussels until then);
	// the Profile page changes it later
	let zoneSent = false;
	$effect(() => {
		if (zoneSent || !data.me || data.me.profile.timezone) return;
		zoneSent = true;
		const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
		if (timezone) api.updateProfile({ timezone }).catch(() => (zoneSent = false));
	});
	const showSessionBar = $derived(
		Boolean(data.me && openSession.open) && page.url.pathname !== '/'
	);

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

{#if accessState.expired}
	<!-- TASK-020: Cloudflare Access expired; queued sets stay on this device until the reload -->
	<div class="access-banner" role="alert">
		<p>{m.access_expired()}</p>
		<Button variant="primary" onclick={() => location.reload()}>{m.access_reload()}</Button>
	</div>
{/if}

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
{#if showSessionBar}<SessionBar />{/if}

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

	.access-banner {
		position: sticky;
		top: 0;
		z-index: 50;
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: center;
		gap: var(--space-2) var(--space-3);
		padding: var(--space-2) var(--space-3);
		background: var(--surface);
		color: var(--text);
		border-bottom: 2px solid var(--warn);
	}

	.access-banner p {
		margin: 0;
	}

	/* TASK-017: the session bar never covers the end of a page (Finish / Stop on Today) */
	main {
		padding-bottom: calc(var(--space-5) + var(--restbar-lift, 0px));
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
