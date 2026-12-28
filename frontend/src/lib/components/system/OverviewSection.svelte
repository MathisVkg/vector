<script lang="ts">
	// TASK-024: System → Overview. Six status tiles (each with a dot and a link to its section),
	// connection and access, and the recent server errors.
	import type { Result } from '#lib/api/client.js';
	import type {
		CatalogueInfo,
		EmailStatus,
		Health,
		LlmStatus,
		RulesInfo,
		SystemRead
	} from '#lib/api/types.js';
	import ErrorBox from '#lib/components/ErrorBox.svelte';
	import { shortHash } from '#lib/exercises/format.js';
	import { label, seconds } from '#lib/i18n.js';
	import { m } from '#lib/paraglide/messages.js';
	import {
		TILE_SECTION,
		appTone,
		assistantTone,
		backupTone,
		catalogueTone,
		emailTone,
		rulesTone,
		size,
		type SystemSection,
		type TileId,
		type Tone
	} from '#lib/system/status.js';

	let {
		health,
		system,
		rules,
		catalogue,
		email,
		llm,
		hrefOf
	}: {
		health: Result<Health>;
		system: Result<SystemRead>;
		rules: Result<RulesInfo>;
		catalogue: Result<CatalogueInfo>;
		email: Result<EmailStatus>;
		llm: Promise<Result<LlmStatus>>;
		hrefOf: (section: SystemSection) => string;
	} = $props();

	const when = (iso: string | null | undefined) =>
		iso ? new Date(iso).toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' }) : '–';

	const h = $derived(health.ok ? health.data : null);
	const s = $derived(system.ok ? system.data : null);
	const mail = $derived(email.ok ? email.data : null);
	const backup = $derived(s ? s.backup : null);

	// the assistant is never waited on (TASK-018): its tile fills in when the status arrives
	let assistant = $state<LlmStatus | null>(null);
	let assistantFailed = $state(false);
	$effect(() => {
		let live = true;
		void llm.then((r) => {
			if (!live) return;
			assistant = r.ok ? r.data : null;
			assistantFailed = !r.ok;
		});
		return () => {
			live = false;
		};
	});

	const TONE_LABEL: Record<Tone, () => string> = {
		ok: m.system_tone_ok,
		warn: m.system_tone_warn,
		error: m.system_tone_error,
		off: m.system_tone_off
	};
</script>

