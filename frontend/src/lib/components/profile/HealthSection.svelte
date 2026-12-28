<script lang="ts">
	// Profile → Health (TASK-026: its own section, moved out of Training unchanged): the consent
	// and the joint limitations. The list is the page's, so unsaved lines stay when another
	// section is opened.
	import { invalidate } from '$app/navigation';
	import { HeartPulse, Plus, X } from '@lucide/svelte';
	import { api } from '../../api/client.js';
	import { errorMessage } from '../../api/errors.js';
	import type { Limitation, Severity } from '../../api/types.js';
	import { jointLabel, severityLabel } from '../../i18n.js';
	import { m } from '../../paraglide/messages.js';
	import Button from '../ui/Button.svelte';
	import IconButton from '../ui/IconButton.svelte';

	let {
		limitations = $bindable(),
		consentAt,
		joints
	}: { limitations: Limitation[]; consentAt: string | null; joints: string[] } = $props();

	const SEVERITIES: Severity[] = ['mild', 'severe'];

	let healthMsg = $state<{ ok: boolean; text: string } | null>(null);
	let consentChecked = $state(false);

	async function giveConsent() {
		healthMsg = null;
		try {
			await api.setConsent(true);
			await invalidate('app:profile');
		} catch (err) {
			healthMsg = { ok: false, text: errorMessage(err) };
		}
	}

	async function withdrawConsent() {
		if (!confirm(m.health_withdraw_confirm())) return;
		healthMsg = null;
		try {
			await api.setConsent(false);
			limitations = [];
			consentChecked = false;
			await invalidate('app:profile');
		} catch (err) {
			healthMsg = { ok: false, text: errorMessage(err) };
		}
	}

	function addLimitation() {
		const free = joints.find((j) => !limitations.some((l) => l.joint === j));
		if (free) limitations.push({ joint: free, severity: 'mild', note: null });
	}

	async function saveLimitations() {
		healthMsg = null;
		try {
			limitations = await api.setLimitations(
				limitations.map((l) => ({ ...l, note: l.note?.trim() || null }))
			);
			healthMsg = { ok: true, text: m.common_saved() };
		} catch (err) {
			healthMsg = { ok: false, text: errorMessage(err) };
		}
	}
</script>

<!-- Health data is special-category data: kept apart, behind explicit consent. -->
<section class="health" aria-labelledby="health-title">
	<p class="overline"><HeartPulse aria-hidden="true" />{m.health_separate()}</p>
	<h2 id="health-title">{m.health_title()}</h2>
	<div class="notice">
		<p>{m.health_consent_text()}</p>
		<p class="small">{m.health_not_medical()}</p>
	</div>

	{#if !consentAt}
		<label class="check">
			<input type="checkbox" bind:checked={consentChecked} />
			{m.health_consent_checkbox()}
		</label>
		<div>
			<Button variant="primary" disabled={!consentChecked} onclick={giveConsent}>
				{m.health_consent_give()}
			</Button>
		</div>
	{:else}
		<p class="small muted">
			{m.health_consent_given({ date: new Date(consentAt).toLocaleDateString() })}
		</p>
		<h3>{m.health_limitations()}</h3>
		<p class="small muted">{m.health_limitations_help()}</p>
		{#each limitations as lim, i (i)}
			<div class="lim">
				<label>
					<span>{m.health_joint()}</span>
					<select bind:value={lim.joint}>
						{#each joints as j (j)}<option value={j}>{jointLabel(j)}</option>{/each}
					</select>
				</label>
				<label>
					<span>{m.health_severity()}</span>
					<select bind:value={lim.severity}>
						{#each SEVERITIES as s (s)}<option value={s}>{severityLabel(s)}</option>{/each}
					</select>
				</label>
				<label class="grow">
					<span>{m.health_note()}</span>
					<input type="text" maxlength="500" bind:value={lim.note} />
				</label>
				<IconButton
					label={m.health_remove_limitation({ joint: jointLabel(lim.joint) })}
					onclick={() => limitations.splice(i, 1)}
				>
					<X aria-hidden="true" />
				</IconButton>
			</div>
		{/each}
		<div class="row">
			<Button onclick={addLimitation} disabled={limitations.length >= joints.length}>
				<Plus aria-hidden="true" />{m.health_add_limitation()}
			</Button>
			<Button variant="primary" onclick={saveLimitations}>{m.common_save()}</Button>
		</div>
		<p class="small muted">{m.health_severity_help()}</p>
		<div class="row">
			<Button variant="danger" onclick={withdrawConsent}>{m.health_withdraw()}</Button>
		</div>
	{/if}
	{#if healthMsg}
		<p class={healthMsg.ok ? 'ok-text' : 'form-error'} role="status">{healthMsg.text}</p>
	{/if}
</section>

<style>
	h2,
	h3 {
		margin: 0;
	}

	h3 {
		margin-top: var(--space-2);
		font-size: 16px;
	}

	.lim label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.health {
		padding: var(--space-4) 18px;
		border: 1px dashed var(--border-strong);
		border-radius: var(--radius-card);
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.health .overline {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		margin: 0;
	}

	.health .overline :global(svg) {
		width: 14px;
		height: 14px;
	}

	.notice {
		background: var(--surface-2);
		border-radius: var(--radius-control);
		padding: 10px 14px;
	}

	.notice p {
		margin: var(--space-1) 0;
	}

	.check {
		display: flex;
		gap: var(--space-2);
		align-items: flex-start;
	}

	.lim {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2) var(--space-3);
		align-items: flex-end;
		padding: var(--space-2) 0;
		border-bottom: 1px solid var(--border);
	}

	.row {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-3);
		align-items: flex-end;
	}

	.health p {
		margin: 0;
	}
</style>
