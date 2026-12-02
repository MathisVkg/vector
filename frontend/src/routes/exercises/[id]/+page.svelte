<script lang="ts">
	import { resolve } from '$app/paths';
	import { ChevronLeft, CircleAlert, ThumbsDown, ThumbsUp } from '@lucide/svelte';
	import { api } from '#lib/api/client.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import IconButton from '#lib/components/ui/IconButton.svelte';
	import { ladderLookup, walkLadder, type LadderLinks } from '#lib/exercises/ladder.js';
	import { setupFit } from '#lib/exercises/setup-fit.js';
	import { historyLines } from '#lib/training/history.js';
	import { setText } from '#lib/training/logic.js';
	import {
		equipmentText,
		jointLabel,
		label,
		loadLabel,
		muscleLabel,
		patternLabel,
		stabilityLabel,
		statusLabel
	} from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const lookup = $derived.by(() => {
		const map = ladderLookup(data.list.ok ? data.list.data : []);
		// The detail response is the source of truth for the current exercise's own links.
		if (data.exercise.ok) {
			const { id, name, easier, harder } = data.exercise.data;
			map.set(id, { id, name, easier, harder } satisfies LadderLinks);
		}
		return map;
	});
	const ladder = $derived(walkLadder(data.id, lookup));
	const nameOf = (id: string) => lookup.get(id)?.name ?? id;

	// Like / dislike: saved at once; a second click on the same button clears it.
	let prefOverride = $state<{ id: string; pref: 'like' | 'dislike' | null } | null>(null);
	const pref = $derived(prefOverride?.id === data.id ? prefOverride.pref : data.pref);
	let prefError = $state(false);

	async function togglePref(value: 'like' | 'dislike') {
		const next = pref === value ? null : value;
		prefError = false;
		try {
			await api.setPref(data.id, next);
			prefOverride = { id: data.id, pref: next };
		} catch {
			prefError = true;
		}
	}

	function shortDate(iso: string): string {
		const [y, mo, d] = iso.split('-').map(Number);
		return new Date(y, mo - 1, d).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
	}

	// On a narrow screen the ladder may scroll sideways: keep the current step visible.
	function centre(node: HTMLElement) {
		node.scrollIntoView({ block: 'nearest', inline: 'center' });
	}
</script>

<a class="back" href={resolve('/exercises')}><ChevronLeft aria-hidden="true" />{m.detail_back()}</a>

