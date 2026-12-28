<script lang="ts" generics="T extends string">
	// TASK-024: a page split into sections. PC (≥ 800 px): the section menu on the left (label,
	// one-line note; the active one has a background and an accent bar), the chosen section on
	// the right. Phone: the same sections as a segmented switch under the page title. Plain
	// links (`?section=…`): reload, back and opening in a new tab work.
	import type { Snippet } from 'svelte';
	import { centredScroll, sectionHref, SWITCH_FIT, type SectionItem } from '../../sections.js';

	let {
		path,
		sections,
		current,
		label,
		menuFooter,
		children
	}: {
		path: string;
		sections: SectionItem<T>[];
		current: T;
		label: string;
		/** extra menu entries under the sections (PC only), e.g. the admin link */
		menuFooter?: Snippet;
		children: Snippet;
	} = $props();

	const ids = $derived(sections.map((s) => s.id));
	const href = (id: T) => sectionHref(path, id, ids);

	// TASK-026: more than four sections scroll sideways on the phone; the active one is kept in
	// view (on opening the page and on every switch)
	const scrolls = $derived(sections.length > SWITCH_FIT);
	let row: HTMLElement | undefined = $state();
	$effect(() => {
		const item = row?.querySelector<HTMLElement>(`[data-section="${current}"]`);
		if (!row || !item || !scrolls) return;
		const nav = row;
		const centre = () => (nav.scrollLeft = centredScroll(nav, item));
		centre();
		void document.fonts.ready.then(centre); // the labels get wider once the font is loaded
	});
</script>

<!-- the links build on `path`, which the page resolved (resolve()) -->
<!-- eslint-disable svelte/no-navigation-without-resolve -->
<div class="sections">
	<nav
		class="switch"
		class:scrolls
		aria-label={label}
		style="--n: {sections.length}"
		bind:this={row}
	>
		{#each sections as s (s.id)}
			<a
				href={href(s.id)}
				data-sveltekit-noscroll
				data-section={s.id}
				aria-current={s.id === current ? 'page' : undefined}
				class:on={s.id === current}
			>
				{s.short ?? s.label}
				{#if s.badge}<span class="dot" aria-label={s.badge}></span>{/if}
			</a>
		{/each}
	</nav>

	<nav class="menu" aria-label={label}>
		<ul>
			{#each sections as s (s.id)}
				<li>
					<a
						href={href(s.id)}
						data-sveltekit-noscroll
						data-section={s.id}
						aria-current={s.id === current ? 'page' : undefined}
						class:on={s.id === current}
					>
						<span class="label">
							{s.label}
							{#if s.badge}<span class="badge warn">{s.badge}</span>{/if}
						</span>
						<span class="note">{s.note}</span>
					</a>
				</li>
			{/each}
		</ul>
		{#if menuFooter}{@render menuFooter()}{/if}
	</nav>

	<div class="body">
		{@render children()}
	</div>
</div>

<style>
	.sections {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: var(--space-4);
		align-items: start;
	}

	.body {
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	/* phone: the segmented switch (the look of SegmentedControl) */
	.switch {
		display: grid;
		grid-template-columns: repeat(var(--n), minmax(0, 1fr));
		gap: 4px;
		padding: 4px;
		border-radius: 10px;
		background: var(--surface-sunken);
	}

	.switch a {
		position: relative;
		display: flex;
		align-items: center;
		justify-content: center;
		min-height: 40px;
		padding: 0 var(--space-1);
		border-radius: var(--radius-chip);
		color: var(--muted);
		font: 500 13px var(--font);
		text-decoration: none;
		text-align: center;
		min-width: 0;
		overflow-wrap: anywhere;
	}

	.switch.scrolls {
		position: relative; /* the items' offsets are measured from the row */
		display: flex;
		overflow-x: auto;
		scrollbar-width: none;
	}

	.switch.scrolls::-webkit-scrollbar {
		display: none;
	}

	.switch.scrolls a {
		flex: none;
		padding: 0 var(--space-4);
		white-space: nowrap;
	}

	.switch a:hover:not(.on) {
		color: var(--text);
	}

	.switch a.on {
		background: var(--accent);
		color: var(--on-accent);
		font-weight: 700;
	}

	.dot {
		position: absolute;
		top: 6px;
		right: 6px;
		width: 7px;
		height: 7px;
		border-radius: 50%;
		background: var(--warn);
	}

	.menu {
		display: none;
	}

	@media (min-width: 800px) {
		.sections {
			grid-template-columns: 240px minmax(0, 1fr);
			gap: var(--space-5, 24px);
		}

		.switch,
		.switch.scrolls {
			display: none;
		}

		.menu {
			display: flex;
			flex-direction: column;
			gap: var(--space-3);
			position: sticky;
			top: var(--space-4);
		}

		.menu ul {
			list-style: none;
			margin: 0;
			padding: 0;
			display: flex;
			flex-direction: column;
			gap: 2px;
		}

		.menu a {
			position: relative;
			display: flex;
			flex-direction: column;
			gap: 2px;
			padding: 10px 14px;
			border-radius: var(--radius-control);
			color: var(--text);
			text-decoration: none;
		}

		.menu a:hover:not(.on) {
			background: var(--surface);
			color: var(--text);
		}

		.menu a.on {
			background: var(--surface-2);
		}

		.menu a.on::before {
			content: '';
			position: absolute;
			left: 0;
			top: 8px;
			bottom: 8px;
			width: 3px;
			border-radius: 2px;
			background: var(--accent);
		}

		.label {
			display: flex;
			align-items: center;
			gap: var(--space-2);
			font-weight: 600;
			font-size: 15px;
		}

		.note {
			font-size: 13px;
			color: var(--muted);
		}
	}
</style>
