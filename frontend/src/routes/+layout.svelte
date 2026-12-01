<script lang="ts">
	import { goto, invalidate } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { api, clearCaches } from '#lib/api/client.js';
	import favicon from '#lib/assets/favicon.svg';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import { m } from '#lib/paraglide/messages.js';
	import '../app.css';
	import type { LayoutProps } from './$types';

	let { data, children }: LayoutProps = $props();

	const links = $derived(
		data.me
			? [
					{ href: resolve('/plan'), label: m.nav_plan, exact: false },
					{ href: resolve('/'), label: m.nav_status, exact: true },
					{ href: resolve('/exercises'), label: m.nav_exercises, exact: false },
					{ href: resolve('/rules'), label: m.nav_rules, exact: false },
					{ href: resolve('/setups'), label: m.nav_setups, exact: false },
					{ href: resolve('/profile'), label: m.nav_profile, exact: false },
					...(data.me.is_superuser
						? [{ href: resolve('/admin'), label: m.nav_admin, exact: false }]
						: [])
				]
			: []
	);

	function current(href: string, exact: boolean): boolean {
		const p = page.url.pathname;
		return exact ? p === href : p.startsWith(href);
	}

	let loggingOut = $state(false);

	async function logout() {
		loggingOut = true;
		try {
			await api.logout();
		} catch {
			// already logged out (e.g. the session expired): continue to the login page
		}
		clearCaches();
		await invalidate('app:auth');
		await goto(resolve('/login'));
		loggingOut = false;
	}
</script>

<svelte:head>
	<link rel="icon" href={favicon} />
	<title>{m.app_name()}</title>
</svelte:head>

<header>
	<div class="bar">
		<a class="brand" href={resolve('/')}>{m.app_name()}</a>
		{#if data.me}
			<nav aria-label={m.nav_main()}>
				{#each links as link (link.href)}
					<a href={link.href} aria-current={current(link.href, link.exact) ? 'page' : undefined}>
						{link.label()}
					</a>
				{/each}
			</nav>
			<div class="user">
				<span class="muted small name" title={data.me.email}>{data.me.profile.display_name}</span>
				<button type="button" onclick={logout} disabled={loggingOut}>{m.nav_logout()}</button>
			</div>
		{/if}
	</div>
</header>

<main>
	{#if data.authError}
		<ErrorBox error={data.authError} />
	{:else}
		{@render children()}
	{/if}
</main>

<style>
	header {
		background: var(--surface);
		border-bottom: 1px solid var(--border);
		position: sticky;
		top: 0;
		z-index: 10;
	}

	.bar {
		max-width: var(--max-width);
		margin: 0 auto;
		padding: 0.25rem var(--gap);
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.25rem var(--gap);
		min-height: 3.25rem;
	}

	.brand {
		font-family: var(--mono);
		font-weight: 700;
		font-size: 1.1rem;
		color: var(--text);
		text-decoration: none;
	}

	nav {
		display: flex;
		gap: 0.25rem;
		overflow-x: auto;
		order: 3;
		flex: 1 1 100%;
	}

	.user {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		margin-left: auto;
	}

	.name {
		max-width: 10rem;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	@media (min-width: 60rem) {
		nav {
			order: 0;
			flex: 0 1 auto;
			margin-left: auto;
		}

		.user {
			margin-left: 0;
		}
	}

	nav a {
		padding: 0.45rem 0.7rem;
		border-radius: var(--radius);
		color: var(--muted);
		text-decoration: none;
		white-space: nowrap;
	}

	nav a:hover {
		color: var(--text);
		background: var(--surface-2);
	}

	nav a[aria-current='page'] {
		color: var(--accent);
		background: var(--accent-soft);
		font-weight: 600;
	}
</style>