{#snippet tile(id: TileId, title: string, tone: Tone, value: string, sub: string)}
	{@const target = TILE_SECTION[id]}
	{#if target}
		<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- hrefOf() builds on a resolved path -->
		<a class="tile" href={hrefOf(target)} data-sveltekit-noscroll data-tile={id}>
			{@render inner(title, tone, value, sub)}
		</a>
	{:else}
		<div class="tile" data-tile={id}>{@render inner(title, tone, value, sub)}</div>
	{/if}
{/snippet}

{#snippet inner(title: string, tone: Tone, value: string, sub: string)}
	<span class="tile-head">
		<span class="dot {tone}" role="img" aria-label={TONE_LABEL[tone]()}></span>
		<span class="tile-title">{title}</span>
	</span>
	<span class="tile-value">{value}</span>
	<span class="tile-sub">{sub}</span>
{/snippet}

<div class="tiles">
	{@render tile(
		'app',
		m.system_tile_app(),
		appTone(h),
		s?.version ?? h?.version ?? '–',
		h
			? m.system_tile_app_sub({
					health: h.status === 'ok' ? m.system_ok() : h.status,
					db: h.db === 'ok' ? m.system_ok() : m.system_error()
				})
			: m.system_unreachable()
	)}
	{@render tile(
		'rules',
		m.status_rules(),
		rules.ok ? rulesTone(h) : 'error',
		rules.ok ? rules.data.version : '–',
		rules.ok
			? m.system_tile_rules_sub({
					n: String(rules.data.files.length),
					hash: shortHash(rules.data.content_hash)
				})
			: m.system_unreachable()
	)}
	{@render tile(
		'catalogue',
		m.status_catalogue(),
		catalogue.ok ? catalogueTone(catalogue.data.db_sync) : 'error',
		catalogue.ok
			? m.system_tile_catalogue_value({ n: String(catalogue.data.exercise_count) })
			: '–',
		catalogue.ok
			? `${catalogue.data.version} · ${label('sync', catalogue.data.db_sync)}`
			: m.system_unreachable()
	)}
	{@render tile(
		'backup',
		m.system_tile_backup(),
		backupTone(backup),
		backup === null
			? m.status_backup_off()
			: backup.status === 'ok' || backup.last_ok_time
				? when(backup.status === 'ok' ? backup.time : backup.last_ok_time)
				: backup.status === 'none'
					? m.system_backup_none_short()
					: m.system_error(),
		backup === null
			? m.system_backup_off_sub()
			: [
					backup.restore_check?.status === 'failed' ? m.system_backup_check_failed() : null,
					backup.status === 'ok'
						? size(backup.size_bytes)
						: backup.status === 'error'
							? m.system_backup_last_failed()
							: null,
					backup.schedule?.next_run
						? m.system_backup_next({ time: when(backup.schedule.next_run) })
						: null
				]
					.filter(Boolean)
					.join(' · ')
	)}
	{@render tile(
		'email',
		m.email_title(),
		emailTone(mail),
		mail?.enabled ? m.email_on() : m.email_off(),
		!mail
			? m.system_unreachable()
			: !mail.enabled
				? m.system_email_off_sub()
				: mail.last === null
					? m.email_last_none()
					: (mail.last.ok ? m.system_email_last_ok() : m.system_email_last_failed()) +
						` · ${when(mail.last.at)}`
	)}
	{@render tile(
		'assistant',
		m.llm_title(),
		assistantTone(assistant),
		assistant === null
			? assistantFailed
				? m.system_error()
				: m.llm_checking()
			: !assistant.enabled
				? m.llm_off()
				: assistant.checking && assistant.checked_at === null
					? m.llm_checking()
					: assistant.reachable
						? m.llm_reachable_yes()
						: m.llm_reachable_no(),
		assistant?.enabled
			? `${assistant.model} · ${seconds(assistant.last_latency_ms)}`
			: assistant
				? m.system_assistant_off_sub()
				: ''
	)}
</div>

<section class="card" aria-labelledby="conn-title">
	<h2 id="conn-title">{m.system_connection_title()}</h2>
	{#if s}
		<dl class="rows">
			<div>
				<dt>{m.status_connection()}</dt>
				<dd>
					{m.status_connection_value({ ip: s.client_ip, scheme: s.scheme.toUpperCase() })}
					<span class="badge {s.lan ? 'ok' : 'accent'}">
						{s.lan ? m.status_lan() : m.status_outside()}
					</span>
				</dd>
			</div>
			<div>
				<dt>{m.system_public_url()}</dt>
				<dd>
					{#if s.public_url}
						<span class="mono">{s.public_url}</span>
					{:else}
						<span class="badge warn">{m.system_not_set()}</span>
					{/if}
				</dd>
			</div>
			<div>
				<dt>{m.status_allowed_hosts()}</dt>
				<dd class="mono">{s.allowed_hosts.join(', ')}</dd>
			</div>
			<div>
				<dt>{m.system_outside_lan()}</dt>
				<dd>
					{s.require_cloudflare ? m.system_outside_lan_cloudflare() : m.system_outside_lan_direct()}
				</dd>
			</div>
			<div>
				<dt>{m.status_access()}</dt>
				<dd>
					{s.access.enabled
						? m.status_access_on({ team: s.access.team ?? '' })
						: m.status_access_off()}
				</dd>
			</div>
			{#if s.signin_locks.length}
				<div>
					<dt>{m.status_signin_locks()}</dt>
					<dd>
						{#each s.signin_locks as lock (lock.key)}
							<div class="mono small">
								{m.status_signin_lock_row({
									key: lock.key,
									seconds: String(lock.seconds),
									failures: String(lock.failures)
								})}
							</div>
						{/each}
					</dd>
				</div>
			{/if}
		</dl>
	{:else if !system.ok}
		<ErrorBox error={system.error} />
	{/if}
</section>

<section class="card" aria-labelledby="errors-title">
	<h2 id="errors-title">{m.status_errors()}</h2>
	{#if s}
		{#if s.errors.length}
			<p class="muted small">{m.status_errors_help()}</p>
			<ul class="errors">
				{#each s.errors as e, i (i)}
					<li>
						<span class="muted small">{when(e.time)}</span>
						<span class="mono small">{e.logger}</span>
						<span>{e.message}{e.exception ? ` (${e.exception})` : ''}</span>
					</li>
				{/each}
			</ul>
		{:else}
			<p class="muted small">
				{m.system_errors_none({ time: s.started_at ? when(s.started_at) : '–' })}
			</p>
		{/if}
	{/if}
</section>

<style>
	h2 {
		margin-top: 0;
	}

	.tiles {
		display: grid;
		gap: var(--space-3);
		grid-template-columns: repeat(2, minmax(0, 1fr));
	}

	@media (min-width: 800px) {
		.tiles {
			grid-template-columns: repeat(3, minmax(0, 1fr));
		}
	}

	.tile {
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
		padding: 14px;
		background: var(--surface);
		border: 1px solid var(--border);
		border-radius: 16px;
		color: var(--text);
		text-decoration: none;
	}

	a.tile:hover {
		border-color: var(--border-strong);
		color: var(--text);
	}

	.tile-head {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		font-size: 13px;
		color: var(--muted);
	}

	.tile-value {
		font-size: 18px;
		font-weight: 700;
		overflow-wrap: anywhere;
	}

	.tile-sub {
		font-size: 13px;
		color: var(--muted);
		overflow-wrap: anywhere;
	}

	.dot {
		flex: none;
		width: 9px;
		height: 9px;
		border-radius: 50%;
		background: var(--faint);
	}

	.dot.ok {
		background: var(--accent);
	}

	.dot.warn {
		background: var(--warn);
	}

	.dot.error {
		background: var(--danger);
	}

	.rows {
		margin: 0;
		display: grid;
	}

	.rows > div {
		display: grid;
		grid-template-columns: minmax(0, 12rem) minmax(0, 1fr);
		gap: var(--space-1) var(--space-3);
		padding: var(--space-2) 0;
		border-top: 1px solid var(--border-subtle);
	}

	.rows > div:first-child {
		border-top: 0;
	}

	@media (max-width: 599px) {
		.rows > div {
			grid-template-columns: minmax(0, 1fr);
		}
	}

	.rows dt {
		color: var(--muted);
	}

	.rows dd {
		margin: 0;
		min-width: 0;
		overflow-wrap: anywhere;
	}

	.errors {
		list-style: none;
		padding: 0;
		margin: 0;
		display: grid;
		gap: var(--space-2);
	}

	.errors li {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-1) var(--space-2);
		overflow-wrap: anywhere;
	}
</style>
