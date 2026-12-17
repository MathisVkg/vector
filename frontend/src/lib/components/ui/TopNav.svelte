<script lang="ts">
	// Desktop top bar (≥ 800 px): logo, main links, user and logout (System: from Profile).
	import { resolve } from '$app/paths';
	import { LogOut } from '@lucide/svelte';
	import { message } from '../../i18n.js';
	import type { NavId, NavLink } from '../../nav.js';
	import { m } from '../../paraglide/messages.js';
	import { NAV_ICONS } from './navIcons.js';

	let {
		links,
		active,
		name,
		onlogout,
		busy = false
	}: {
		links: NavLink[];
		active: NavId | null;
		name: string | null;
		onlogout?: () => void;
		busy?: boolean;
	} = $props();
</script>

<header class="topnav">
	<a class="logo" href={resolve('/')} aria-label="vector – {m.nav_today()}">vector<span>.</span></a>
	{#if name !== null}
		<nav aria-label={m.nav_main()}>
			{#each links as link (link.id)}
				{@const Icon = NAV_ICONS[link.icon]}
				<a href={resolve(link.href)} aria-current={active === link.id ? 'page' : undefined}>
					<Icon aria-hidden="true" />{message(link.labelKey)}
				</a>
			{/each}
		</nav>
		<div class="user">
			<span class="name" title={name}>{name}</span>
			<button
				type="button"
				class="logout"
				onclick={onlogout}
				disabled={busy}
				aria-label={m.nav_logout()}
			>
				<LogOut aria-hidden="true" />
			</button>
		</div>
	{/if}
</header>

<style>
	.topnav {
		display: flex;
		align-items: center;
		gap: var(--space-5);
		min-height: var(--topnav-height);
		padding: 0 var(--space-6);
		border-bottom: 1px solid var(--border-subtle);
		background: var(--bg);
		position: sticky;
		top: 0;
		z-index: 20;
	}

	.logo {
		font: 700 20px var(--font-display);
		letter-spacing: -0.02em;
		color: var(--text);
		text-decoration: none;
	}

	.logo span {
		color: var(--accent);
	}

	nav {
		display: flex;
		gap: 4px;
		margin-left: auto;
	}

	/* TASK-015: restored (TASK-014 dropped this rule together with the System link) */
	nav a {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		padding: 8px 14px;
		border-radius: 10px;
		color: var(--muted);
		text-decoration: none;
		font-size: 15px;
	}

	nav a :global(svg) {
		width: 17px;
		height: 17px;
	}

	nav a:hover {
		color: var(--text);
		background: var(--surface-2);
	}

	nav a[aria-current='page'] {
		background: var(--surface-2);
		color: var(--text);
		font-weight: 600;
	}

	.user {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.name {
		max-width: 9rem;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--muted);
		font-size: 13px;
	}

	.logout {
		width: var(--touch);
		padding: 0;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border-color: transparent;
		color: var(--muted);
	}

	.logout :global(svg) {
		width: 18px;
		height: 18px;
	}

	@media (max-width: 799px) {
		.topnav {
			padding: 0 18px;
			min-height: 52px;
		}

		nav,
		.name {
			display: none;
		}

		.user {
			margin-left: auto;
		}
	}
</style>
