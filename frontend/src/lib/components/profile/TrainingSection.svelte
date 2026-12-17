<script lang="ts">
	// TASK-024: Profile → Training. The old Training card as four smaller cards (goal and level,
	// usual week, session details, body) with one "Save training" and "Undo changes" at the
	// bottom. Leaving the section with unsaved changes asks first. The usual week uses the Plan
	// sheet's controls, caps and clamps (TASK-022b).
	import { beforeNavigate, invalidate } from '$app/navigation';
	import { untrack } from 'svelte';
	import { errorMessage } from '../../api/errors.js';
	import { api } from '../../api/client.js';
	import type { GoalsRead, Profile, RulesContent } from '../../api/types.js';
	import { goalLabel, label, levelLabel, message } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import { aboutAtCap, lengthNoteText } from '../../plans/length-cap.js';
	import {
		MINUTE_OPTIONS,
		fitLength,
		goalById,
		lengthReason,
		maxSessions,
		nearestMinutes,
		type LengthNote
	} from '../../plans/sheet.js';
	import { parseNumber } from '../../setups/items.js';
	import Button from '../ui/Button.svelte';
	import Card from '../ui/Card.svelte';
	import SegmentedControl from '../ui/SegmentedControl.svelte';
	import { usualWeek } from './usual-week.js';

	let {
		profile,
		rules,
		goals
	}: { profile: Profile; rules: RulesContent; goals: GoalsRead | null } = $props();

	type TrainingForm = {
		goal_id: string;
		level: string;
		sessions_per_week: number;
		max_session_min: number;
		finisher: string;
		rest_mode: string;
		bodyweight: string;
	};

	const inputs = $derived(rules.rule_set.inputs);
	const goalList = $derived(goals?.goals ?? []);

	function fromProfile(): TrainingForm {
		const goalId = profile.goal_id ?? goals?.profile_goal ?? 'general_fitness';
		const week = usualWeek(
			goalById(goals?.goals ?? [], goalId),
			rules.rule_set.inputs,
			profile.sessions_per_week ?? 3,
			profile.max_session_min ?? 60
		);
		return {
			goal_id: goalId,
			level: profile.level ?? 'beginner',
			sessions_per_week: week.sessions,
			max_session_min: week.minutes,
			finisher: profile.finisher ?? 'auto',
			rest_mode: profile.rest_mode ?? 'planned',
			bodyweight: profile.bodyweight_kg === null ? '' : String(profile.bodyweight_kg)
		};
	}

	let saved = $state<TrainingForm>(untrack(fromProfile));
	let form = $state<TrainingForm>(untrack(() => ({ ...saved })));
	let msg = $state<{ ok: boolean; text: string } | null>(null);
	let busy = $state(false);
	let lengthNote = $state<{ why: LengthNote; set: number | null } | null>(null);
	const storedMinutes = untrack(() => profile.max_session_min);

	const dirty = $derived(JSON.stringify(form) !== JSON.stringify(saved));
	const goal = $derived(goalById(goalList, form.goal_id));

	function range(min: number, max: number): number[] {
		const out = [];
		for (let n = min; n <= max; n++) out.push(n);
		return out;
	}

	/** The Plan sheet's clamps: a goal's session cap, then the length the count allows. */
	function clamp() {
		const most = maxSessions(goal);
		if (most !== null && form.sessions_per_week > most) form.sessions_per_week = most;
		const fit = fitLength(form.max_session_min, goal, inputs, form.sessions_per_week);
		if (fit.note) {
			form.max_session_min = fit.minutes;
			lengthNote = { why: fit.note, set: fit.minutes };
		}
	}

	function pickGoal() {
		lengthNote = null;
		clamp();
	}

	function setSessions(n: number) {
		form.sessions_per_week = n;
		lengthNote = null;
		clamp();
	}

	// "about N min" at the session count's longest length (TASK-024, the estimate)
	let capAbout = $state<number | null>(null);
	$effect(() => {
		const note = lengthNote;
		capAbout = null;
		if (note?.why.key !== 'sheet_length_max_sessions') return;
		let live = true;
		const id = untrack(() => form.goal_id);
		void aboutAtCap(
			id,
			Number(note.why.params.sessions),
			inputs,
			rules.templates.weekly_layouts
		).then((a) => {
			if (live) capAbout = a;
		});
		return () => {
			live = false;
		};
	});

	function lengthText(n: { why: LengthNote; set: number | null }): string {
		const why = lengthNoteText(n.why, capAbout);
		return n.set === null ? why : `${why} ${m.sheet_length_set({ n: String(n.set) })}`;
	}

	function undo() {
		form = { ...saved };
		lengthNote = null;
		msg = null;
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		msg = null;
		const bodyweight = form.bodyweight.trim() ? parseNumber(form.bodyweight) : null;
		if (form.bodyweight.trim() && bodyweight === null) {
			msg = { ok: false, text: m.profile_bodyweight_invalid() };
			return;
		}
		busy = true;
		try {
			await api.updateProfile({
				goal_id: form.goal_id,
				level: form.level as Profile['level'],
				sessions_per_week: form.sessions_per_week,
				max_session_min: form.max_session_min,
				finisher: form.finisher as Profile['finisher'],
				rest_mode: form.rest_mode as Profile['rest_mode'],
				bodyweight_kg: bodyweight
			});
			saved = { ...form };
			msg = { ok: true, text: m.common_saved() };
			await invalidate('app:auth');
		} catch (err) {
			msg = { ok: false, text: errorMessage(err) };
		} finally {
			busy = false;
		}
	}

	// unsaved changes: leaving the section (or the page) asks first
	beforeNavigate((nav) => {
		if (!dirty || busy) return;
		if (nav.to && nav.from && nav.to.url.href === nav.from.url.href) return;
		if (nav.type === 'leave') {
			nav.cancel(); // the browser's own "Leave site?" dialog
			return;
		}
		if (!confirm(m.profile_leave_unsaved())) nav.cancel();
	});
