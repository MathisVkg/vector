// TASK-024: System → Overview. The status dot of each tile, with the same rules as the badges
// on the cards: accent = OK, orange = warning, red = error, grey = off.
import type {
	BackupStatus,
	BackupsRead,
	DbSync,
	EmailStatus,
	Health,
	LlmStatus,
	UserListItem
} from '../api/types.js';

export type Tone = 'ok' | 'warn' | 'error' | 'off';

export const SYSTEM_SECTIONS = ['overview', 'people', 'services', 'tools'] as const;
export type SystemSection = (typeof SYSTEM_SECTIONS)[number];

export type TileId = 'app' | 'rules' | 'catalogue' | 'backup' | 'email' | 'assistant';

/** Where a tile leads: the app stays on Overview (its details are there); rules and catalogue
 * → Planner tools; backup, email, assistant → Services. */
export const TILE_SECTION: Record<TileId, SystemSection | null> = {
	app: null,
	rules: 'tools',
	catalogue: 'tools',
	backup: 'services',
	email: 'services',
	assistant: 'services'
};

export function appTone(health: Health | null): Tone {
	if (!health) return 'error';
	return health.db === 'ok' && health.status === 'ok' ? 'ok' : 'error';
}

export function rulesTone(health: Health | null): Tone {
	return health?.rules === 'error' ? 'error' : 'ok';
}

const SYNC_TONE: Record<DbSync, Tone> = {
	synced: 'ok',
	unchanged: 'ok',
	error: 'error',
	skipped: 'warn'
};

export function catalogueTone(sync: DbSync | null): Tone {
	return sync === null ? 'error' : SYNC_TONE[sync];
}

export function backupTone(backup: BackupStatus | null): Tone {
	if (backup === null) return 'off';
	// TASK-027: a backup that can't be restored needs a look
	if (backup.status === 'ok') return backup.restore_check?.status === 'failed' ? 'warn' : 'ok';
	if (backup.status === 'none') return 'warn';
	return 'error'; // error, unreadable
}

export function emailTone(email: EmailStatus | null): Tone {
	if (!email || !email.enabled) return 'off';
	if (email.last && !email.last.ok) return 'error';
	return email.links ? 'ok' : 'warn'; // no PUBLIC_URL: link mails can't be sent
}

export function assistantTone(llm: LlmStatus | null): Tone {
	if (!llm || !llm.enabled) return 'off';
	if (llm.checking && llm.checked_at === null) return 'off';
	if (!llm.reachable) return 'error';
	return llm.model_available === false ? 'warn' : 'ok';
}

/** Accounts closed and waiting to be deleted for good (the People badge). */
export function pendingDeletion(users: UserListItem[] | null): number {
	return (users ?? []).filter((u) => u.state === 'deletion_pending').length;
}

export function size(bytes: number | undefined): string {
	if (!bytes) return '0 B';
	if (bytes < 1024) return `${bytes} B`;
	if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
	return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/** TASK-027: how the page's own request stands: still busy, its result, or gone (another
 * request or a restarted service took its place). */
export function requestState(id: string, read: BackupsRead): 'busy' | 'ok' | 'failed' | 'gone' {
	if (read.last_request?.id === id) return read.last_request.ok ? 'ok' : 'failed';
	return read.busy ? 'busy' : 'gone';
}

/** The invites list: Open (pending only, the default) or All. */
export function shownInvites<T extends { status: string }>(
	invites: T[],
	filter: 'open' | 'all'
): T[] {
	return filter === 'all' ? invites : invites.filter((i) => i.status === 'pending');
}

/** The Assistant calls table: the last 5, or all of them. */
export const CALLS_SHOWN = 5;
export function shownCalls<T>(calls: T[], all: boolean): T[] {
	return all ? calls : calls.slice(0, CALLS_SHOWN);
}
