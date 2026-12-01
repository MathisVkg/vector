<script lang="ts">
	import { resolve } from '$app/paths';
	import type { Exercise } from '#lib/api/types.js';
	import { api } from '#lib/api/client.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import StressBar from '#lib/components/StressBar.svelte';
	import { ladderLookup, walkLadder, type LadderLinks } from '#lib/exercises/ladder.js';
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

	// Like / dislike: local state, saved at once; a second click on the same button clears it.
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
	// On a narrow screen the ladder scrolls sideways: keep the current rung visible.
	function centre(node: HTMLElement) {
		node.scrollIntoView({ block: 'nearest', inline: 'center' });
	}
	const listsMuscles = (ex: Exercise) =>
		ex.muscles.primary.length + ex.muscles.secondary.length > 0;
</script>

<p><a href={resolve('/exercises')}>← {m.detail_back()}</a></p>

{#if !data.exercise.ok}
	<ErrorBox error={data.exercise.error} />
{:else}
	{@const ex = data.exercise.data}
	<header class="title">
		<h1>{ex.name}</h1>
		<span class="badge {ex.status === 'curated' ? 'ok' : 'warn'}">{statusLabel(ex.status)}</span>
		<span class="prefs">
			<button
				type="button"
				class:active={pref === 'like'}
				aria-pressed={pref === 'like'}
				onclick={() => togglePref('like')}
			>
				👍 {m.pref_like()}
			</button>
			<button
				type="button"
				class:active={pref === 'dislike'}
				aria-pressed={pref === 'dislike'}
				onclick={() => togglePref('dislike')}
			>
				👎 {m.pref_dislike()}
			</button>
		</span>
		{#if prefError}<span class="form-error small">{m.pref_error()}</span>{/if}
	</header>
	<p class="muted small">{m.pref_help()}</p>

	{#if ex.review_notes}
		<aside class="review" aria-label={m.detail_review()}>
			<strong>⚠ {m.detail_review()}</strong>
			<p>{ex.review_notes}</p>
		</aside>
	{/if}

	<section class="card">
		<h2>{m.detail_ladder()}</h2>
		{#if ladder.length > 1}
			<ol class="ladder">
				{#each ladder as rung, i (rung.id)}
					{#if i > 0}<li class="arrow" aria-hidden="true">→</li>{/if}
					<li>
						{#if rung.current}
							<span class="rung current" aria-current="page" use:centre>{rung.name}</span>
						{:else if rung.missing}
							<span class="rung missing">{m.detail_ladder_missing({ id: rung.id })}</span>
						{:else}
							<a class="rung" href={resolve('/exercises/[id]', { id: rung.id })}>{rung.name}</a>
						{/if}
					</li>
				{/each}
			</ol>
			<p class="muted small ends">
				<span>← {m.detail_easier()}</span><span>{m.detail_harder()} →</span>
			</p>
		{:else}
			<p class="muted">{m.detail_ladder_alone()}</p>
		{/if}
	</section>

	<div class="grid-2">
		<section class="card">
			<dl class="fields">
				<dt>{m.detail_id()}</dt>
				<dd class="mono">{ex.id}</dd>
				<dt>{m.detail_pattern()}</dt>
				<dd>
					<a href={resolve(`/exercises?p=${ex.pattern}`)}>{patternLabel(ex.pattern)}</a>
				</dd>
				<dt>{m.detail_difficulty()}</dt>
				<dd>{ex.difficulty} / 5</dd>
				<dt>{m.detail_load()}</dt>
				<dd>{loadLabel(ex.load)}</dd>
				<dt>{m.detail_unilateral()}</dt>
				<dd>{ex.unilateral ? m.common_yes() : m.common_no()}</dd>
				<dt>{m.detail_measure()}</dt>
				<dd>{label('measure', ex.measure)}</dd>
				{#if ex.sec_per_rep}
					<dt>{m.detail_sec_per_rep()}</dt>
					<dd>{ex.sec_per_rep}</dd>
				{/if}
				<dt>{m.detail_equipment()}</dt>
				<dd>{equipmentText(ex.equipment)}</dd>
				<dt>{m.detail_support()}</dt>
				<dd>
					{ex.support
						? m.detail_support_level({ level: stabilityLabel(ex.support).toLowerCase() })
						: m.common_none()}
				</dd>
			</dl>
		</section>

		<section class="card">
			{#if listsMuscles(ex)}
				<h2>{m.detail_muscles()}</h2>
				<dl class="fields">
					<dt>{m.detail_primary()}</dt>
					<dd>{ex.muscles.primary.map(muscleLabel).join(', ')}</dd>
					{#if ex.muscles.secondary.length}
						<dt>{m.detail_secondary()}</dt>
						<dd>{ex.muscles.secondary.map(muscleLabel).join(', ')}</dd>
					{/if}
				</dl>
			{/if}

			<h2>{m.detail_joint_stress()}</h2>
			{#if Object.keys(ex.joint_stress).length}
				<table class="stress">
					<tbody>
						{#each Object.entries(ex.joint_stress) as [joint, value] (joint)}
							<tr>
								<th scope="row">{jointLabel(joint)}</th>
								<td><StressBar {value} label={jointLabel(joint)} /></td>
							</tr>
						{/each}
					</tbody>
				</table>
			{:else}
				<p class="muted">{m.common_none()}</p>
			{/if}
			<p class="muted small">{m.detail_joint_stress_help()}</p>
		</section>
	</div>

	<section class="card">
		<h2>{m.detail_instructions()}</h2>
		<ol class="steps">
			{#each ex.instructions as step, i (i)}
				<li>{step}</li>
			{/each}
		</ol>
	</section>

	<div class="grid-2">
		<section class="card">
			<h2>{m.detail_substitutes()}</h2>
			{#if ex.substitutes.length}
				<ul class="subs">
					{#each ex.substitutes as id (id)}
						<li><a href={resolve('/exercises/[id]', { id })}>{nameOf(id)}</a></li>
					{/each}
				</ul>
			{:else}
				<p class="muted">{m.common_none()}</p>
			{/if}
		</section>

		<section class="card">
			<h2>{m.detail_source()}</h2>
			<dl class="fields">
				<dt>{m.detail_source()}</dt>
				<dd>
					{#if ex.source.url}
						<a href={ex.source.url} target="_blank" rel="noopener noreferrer external">
							{ex.source.dataset}{ex.source.source_id ? ` · ${ex.source.source_id}` : ''}
						</a>
					{:else}
						{ex.source.dataset}
					{/if}
				</dd>
				<dt>{m.detail_license()}</dt>
				<dd>{ex.source.license}</dd>
				<dt>{m.detail_status()}</dt>
				<dd>{statusLabel(ex.status)}</dd>
			</dl>
		</section>
	</div>

	{#if !data.list.ok}
		<ErrorBox error={data.list.error} />
	{/if}
{/if}

<style>
	.title {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0.75rem;
		margin-bottom: var(--gap);
	}

	.prefs {
		display: flex;
		gap: 0.4rem;
		margin-left: auto;
	}

	.title h1 {
		margin: 0;
	}

	.review {
		background: var(--warn-soft);
		border: 1px solid var(--warn);
		border-radius: var(--radius);
		padding: 0.75rem var(--gap);
		margin-bottom: var(--gap);
	}

	.review strong {
		color: var(--warn);
	}

	.review p {
		margin: 0.25rem 0 0;
		white-space: pre-line;
	}

	.ladder {
		list-style: none;
		margin: 0;
		padding: 0.25rem 0 0.5rem;
		display: flex;
		align-items: center;
		gap: 0.4rem;
		overflow-x: auto;
		-webkit-overflow-scrolling: touch;
	}

	.ladder li {
		flex: none;
	}

	.rung {
		display: inline-block;
		padding: 0.4rem 0.7rem;
		border: 1px solid var(--border);
		border-radius: var(--radius);
		background: var(--surface-2);
		text-decoration: none;
		white-space: nowrap;
	}

	a.rung:hover {
		border-color: var(--accent);
	}

	.rung.current {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--surface);
		font-weight: 700;
	}

	.rung.missing {
		border-style: dashed;
		border-color: var(--danger);
		color: var(--danger);
		background: transparent;
	}

	.arrow {
		color: var(--muted);
	}

	.ends {
		display: flex;
		justify-content: space-between;
		margin: 0;
	}

	.stress th {
		font-weight: normal;
		color: var(--text);
		width: 40%;
	}

	.stress td,
	.stress th {
		border: none;
		padding: 0.25rem 0;
	}

	.steps {
		margin: 0;
		padding-left: 1.4rem;
	}

	.steps li + li {
		margin-top: 0.4rem;
	}

	.subs {
		margin: 0;
		padding-left: 1.2rem;
	}
</style>