</script>

<form class="training" onsubmit={save}>
	<Card>
		<h2>{m.profile_goal_level()}</h2>
		{#if goals}
			<label class="field">
				<span>{m.profile_goal()}</span>
				<select bind:value={form.goal_id} onchange={pickGoal}>
					{#each goalList as g (g.id)}
						<option value={g.id}>{goalLabel(g.id)}</option>
					{/each}
				</select>
				<small class="muted">{message(`goal_${form.goal_id}_description`)}</small>
			</label>
		{/if}
		<fieldset class="field">
			<legend>{m.profile_level()}</legend>
			<div class="levels">
				{#each rules.rule_set.levels as level (level)}
					<label class="option" class:on={form.level === level}>
						<input type="radio" name="level" value={level} bind:group={form.level} />
						<strong>{levelLabel(level)}</strong>
						<small class="muted">{label('help_level', level)}</small>
					</label>
				{/each}
			</div>
		</fieldset>
	</Card>

	<Card>
		<h2>{m.profile_usual_week()}</h2>
		<p class="muted small lead">{m.profile_usual_week_help()}</p>
		<div class="field" data-field="sessions">
			<span class="field-label">{m.profile_sessions_per_week()}</span>
			<SegmentedControl
				label={m.profile_sessions_per_week()}
				value={String(form.sessions_per_week)}
				options={range(inputs.sessions_per_week.min, inputs.sessions_per_week.max).map((n) => ({
					value: String(n),
					label: String(n),
					disabled: n > (maxSessions(goal) ?? n)
				}))}
				onchange={(v) => setSessions(Number(v))}
			/>
			{#if maxSessions(goal) !== null && (maxSessions(goal) ?? 0) < inputs.sessions_per_week.max}
				<small class="muted">
					{m.sheet_goal_max_sessions({ max: String(maxSessions(goal)) })}
				</small>
			{/if}
		</div>
		<div class="field" data-field="minutes">
			<span class="field-label">{m.profile_max_session_min()}</span>
			<SegmentedControl
				label={m.profile_max_session_min()}
				value={String(form.max_session_min)}
				options={MINUTE_OPTIONS.map((n) => ({
					value: String(n),
					label: m.profile_minutes({ n: String(n) }),
					disabled: lengthReason(n, goal, inputs, form.sessions_per_week) !== null
				}))}
				onchange={(v) => {
					form.max_session_min = Number(v);
					lengthNote = null;
				}}
				onblocked={(v) => {
					const why = lengthReason(Number(v), goal, inputs, form.sessions_per_week);
					lengthNote = why ? { why, set: null } : null;
				}}
			/>
			{#if lengthNote}
				<small class="muted" role="status">{lengthText(lengthNote)}</small>
			{/if}
			{#if storedMinutes !== null && !(MINUTE_OPTIONS as readonly number[]).includes(storedMinutes)}
				<small class="muted">
					{m.sheet_length_kept({
						n: String(storedMinutes),
						near: String(nearestMinutes(storedMinutes))
					})}
				</small>
			{/if}
			<small class="muted">{m.profile_max_session_help()}</small>
		</div>
	</Card>

	<Card>
		<h2>{m.profile_session_details()}</h2>
		<div class="pair">
			<label class="field">
				<span>{m.profile_finisher()}</span>
				<select bind:value={form.finisher}>
					{#each rules.session.finisher.settings as s (s)}
						<option value={s}>{label('finisher', s)}</option>
					{/each}
				</select>
				<small class="muted">{m.profile_finisher_help()}</small>
			</label>
			<label class="field">
				<span>{m.profile_rest()}</span>
				<select bind:value={form.rest_mode}>
					{#each ['planned', 'shorter', 'longer'] as const as r (r)}
						<option value={r}>{label('profile_rest', r)}</option>
					{/each}
				</select>
				<small class="muted">{m.profile_rest_help()}</small>
			</label>
		</div>
	</Card>

	<Card>
		<h2>{m.profile_body()}</h2>
		<label class="field narrow">
			<span>{m.profile_bodyweight()}</span>
			<input type="text" inputmode="decimal" placeholder="70" bind:value={form.bodyweight} />
			<small class="muted">{m.profile_bodyweight_help()}</small>
		</label>
	</Card>

	<div class="save-bar">
		<Button type="submit" variant="primary" disabled={busy}>{m.profile_save_training()}</Button>
		<Button type="button" variant="ghost" disabled={!dirty || busy} onclick={undo}>
			{m.profile_undo()}
		</Button>
		{#if msg}
			<p class={msg.ok ? 'ok-text' : 'form-error'} role="status">{msg.text}</p>
		{/if}
	</div>
</form>

<style>
	.training {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	h2 {
		margin: 0;
	}

	.lead {
		margin: calc(-1 * var(--space-2)) 0 0;
	}

	.field {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-width: 0;
		margin: 0;
		padding: 0;
		border: 0;
	}

	legend,
	.field-label {
		margin-bottom: var(--space-1);
	}

	.narrow {
		max-width: 16rem;
	}

	.pair {
		display: grid;
		gap: var(--space-4);
		grid-template-columns: repeat(auto-fit, minmax(min(100%, 16rem), 1fr));
	}

	.levels {
		display: grid;
		gap: var(--space-3);
		grid-template-columns: repeat(2, minmax(0, 1fr));
	}

	@media (max-width: 599px) {
		.levels {
			grid-template-columns: 1fr;
		}
	}

	.option {
		position: relative;
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		padding: var(--space-3) 14px;
		border: 1px solid var(--border);
		border-radius: var(--radius-control);
		background: var(--surface-2);
		cursor: pointer;
	}

	.option.on {
		border-color: var(--accent);
		background: var(--accent-soft);
	}

	.option input {
		position: absolute;
		opacity: 0;
		pointer-events: none;
	}

	.option:has(input:focus-visible) {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}

	.save-bar {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-3);
	}

	.save-bar p {
		margin: 0;
	}
</style>
