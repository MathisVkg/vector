<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import favicon from '#lib/assets/favicon.svg';
	import { m } from '#lib/paraglide/messages.js';
	import '../app.css';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();

	const links = [
		{ href: resolve('/'), label: m.nav_status, match: (p: string) => p === resolve('/') },
		{
			href: resolve('/exercises'),
			label: m.nav_exercises,
			match: (p: string) => p.startsWith(resolve('/exercises'))
		},
		{
			href: resolve('/rules'),
			label: m.nav_rules,
			match: (p: string) => p.startsWith(resolve('/rules'))
		}
	];
</script>

<svelte:head>
	<link rel="icon" href={favicon} />
	<title>{m.app_name()}</title>
</svelte:head>

<header>
	<div class="bar">
		<a class="brand" href={resolve('/')}>{m.app_name()}</a>
		<nav aria-label={m.nav_main()}>
			{#each links as link (link.href)}
				<a href={link.href} aria-current={link.match(page.url.pathname) ? 'page' : undefined}>
					{link.label()}
				</a>
			{/each}
		</nav>
	</div>
</header>

<main>
	{@render children()}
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
		padding: 0 var(--gap);
		display: flex;
		align-items: center;
		gap: var(--gap);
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
		margin-left: auto;
		overflow-x: auto;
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
