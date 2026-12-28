<script lang="ts">
	import { resolve } from '$app/paths';
	import { ChevronLeft } from '@lucide/svelte';
	import type { Block, GoalMode, Range, ReductionStep } from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import { formatRange, shortHash } from '#lib/exercises/format.js';
	import {
		blockLabel,
		levelLabel,
		modeLabel,
		muscleLabel,
		patternLabel,
		roleLabel,
		severityLabel,
		stabilityLabel
	} from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import { changedSlots, flatten, seconds, valueText } from '#lib/rules/format.js';
	import type { PageProps } from './$types';

	let { data }: PageProps = $props();

	const MODES: GoalMode[] = ['general_fitness', 'climbing_complement'];

	const SECTIONS = [
		{ id: 'templates', label: m.rules_templates },
		{ id: 'dosing', label: m.rules_dosing },
		{ id: 'session', label: m.rules_session_section },
		{ id: 'volume', label: m.rules_volume },
		{ id: 'recovery', label: m.rules_recovery },
		{ id: 'progression', label: m.rules_progression },
		{ id: 'deload', label: m.rules_deload },
		{ id: 'selection', label: m.rules_selection },
		{ id: 'reason-codes', label: m.rules_reason_codes }
	];

	function blockDuration(block: Block): string {
		if (block.duration === 'computed') return m.rules_duration_computed();
		const d: Range = block.duration;
		return d.min === d.max ? seconds(d.min) : `${seconds(d.min)}–${seconds(d.max)}`;
	}

	function stepTarget(step: ReductionStep): string {
		if (step.role) return roleLabel(step.role);
		if (step.pattern) return patternLabel(step.pattern);
		return step.message_key ?? '–';
	}

	function bandText(min: number, max: number | null): string {
		return max === null ? `≥ ${min}` : `${min}–${max}`;
	}
</script>

<a class="back" href={resolve('/system')}><ChevronLeft aria-hidden="true" />{m.nav_system()}</a>

<div class="page-head">
	<h1>{m.rules_title()}</h1>
</div>

