<script lang="ts">
	// Phone tab bar (< 800 px): Today · Plan · Exercises · History · Profile, icons + labels.
	import { resolve } from '$app/paths';
	import { CalendarDays, Dumbbell, History, User, Zap } from '@lucide/svelte';
	import { label } from '../../i18n.js';
	import { TAB_LINKS, type NavId } from '../../nav.js';
	import { m } from '../../paraglide/messages.js';

	let { active }: { active: NavId } = $props();

	const ICONS = {
		today: Zap,
		plan: CalendarDays,
		exercises: Dumbbell,
		history: History,
		profile: User
	} as const;
</script>

<nav class="tabbar" aria-label={m.nav_main()}>
	{#each TAB_LINKS as link (link.id)}
		{@const Icon = ICONS[link.id]}
		<a href={resolve(link.href)} aria-current={active === link.id ? 'page' : undefined}>
			<Icon aria-hidden="true" />
			<span>{label('nav', link.id)}</span>
		</a>
	{/each}
</nav>

<style>
	.tabbar {
		display: none;
	}

	@media (max-width: 799px) {
		.tabbar {
			position: fixed;
			left: 0;
			right: 0;
			bottom: 0;
			z-index: 30;
			display: flex;
			justify-content: space-around;
			align-items: stretch;
			height: calc(var(--tabbar-height) + env(safe-area-inset-bottom));
			padding: 0 env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
			background: var(--surface-nav);
			border-top: 1px solid var(--border-subtle);
		}

		a {
			flex: 1;
			display: flex;
			flex-direction: column;
			align-items: center;
			justify-content: center;
			gap: 4px;
			min-height: var(--touch);
			color: var(--muted);
			text-decoration: none;
			font-size: 12px;
		}

		a :global(svg) {
			width: 22px;
			height: 22px;
		}

		a[aria-current='page'] {
			color: var(--accent);
			font-weight: 600;
		}
	}
</style>
