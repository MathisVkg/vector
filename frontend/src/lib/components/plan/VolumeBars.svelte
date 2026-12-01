<script lang="ts">
	// Weekly sets per muscle: shaded target band, max line, bar in accent (warn below target).
	import type { VolumeLine } from '../../api/types.js';
	import { muscleLabel } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import { volumeBars } from '../../plans/view.js';

	let { volume }: { volume: Record<string, VolumeLine> } = $props();

	const bars = $derived(volumeBars(volume));
	const first = $derived(Object.values(volume)[0]);
</script>

<section class="vol-card">
	<div class="vol-head">
		<h2>{m.plan_volume()}</h2>
		{#if first}
			<span class="muted small">
				{m.plan_volume_legend({
					min: String(first.target_min),
					max: String(first.target_max),
					limit: String(first.maximum)
				})}
			</span>
		{/if}
	</div>
	<ul class="grid">
		{#each bars as bar (bar.muscle)}
			<li>
				<span class="name">{muscleLabel(bar.muscle)}</span>
				<span
					class="bar"
					role="img"
					aria-label={m.plan_volume_bar({
						muscle: muscleLabel(bar.muscle),
						sets: String(bar.sets),
						min: String(bar.line.target_min),
						max: String(bar.line.target_max),
						limit: String(bar.line.maximum)
					})}
				>
					<span class="band" style="left:{bar.targetFrom}%;width:{bar.targetTo - bar.targetFrom}%"
					></span>
					<span class="fill {bar.status}" style="width:{bar.fill}%"></span>
					<span class="max" style="left:{bar.maximum}%"></span>
				</span>
				<span class="n">{bar.sets}</span>
			</li>
		{/each}
	</ul>
</section>

<style>
	.vol-card {
		padding: 18px;
		border-radius: var(--radius-card);
		background: var(--surface);
		border: 1px solid var(--border);
		display: flex;
		flex-direction: column;
		gap: 14px;
	}

	.vol-head {
		display: flex;
		justify-content: space-between;
		align-items: baseline;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	h2 {
		margin: 0;
	}

	.grid {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(min(100%, 22rem), 1fr));
		gap: 10px 32px;
	}

	li {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		font-size: 14px;
	}

	.name {
		width: 96px;
		flex: none;
		color: var(--text-2);
	}

	.bar {
		flex: 1;
		height: 10px;
		border-radius: 5px;
		background: var(--surface-2);
		position: relative;
	}

	.band {
		position: absolute;
		top: 0;
		bottom: 0;
		background: var(--border-strong);
	}

	.fill {
		position: absolute;
		left: 0;
		top: 2px;
		bottom: 2px;
		border-radius: 3px;
		background: var(--accent);
	}

	.fill.below,
	.fill.low {
		background: var(--warn);
	}

	.fill.over {
		background: var(--danger);
	}

	.max {
		position: absolute;
		top: -3px;
		bottom: -3px;
		width: 2px;
		margin-left: -2px;
		background: var(--faint);
	}

	.n {
		width: 32px;
		text-align: right;
		font-weight: 600;
	}
</style>