{#if !data.rules.ok}
	<ErrorBox error={data.rules.error} />
{:else}
	{@const r = data.rules.data}
	{@const s = r.session}
	{@const v = r.volume}
	{@const p = r.progression}
	{@const d = r.deload}
	{@const sel = r.selection}
	<p class="muted">
		{m.common_version()} <strong>{r.version}</strong> ·
		<span class="mono" title={r.content_hash}>{shortHash(r.content_hash)}…</span>
	</p>

	<nav class="toc card" aria-label={m.rules_toc()}>
		{#each SECTIONS as s (s.id)}
			<a href="#{s.id}">{s.label()}</a>
		{/each}
	</nav>

	<!-- Templates ---------------------------------------------------------- -->
	<section id="templates" class="card">
		<h2>{m.rules_templates()}</h2>
		{#each Object.keys(r.resolved_sessions.general_fitness) as name (name)}
			{@const changed = changedSlots(
				r.resolved_sessions.general_fitness[name],
				r.resolved_sessions.climbing_complement[name] ?? []
			)}
			<h3>{m.rules_session({ name })}</h3>
			<div class="modes">
				{#each MODES as mode (mode)}
					<div>
						<h4>{modeLabel(mode)}</h4>
						<ol class="slots">
							{#each r.resolved_sessions[mode][name] ?? [] as slot (slot.id)}
								<li class:changed={mode !== 'general_fitness' && changed.has(slot.id)}>
									<span class="mono slot-id">{slot.id}</span>
									<span class="slot-pattern">{patternLabel(slot.pattern)}</span>
									<span class="badge">{roleLabel(slot.role)}</span>
									{#if slot.dosing}<span class="mono small">{slot.dosing}</span>{/if}
									{#if slot.optional}<span class="muted small">({m.rules_optional()})</span>{/if}
								</li>
							{/each}
						</ol>
					</div>
				{/each}
			</div>
		{/each}

		<h3>{m.rules_climbing_mods()}</h3>
		<ul class="small">
			{#each r.templates.climbing_complement.slot_changes as c (c.slot)}
				<li>
					<span class="mono">{c.slot}</span>:
					{#if c.replace_pattern}→ {patternLabel(c.replace_pattern)}{/if}
					{#if c.set_dosing}<span class="mono">{c.set_dosing}</span>{/if}
					{#if c.reason_code}<span class="badge">{c.reason_code}</span>{/if}
				</li>
			{/each}
			{#each r.templates.climbing_complement.added_slots as a (a.slot.id)}
				<li>
					+ <span class="mono">{a.slot.id}</span> ({patternLabel(a.slot.pattern)}) {m.rules_added_after()}
					<span class="mono">{a.after}</span>
					{#if a.reason_code}<span class="badge">{a.reason_code}</span>{/if}
				</li>
			{/each}
		</ul>
		{@render kvTable(
			flatten(
				Object.fromEntries(
					Object.entries(r.templates.climbing_complement).filter(
						([k]) => k !== 'slot_changes' && k !== 'added_slots'
					)
				)
			)
		)}

		<h3>{m.rules_weekly_layouts()}</h3>
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th class="num">{m.rules_sessions_per_week()}</th>
						<th>{m.rules_weeks()}</th>
						<th class="num">{m.rules_min_rest_days()}</th>
						<th>{m.rules_example_days()}</th>
					</tr>
				</thead>
				<tbody>
					{#each Object.entries(r.templates.weekly_layouts) as [n, layout] (n)}
						<tr>
							<td class="num">{n}</td>
							<td>
								{#each layout.weeks as week, i (i)}
									<div>{m.rules_week_n({ n: String(i + 1) })}: {week.join(' · ')}</div>
								{/each}
							</td>
							<td class="num">{layout.min_rest_days_between}</td>
							<td>{layout.example_days.join(', ')}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	</section>

	<!-- Dosing ---------------------------------------------------------------- -->
	<section id="dosing" class="card">
		<h2>{m.rules_dosing()}</h2>
		{#each MODES as mode (mode)}
			<h3>{modeLabel(mode)}</h3>
			<div class="table-wrap">
				<table>
					<thead>
						<tr>
							<th>{m.rules_profile()}</th>
							<th>{m.rules_level()}</th>
							<th class="num">{m.rules_sets()}</th>
							<th class="num">{m.rules_reps()}</th>
							<th class="num">{m.rules_seconds()}</th>
							<th class="num">{m.rules_rir()}</th>
							<th class="num">{m.rules_rest()}</th>
							<th>{m.rules_note()}</th>
						</tr>
					</thead>
					<tbody>
						{#each Object.entries(r.dosing[mode]) as [profile, levels] (profile)}
							{#each Object.entries(levels) as [level, dose], i (level)}
								<tr class:first={i === 0}>
									<td class="mono">{i === 0 ? profile : ''}</td>
									<td>{levelLabel(level)}</td>
									<td class="num">{formatRange(dose.sets)}</td>
									<td class="num">{formatRange(dose.reps)}</td>
									<td class="num">{formatRange(dose.seconds)}</td>
									<td class="num">{formatRange(dose.rir)}</td>
									<td class="num">{formatRange(dose.rest)}</td>
									<td class="small">{dose.note ?? ''}</td>
								</tr>
							{/each}
						{/each}
					</tbody>
				</table>
			</div>
		{/each}
	</section>

	<!-- Session ------------------------------------------------------------- -->
	<section id="session" class="card">
		<h2>{m.rules_session_section()}</h2>
		<h3>{m.rules_blocks()}</h3>
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>{m.rules_block()}</th>
						<th>{m.rules_duration()}</th>
						<th>{m.rules_roles()}</th>
						<th>{m.rules_details()}</th>
					</tr>
				</thead>
				<tbody>
					{#each s.blocks as block (block.name)}
						<tr>
							<td>
								{blockLabel(block.name)}
								{#if block.optional}<span class="muted small">({m.rules_optional()})</span>{/if}
							</td>
							<td>{blockDuration(block)}</td>
							<td>{block.roles.map(roleLabel).join(', ') || '–'}</td>
							<td class="small">
								{block.parts
									? Object.entries(block.parts)
											.map(([k, v]) => `${k} ${seconds(v)}`)
											.join(' + ')
									: ''}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>

		<dl class="fields">
			<dt>{m.rules_set_time()}</dt>
			<dd>
				<code>{s.set_time.formula}</code> · {m.rules_default_sec_per_rep({
					seconds: String(s.set_time.default_sec_per_rep)
				})}
				{#if s.set_time.unilateral_counts_each_side}· {m.rules_unilateral_each_side()}{/if}
			</dd>
			<dt>{m.rules_budget()}</dt>
			<dd>
				{m.rules_budget_text({
					max: s.budget.max_total,
					hard: s.budget.hard ? m.rules_budget_hard() : m.rules_budget_soft()
				})}
			</dd>
		</dl>
		<p>{m.rules_main_min_sets({ sets: String(s.main_min_sets) })}</p>

		<h3>{m.rules_reduction()}</h3>
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th class="num">{m.rules_step()}</th>
						<th>{m.rules_action()}</th>
						<th>{m.rules_target()}</th>
						<th>{m.rules_except()}</th>
						<th>{m.rules_reason()}</th>
					</tr>
				</thead>
				<tbody>
					{#each s.reduction_order as step (step.step)}
						<tr>
							<td class="num">{step.step}</td>
							<td class="mono">{step.action}{step.delta !== null ? ` ${step.delta}` : ''}</td>
							<td>{stepTarget(step)}</td>
							<td>{step.not_in_modes.map(modeLabel).join(', ') || '–'}</td>
							<td class="mono small">{step.reason_code ?? '–'}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>

		<h3>{m.rules_finisher()}</h3>
		<ul>
			<li>
				{m.rules_finisher_default()}:
				{MODES.map((mode) => `${modeLabel(mode)} → ${s.finisher.default_by_mode[mode]}`).join(
					' · '
				)}
			</li>
			<li>{m.rules_finisher_auto({ seconds: String(s.finisher.auto_min_remaining) })}</li>
			<li>
				{m.rules_duration()}: {seconds(s.finisher.duration.min)}–{seconds(s.finisher.duration.max)}
			</li>
			{#if s.finisher.rounds}
				<li>
					{m.rules_finisher_rounds({
						beginner: String(s.finisher.rounds.start.beginner),
						intermediate: String(s.finisher.rounds.start.intermediate),
						step: String(s.finisher.rounds.step),
						max: String(s.finisher.rounds.max)
					})}
				</li>
			{/if}
			<li>
				{m.rules_finisher_formats()}:
				{m.rules_finisher_intervals({
					work: String(s.finisher.formats.intervals.work),
					rest: String(s.finisher.formats.intervals.rest)
				})} ·
				{m.rules_finisher_emom({ interval: String(s.finisher.formats.emom.interval) })}
			</li>
			<li>{m.rules_examples()}: {s.finisher.examples.join(', ')}</li>
		</ul>
	</section>

	<!-- Volume & recovery ------------------------------------------------------ -->
	<section id="volume" class="card">
		<h2>{m.rules_volume()}</h2>
		<p>
			{m.rules_volume_counting({
				primary: String(v.counting.primary),
				secondary: String(v.counting.secondary)
			})}
		</p>
		<div class="table-wrap">
			<table>
				<caption class="muted small">{m.rules_volume_unit()}</caption>
				<thead>
					<tr>
						<th>{m.rules_level()}</th>
						<th class="num">{m.rules_volume_minimum()} ({v.below_minimum})</th>
						<th class="num">{m.rules_volume_target()}</th>
						<th class="num">{m.rules_volume_maximum()} ({v.above_maximum})</th>
					</tr>
				</thead>
				<tbody>
					{#each Object.entries(v.levels) as [level, l] (level)}
						<tr>
							<td>{levelLabel(level)}</td>
							<td class="num">{l.minimum}</td>
							<td class="num">{formatRange(l.target)}</td>
							<td class="num">{l.maximum}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<h3>{m.rules_volume_caps()}</h3>
		{#if v.cap_exempt_muscles.length}
			<p>{m.rules_cap_exempt({ muscles: v.cap_exempt_muscles.map(muscleLabel).join(', ') })}</p>
		{/if}
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>{m.rules_profile()}</th>
						<th>{m.rules_muscles()}</th>
						<th class="num">{m.rules_max_sets()}</th>
						<th>{m.rules_reason()}</th>
					</tr>
				</thead>
				<tbody>
					{#each Object.entries(v.mode_caps) as [mode, caps] (mode)}
						{#each caps ?? [] as cap, i (i)}
							<tr>
								<td>{modeLabel(mode)}</td>
								<td>{cap.muscles.map(muscleLabel).join(', ')} ({cap.applies})</td>
								<td class="num">{cap.max_sets}</td>
								<td class="mono small">{cap.reason_code ?? '–'}</td>
							</tr>
						{/each}
					{/each}
				</tbody>
			</table>
		</div>
	</section>

	<section id="recovery" class="card">
		<h2>{m.rules_recovery()}</h2>
		{@render kvTable(flatten(r.recovery))}
	</section>

	<!-- Progression ------------------------------------------------------------ -->
	<section id="progression" class="card">
		<h2>{m.rules_progression()}</h2>
		<h3>{m.rules_double_progression()}</h3>
		{@render kvTable(flatten({ ...p.double_progression, achievable_loads: p.achievable_loads }))}

		<h3>{m.rules_load_cap_ladder()}</h3>
		<p class="small muted mono">{p.load_cap_ladder.applies_when}</p>
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th class="num">#</th>
						<th>{m.rules_rung()}</th>
						<th>{m.rules_details()}</th>
					</tr>
				</thead>
				<tbody>
					{#each p.load_cap_ladder.rungs as rung, i (rung.id)}
						<tr>
							<td class="num">{i + 1}</td>
							<td class="mono">{rung.id}{rung.once ? ` (${m.rules_once()})` : ''}</td>
							<td>
								{#if rung.extension}
									{m.rules_extension({
										floor: String(rung.extension.max_floor),
										offset: String(rung.extension.max_offset)
									})}
								{/if}
								{#if rung.tempo}
									{m.rules_tempo({
										eccentric: String(rung.tempo.eccentric),
										pause: String(rung.tempo.pause)
									})}
								{/if}
								{#if rung.restart}<span class="mono small">
										{m.rules_restart({ value: rung.restart })}
									</span>{/if}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>

		<h3>{m.rules_bodyweight_ladder()}</h3>
		<p class="mono small">{p.bodyweight.rungs.join(' → ')}</p>

		<h3>{m.rules_ladder_skip()}</h3>
		<p>
			{#if p.ladder_skip.skip_unavailable}
				{m.rules_ladder_skip_text({
					jump: String(p.ladder_skip.max_difficulty_jump),
					rungs: p.ladder_skip.before_bigger_jump.join(' → ')
				})}
			{:else}
				{m.rules_ladder_skip_off()}
			{/if}
		</p>

		<h3>{m.rules_stalls()}</h3>
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>{m.detail_id()}</th>
						<th>{m.rules_trigger()}</th>
						<th>{m.rules_actions()}</th>
						<th>{m.rules_choose()}</th>
						<th>{m.rules_applies()}</th>
					</tr>
				</thead>
				<tbody>
					{#each p.stalls as stall (stall.id)}
						<tr>
							<td class="mono">{stall.id}</td>
							<td class="small">
								{Object.entries(stall.trigger)
									.filter(([, value]) => value !== null)
									.map(([k, value]) => `${k} = ${valueText(value)}`)
									.join(', ')}
							</td>
							<td class="mono small">{stall.actions.join(', ')}</td>
							<td>{stall.choose}</td>
							<td class="small">
								{stall.applies}{stall.duration_weeks ? ` (${stall.duration_weeks} w)` : ''}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<p>
			{m.rules_blocks_progression({
				min: String(p.blocks.main_exercise_weeks.min),
				max: String(p.blocks.main_exercise_weeks.max),
				rotate: p.blocks.accessories_rotate
			})}
		</p>
	</section>

	<!-- Deload ------------------------------------------------------------------ -->
	<section id="deload" class="card">
		<h2>{m.rules_deload()}</h2>
		<p>
			{m.rules_deload_scheduled({
				weeks: String(d.scheduled.every_n_weeks),
				gap: String(d.scheduled.reset_gap_days),
				factor: String(d.scheduled.sets_factor),
				rir: String(d.scheduled.rir),
				same: d.scheduled.same_exercises ? m.common_yes() : m.common_no()
			})}
			{#if d.scheduled.reason_code}<span class="badge">{d.scheduled.reason_code}</span>{/if}
		</p>
		<p>{m.rules_deload_reactive({ trigger: d.reactive.trigger })}</p>

		<h3>{m.rules_return_after_break()}</h3>
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>{m.rules_days_off()}</th>
						<th>{m.rules_weeks()}</th>
					</tr>
				</thead>
				<tbody>
					{#each d.return_after_break.bands as band (band.min_days)}
						<tr>
							<td class="num">{bandText(band.min_days, band.max_days)}</td>
							<td>
								{#if band.weeks.length === 0}
									<span class="muted">{m.rules_normal()}</span>
								{/if}
								{#each band.weeks as week, i (i)}
									<div>
										{m.rules_week_n({ n: String(i + 1) })}: {m.rules_band_sets({
											factor: String(week.sets_factor)
										})}
										{#if week.rir_delta}· {m.rules_band_rir({ delta: String(week.rir_delta) })}{/if}
										{#if week.load_increment_delta}· {m.rules_band_load({
												delta: String(week.load_increment_delta)
											})}{/if}
									</div>
								{/each}
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	</section>

	<!-- Selection --------------------------------------------------------------- -->
	<section id="selection" class="card">
		<h2>{m.rules_selection()}</h2>
		<h3>{m.rules_slot_fallbacks()}</h3>
		<p class="small muted">{m.rules_slot_fallbacks_help()}</p>
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>{m.status_pattern()}</th>
						<th>{m.rules_chain()}</th>
						<th>{m.rules_reason()}</th>
					</tr>
				</thead>
				<tbody>
					{#each Object.entries(sel.slot_fallbacks.chains) as [pattern, chain] (pattern)}
						<tr>
							<td>{patternLabel(pattern)}</td>
							<td>{chain.map(patternLabel).join(' → ')}</td>
							<td class="mono small">{sel.slot_fallbacks.reason_code ?? '–'}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<div class="grid-2">
			<div>
				<h3>{m.rules_filters()}</h3>
				<ol class="mono small">
					{#each sel.filters as f (f)}<li>{f}</li>{/each}
				</ol>
				<h3>{m.rules_difficulty_cap()}</h3>
				<ul>
					{#each Object.entries(sel.difficulty.cap_by_level) as [level, cap] (level)}
						<li>{levelLabel(level)}: ≤ {cap} <span class="muted small">(1–5)</span></li>
					{/each}
				</ul>
				<h3>{m.rules_joint_allowed()}</h3>
				<ul>
					{#each Object.entries(sel.joint_stress.allowed_by_severity) as [sev, max] (sev)}
						<li>{severityLabel(sev)}: ≤ {max} <span class="muted small">(0–3)</span></li>
					{/each}
				</ul>
			</div>
			<div>
				<h3>{m.rules_scoring_weights()}</h3>
				<table>
					<tbody>
						{#each Object.entries(sel.scoring.weights) as [name, weight] (name)}
							<tr>
								<td class="mono">{name}</td>
								<td class="num">{weight.toFixed(2)}</td>
								<td class="weight-bar">
									<span style="width: {Math.round(weight * 100)}%"></span>
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
				<p class="small">
					{m.rules_scoring_extra({
						weeks: String(sel.scoring.variety_lookback_weeks),
						n: String(sel.scoring.candidates_per_slot),
						llm_off: String(sel.scoring.candidates_when_llm_off)
					})}
				</p>
				<h3>{m.rules_substitution()}</h3>
				{@render kvTable(flatten(sel.substitution))}
			</div>
		</div>
		<h3>{m.rules_support_levels()}</h3>
		<dl class="fields">
			{#each sel.support_stability.levels as level (level.id)}
				<dt>{stabilityLabel(level.id)}</dt>
				<dd>{level.description}</dd>
			{/each}
		</dl>
	</section>

	<!-- Reason codes ------------------------------------------------------------ -->
	<section id="reason-codes" class="card">
		<h2>{m.rules_reason_codes()}</h2>
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>{m.rules_code()}</th>
						<th>{m.rules_sentence()}</th>
					</tr>
				</thead>
				<tbody>
					{#each r.reason_codes.codes as code (code.code)}
						<tr>
							<td class="mono">{code.code}</td>
							<td>
								{code.sentence}
								<div class="muted small">{code.meaning}</div>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	</section>
{/if}

{#snippet kvTable(rows: [string, string][])}
	<div class="table-wrap">
		<table class="kv">
			<thead>
				<tr>
					<th>{m.rules_rule()}</th>
					<th>{m.rules_value()}</th>
				</tr>
			</thead>
			<tbody>
				{#each rows as [key, value] (key)}
					<tr>
						<td class="mono">{key}</td>
						<td>{value}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
{/snippet}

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

	.toc {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.toc a {
		display: inline-flex;
		align-items: center;
		min-height: 36px;
		padding: 0 var(--space-3);
		border-radius: var(--radius-pill);
		background: var(--surface-2);
		color: var(--text-2);
		text-decoration: none;
		font-size: 13px;
	}

	.toc a:hover {
		color: var(--text);
	}

	section {
		scroll-margin-top: var(--space-6);
	}

	section + section,
	.toc + section {
		margin-top: var(--space-4);
	}

	h4 {
		margin: var(--space-2) 0 var(--space-1);
		font-size: 14px;
		color: var(--muted);
	}

	.modes {
		display: grid;
		gap: var(--gap);
		grid-template-columns: repeat(auto-fit, minmax(min(100%, 18rem), 1fr));
	}

	.slots {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	.slots li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-1) var(--space-2);
		padding: 6px var(--space-2);
		border-bottom: 1px solid var(--border);
	}

	.slots li.changed {
		background: var(--accent-soft);
	}

	.slot-id {
		min-width: 36px;
		color: var(--muted);
	}

	.slot-pattern {
		font-weight: 600;
	}

	tr.first td {
		border-top: 2px solid var(--border);
	}

	.kv td:first-child {
		width: 45%;
		color: var(--muted);
	}

	.weight-bar {
		width: 40%;
	}

	.weight-bar span {
		display: block;
		height: 8px;
		background: var(--accent);
		border-radius: var(--radius-pill);
	}

	caption {
		text-align: left;
		padding-bottom: var(--space-1);
	}
</style>