{#if !data.exercise.ok}
	<ErrorBox error={data.exercise.error} />
{:else}
	{@const ex = data.exercise.data}
	{@const fit = setupFit(ex, data.caps)}
	<header class="head">
		<span class="badge">
			{patternLabel(ex.pattern)} · {m.detail_difficulty_of({ d: String(ex.difficulty) })}
		</span>
		<h1>{ex.name}</h1>
		<div class="prefs">
			<button
				type="button"
				class="like"
				class:on={pref === 'like'}
				aria-pressed={pref === 'like'}
				onclick={() => togglePref('like')}
			>
				<ThumbsUp aria-hidden="true" />{pref === 'like' ? m.pref_liked() : m.pref_like()}
			</button>
			<IconButton
				label={m.pref_dislike()}
				active={pref === 'dislike'}
				aria-pressed={pref === 'dislike'}
				onclick={() => togglePref('dislike')}
			>
				<ThumbsDown aria-hidden="true" />
			</IconButton>
			{#if ex.status === 'draft'}<span class="badge warn">{statusLabel('draft')}</span>{/if}
		</div>
		{#if prefError}<p class="form-error small">{m.pref_error()}</p>{/if}
		<p class="muted small">{m.pref_help()}</p>
	</header>

	{#if ex.review_notes}
		<aside class="review" aria-label={m.detail_review()}>
			<strong><CircleAlert aria-hidden="true" />{m.detail_review()}</strong>
			<p>{ex.review_notes}</p>
		</aside>
	{/if}

	<div class="sections">
		<section class="box">
			<h2 class="eyebrow">{m.detail_ladder()}</h2>
			{#if ladder.length > 1}
				<ol class="ladder" aria-label={m.detail_ladder_help()}>
					{#each ladder as rung, i (rung.id)}
						{#if i > 0}<li class="arrow" aria-hidden="true">→</li>{/if}
						<li>
							{#if rung.current}
								<span class="step current" aria-current="page" use:centre>{rung.name}</span>
							{:else if rung.missing}
								<span class="step missing">{m.detail_ladder_missing({ id: rung.id })}</span>
							{:else}
								<a class="step" href={resolve('/exercises/[id]', { id: rung.id })}>{rung.name}</a>
							{/if}
						</li>
					{/each}
				</ol>
			{:else}
				<p class="muted">{m.detail_ladder_alone()}</p>
			{/if}
		</section>

		<section class="box">
			<h2 class="eyebrow">{m.card_how_to()}</h2>
			<ol class="steps">
				{#each ex.instructions as step, i (i)}<li>{step}</li>{/each}
			</ol>
		</section>

		<section class="box">
			<h2 class="eyebrow">{m.detail_muscles()}</h2>
			<div class="muscles">
				{#each ex.muscles.primary as mu (mu)}<span class="mu primary">
						{muscleLabel(mu)}
					</span>{/each}
				{#each ex.muscles.secondary as mu (mu)}<span class="mu">{muscleLabel(mu)}</span>{/each}
			</div>
			<p class="muted small">{m.detail_muscles_help()}</p>
			<h2 class="eyebrow">{m.detail_joint_stress()}</h2>
			{#if Object.keys(ex.joint_stress).length}
				<ul class="joints">
					{#each Object.entries(ex.joint_stress) as [joint, value] (joint)}
						<li>
							<span class="joint">{jointLabel(joint)}</span>
							<span class="bars" role="img" aria-label={`${jointLabel(joint)}: ${value} / 3`}>
								{#each [1, 2, 3] as n (n)}<span class:on={n <= value}></span>{/each}
							</span>
							<span class="v">{value}/3</span>
						</li>
					{/each}
				</ul>
			{:else}
				<p class="muted small">{m.detail_no_joint_stress()}</p>
			{/if}
		</section>

		<section class="box">
			<h2 class="eyebrow">{m.detail_equipment()}</h2>
			<p class="line">{equipmentText(ex.equipment)}</p>
			{#if ex.support}
				<p class="line">
					{m.detail_support()}: {m.detail_support_level({
						level: stabilityLabel(ex.support).toLowerCase()
					})}
				</p>
			{/if}
			<p class="muted">
				{#if fit.kind === 'no_setup'}
					{m.fit_no_setup()}
				{:else if fit.kind === 'not_possible'}
					{m.fit_not_possible()}
				{:else if fit.kind === 'bodyweight'}
					{m.fit_bodyweight()}
				{:else}
					{m.fit_load({ load: loadLabel(fit.loadType).toLowerCase(), kg: String(fit.maxKg) })}
				{/if}
			</p>
			<p class="muted small">
				{loadLabel(ex.load)} · {label('measure', ex.measure)}{ex.unilateral
					? ` · ${m.card_per_side()}`
					: ''}
			</p>
		</section>

		{#if data.history && data.history.sessions.length}
			{@const h = data.history}
			<section class="box">
				<h2 class="eyebrow">{m.detail_your_history()}</h2>
				<ul class="hist">
					{#each historyLines(h) as line, i (i)}
						<li><span class="muted">{shortDate(line.date)}</span> {line.text}</li>
					{/each}
				</ul>
				{#if h.best}
					<p class="line">
						{m.detail_best_set({ text: setText(h.best) })}
						{#if h.trend}<span class="muted"> · {label('trend', h.trend)}</span>{/if}
					</p>
				{/if}
			</section>
		{/if}

		{#if ex.substitutes.length}
			<section class="box">
				<h2 class="eyebrow">{m.detail_substitutes()}</h2>
				<div class="subs">
					{#each ex.substitutes as id (id)}
						<a class="step" href={resolve('/exercises/[id]', { id })}>{nameOf(id)}</a>
					{/each}
				</div>
			</section>
		{/if}
	</div>

	<p class="source">
		{m.detail_source()}:
		{#if ex.source.url}
			<a href={ex.source.url} target="_blank" rel="noopener noreferrer external">
				{ex.source.dataset}
			</a>
		{:else}
			{ex.source.dataset}
		{/if}
		({ex.source.license}) · <span class="mono">{ex.id}</span>
	</p>
{/if}

<style>
	.back {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		min-height: var(--touch);
		color: var(--text-2);
		text-decoration: none;
		font-size: 14px;
	}

	.back :global(svg) {
		width: 16px;
		height: 16px;
	}

	.head {
		display: flex;
		flex-direction: column;
		gap: 10px;
		margin: var(--space-1) 0 var(--space-4);
	}

	.head .badge {
		align-self: flex-start;
	}

	h1 {
		margin: 0;
		font-size: 34px;
		line-height: 1.05;
	}

	.prefs {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.like {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
		border-color: var(--border-strong);
		color: var(--text-2);
	}

	.like.on {
		border-color: var(--accent);
		color: var(--accent);
		font-weight: 600;
	}

	.like :global(svg) {
		width: 16px;
		height: 16px;
	}

	.head p {
		margin: 0;
	}

	.review {
		background: var(--warn-soft);
		border: 1px solid var(--warn);
		border-radius: 16px;
		padding: var(--space-3) 14px;
		margin-bottom: var(--space-3);
	}

	.review strong {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		color: var(--warn);
	}

	.review :global(svg) {
		width: 16px;
		height: 16px;
	}

	.review p {
		margin: var(--space-1) 0 0;
		white-space: pre-line;
	}

	.sections {
		display: grid;
		gap: var(--space-3);
		grid-template-columns: repeat(auto-fit, minmax(min(100%, 22rem), 1fr));
	}

	.box {
		padding: 14px;
		border-radius: 16px;
		background: var(--surface);
		border: 1px solid var(--border);
		display: flex;
		flex-direction: column;
		gap: 10px;
	}

	.box h2 {
		margin: 0;
	}

	.box h2:not(:first-child) {
		margin-top: 6px;
	}

	.ladder {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		align-items: center;
		gap: 6px;
		flex-wrap: wrap;
		font-size: 13px;
	}

	.arrow {
		color: var(--faint);
	}

	.step {
		display: inline-flex;
		align-items: center;
		min-height: 36px;
		padding: 6px 10px;
		border-radius: var(--radius-chip);
		background: var(--surface-2);
		color: var(--text-2);
		text-decoration: none;
		font-size: 13px;
	}

	a.step:hover {
		color: var(--text);
	}

	.step.current {
		background: var(--accent);
		color: var(--on-accent);
		font-weight: 700;
	}

	.step.missing {
		background: transparent;
		border: 1px dashed var(--danger);
		color: var(--danger);
	}

	.steps {
		margin: 0;
		padding-left: 18px;
		font-size: 15px;
		line-height: 1.5;
		color: var(--text-2);
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	.muscles {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
		font-size: 13px;
	}

	.mu {
		padding: 5px 10px;
		border-radius: var(--radius-chip);
		border: 1px solid var(--border-strong);
		color: var(--text-2);
	}

	.mu.primary {
		background: var(--surface-raised);
		border-color: transparent;
		color: var(--text);
		font-weight: 600;
	}

	.box p {
		margin: 0;
	}

	.joints {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.joints li {
		display: flex;
		align-items: center;
		gap: 10px;
		font-size: 14px;
	}

	.joint {
		width: 90px;
		color: var(--text-2);
	}

	.bars {
		flex: 1;
		display: flex;
		gap: 4px;
	}

	.bars span {
		flex: 1;
		height: 8px;
		border-radius: 4px;
		background: var(--surface-raised);
	}

	.bars span.on {
		background: var(--warn);
	}

	.v {
		width: 28px;
		text-align: right;
		color: var(--muted);
	}

	.line {
		font-size: 14px;
	}

	.hist {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 4px;
		font-size: 14px;
	}

	.subs {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}

	.source {
		margin-top: var(--space-4);
		font-size: 12px;
		color: var(--muted);
	}
</style>
