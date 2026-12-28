// Typed client for the backend API. In the browser the API lives under /api (Caddy in
// production, the Vite proxy in `pnpm dev`); both strip the prefix before the backend.
// The session is an HTTP-only cookie: same-origin requests send it automatically.

import type {
	BackupsRead,
	AuthOptions,
	EmailStatus,
	Capabilities,
	CatalogueInfo,
	Exercise,
	ExerciseSummary,
	MobilityCheck,
	MobilityCheckCreate,
	MobilityOnlyPreview,
	MobilityOnlyRequest,
	PlanEstimate,
	MobilityRead,
	MobilitySettings,
	Health,
	SystemRead,
	InviteCreated,
	InviteRead,
	LinkRead,
	TokenCheck,
	Limitation,
	LoadsRead,
	Me,
	Profile,
	ProfileUpdate,
	RulesContent,
	RulesInfo,
	Setup,
	SetupItemIn,
	UserListItem,
	GenerateRequest,
	Activity,
	ActivityCreate,
	BlockRead,
	BlockRequest,
	GoalChange,
	GoalsRead,
	GoalTestRequest,
	RatingRead,
	SuggestResult,
	JobRead,
	RatingCreate,
	ExerciseHistory,
	FinishBody,
	HistorySummary,
	SessionRead,
	SessionSummary,
	SetCreate,
	SetRead,
	SetValues,
	ExplainRead,
	LlmCallRead,
	LlmStatus,
	PlanListItem,
	PlanRead
} from './types.js';

import { looksLikeAccess, markExpired, noteOk, probeAccess } from './access.svelte.js';

export const API_BASE = '/api';

/** `access` (TASK-020): Cloudflare Access sent its login instead of vector's answer. */
export type ApiErrorKind = 'http' | 'network' | 'parse' | 'access';

export class ApiError extends Error {
	constructor(
		readonly kind: ApiErrorKind,
		readonly path: string,
		readonly status: number | null = null,
		/** Readable detail: the backend's code (e.g. `INVITE_INVALID`) or field errors. */
		readonly detail: string | null = null
	) {
		super(`${kind} error for ${path}${status ? ` (${status})` : ''}`);
		this.name = 'ApiError';
	}

	get unauthorized(): boolean {
		return this.kind === 'http' && this.status === 401;
	}
}

export type Fetch = typeof fetch;

/** One request; an answer that isn't 2xx is thrown as an ApiError. */
async function send(
	method: string,
	path: string,
	body?: unknown,
	fetchFn: Fetch = fetch,
	signal?: AbortSignal
): Promise<Response> {
	const url = API_BASE + path;
	const init: RequestInit = { method, headers: { accept: 'application/json' }, signal };
	if (body !== undefined) {
		init.headers = { ...init.headers, 'content-type': 'application/json' };
		init.body = JSON.stringify(body);
	}
	let response: Response;
	try {
		response = await fetchFn(url, init);
	} catch {
		if (await probeAccess(fetchFn)) {
			markExpired();
			throw new ApiError('access', url);
		}
		throw new ApiError('network', url);
	}
	if (looksLikeAccess(response)) {
		markExpired();
		throw new ApiError('access', url);
	}
	if (response.status < 500) noteOk();
	if (!response.ok) {
		throw new ApiError('http', url, response.status, await errorDetail(response));
	}
	return response;
}

async function request<T>(
	method: string,
	path: string,
	body?: unknown,
	fetchFn: Fetch = fetch,
	signal?: AbortSignal
): Promise<T> {
	const response = await send(method, path, body, fetchFn, signal);
	if (response.status === 204) return undefined as T;
	try {
		return (await response.json()) as T;
	} catch {
		throw new ApiError('parse', API_BASE + path, response.status);
	}
}

/** TASK-027: a file as the answer (the download of a backup needs a POST with the password). */
async function requestFile(path: string, body: unknown): Promise<Blob> {
	const response = await send('POST', path, body);
	try {
		return await response.blob();
	} catch {
		throw new ApiError('network', API_BASE + path); // cut off on the way
	}
}

export function getJson<T>(path: string, fetchFn: Fetch = fetch): Promise<T> {
	return request<T>('GET', path, undefined, fetchFn);
}

/** FastAPI error bodies: `{detail: "CODE"}`, `{detail: {code, reason}}` or a list of field errors. */
export function formatDetail(detail: unknown): string {
	if (typeof detail === 'string') return detail;
	if (Array.isArray(detail)) {
		return detail
			.map((e: { loc?: unknown[]; msg?: string }) => {
				const loc = (e.loc ?? []).filter((p) => p !== 'body').join('.');
				return loc ? `${loc}: ${e.msg ?? ''}` : (e.msg ?? '');
			})
			.join('; ');
	}
	if (detail && typeof detail === 'object') {
		const d = detail as { code?: string; reason?: string };
		if (d.code) return d.reason ? `${d.code}: ${d.reason}` : d.code;
	}
	return JSON.stringify(detail);
}

async function errorDetail(response: Response): Promise<string | null> {
	try {
		const body: unknown = await response.json();
		if (body && typeof body === 'object' && 'detail' in body) {
			return formatDetail(body.detail);
		}
	} catch {
		// not JSON (e.g. a proxy error page)
	}
	return null;
}

// TASK-017 (D): the rule set (47 KB, the same for everyone) only changes with a deploy: load it
// once per page load (a reload gets a new one). A failed request is not kept.
const cached = new Map<string, Promise<unknown>>();
function once<T>(key: string, load: () => Promise<T>): Promise<T> {
	let p = cached.get(key) as Promise<T> | undefined;
	if (!p) {
		p = load();
		p.catch(() => cached.delete(key));
		cached.set(key, p);
	}
	return p;
}

/** Outcome of one request, so a page can show each failure next to the part it affects. */
export type Result<T> = { ok: true; data: T } | { ok: false; error: ApiError };

export async function attempt<T>(promise: Promise<T>): Promise<Result<T>> {
	try {
		return { ok: true, data: await promise };
	} catch (error) {
		if (error instanceof ApiError) return { ok: false, error };
		throw error;
	}
}

// The catalogue only changes on redeploy, so the list is fetched once per page load.
let exerciseList: Promise<ExerciseSummary[]> | null = null;

export function clearCaches(): void {
	exerciseList = null;
}

const enc = encodeURIComponent;

export const api = {
	// public
	health: (f?: Fetch) => getJson<Health>('/health', f),
	login: (email: string, password: string) =>
		request<void>('POST', '/auth/login', { email, password }),
	logout: () => request<void>('POST', '/auth/logout'),
	/** TASK-023: with the invite link's token (`/register#invite=<token>`). */
	register: (token: string, name: string, email: string, password: string) =>
		request<unknown>('POST', '/auth/register', { token, name, email, password }),

	// catalogue and rules
	rules: (f?: Fetch) => getJson<RulesInfo>('/rules', f),
	rulesContent: (f?: Fetch) => once('rules', () => getJson<RulesContent>('/rules/content', f)),
	catalogue: (f?: Fetch) => getJson<CatalogueInfo>('/catalogue', f),
	exercises(f?: Fetch): Promise<ExerciseSummary[]> {
		exerciseList ??= getJson<ExerciseSummary[]>('/exercises', f).catch((error: unknown) => {
			exerciseList = null; // retry on the next call
			throw error;
		});
		return exerciseList;
	},
	exercise: (id: string, f?: Fetch) => getJson<Exercise>(`/exercises/${enc(id)}`, f),

	// me
	me: (f?: Fetch) => getJson<Me>('/me', f),
	updateProfile: (update: ProfileUpdate) => request<Profile>('PATCH', '/me/profile', update),
	setConsent: (consent: boolean) => request<Profile>('PUT', '/me/consent', { consent }),
	limitations: (f?: Fetch) => getJson<Limitation[]>('/me/limitations', f),
	setLimitations: (items: Limitation[]) => request<Limitation[]>('PUT', '/me/limitations', items),
	prefs: (f?: Fetch) => getJson<Record<string, 'like' | 'dislike'>>('/me/prefs', f),
	setPref: (exerciseId: string, pref: 'like' | 'dislike' | null) =>
		request<Record<string, 'like' | 'dislike'>>('PUT', `/me/prefs/${enc(exerciseId)}`, { pref }),
	/** TASK-017: the rest chosen per exercise on Today (s). */
	rests: (f?: Fetch) => getJson<Record<string, number>>('/me/rest', f),
	setRest: (exerciseId: string, restSec: number | null) =>
		request<Record<string, number>>('PUT', `/me/rest/${enc(exerciseId)}`, { rest_sec: restSec }),
	exportData: () => getJson<unknown>('/me/export'),
	/** TASK-023: the ZIP (vector-export.json + sets.csv), downloaded by the browser itself. */
	exportZipUrl: `${API_BASE}/me/export.zip`,
	changePassword: (currentPassword: string, newPassword: string) =>
		request<void>('POST', '/me/password', {
			current_password: currentPassword,
			new_password: newPassword
		}),
	deleteAccount: (password: string) => request<void>('DELETE', '/me', { password }),
	/** TASK-024: end every other session of the user (this one stays). */
	logoutOthers: () => request<{ ended: number }>('POST', '/me/sessions/logout-others'),

	// TASK-023: invite sign-up and password reset links (public)
	checkInvite: (token: string) => request<TokenCheck>('POST', '/auth/invite/check', { token }),
	checkReset: (token: string) => request<TokenCheck>('POST', '/auth/reset/check', { token }),
	resetPassword: (token: string, password: string) =>
		request<void>('POST', '/auth/reset', { token, password }),
	/** TASK-023 phase 2: "Forgot password?" is offered only while email is on. */
	authOptions: (f?: Fetch) => getJson<AuthOptions>('/auth/options', f),
	/** Always the same answer, whether the address has an account or not. */
	forgotPassword: (email: string) => request<unknown>('POST', '/auth/forgot', { email }),

	// setups
	setups: (f?: Fetch) => getJson<Setup[]>('/setups', f),
	setup: (id: number, f?: Fetch) => getJson<Setup>(`/setups/${id}`, f),
	createSetup: (name: string) => request<Setup>('POST', '/setups', { name }),
	renameSetup: (id: number, name: string) => request<Setup>('PATCH', `/setups/${id}`, { name }),
	deleteSetup: (id: number) => request<void>('DELETE', `/setups/${id}`),
	activateSetup: (id: number) => request<Setup>('POST', `/setups/${id}/activate`),
	duplicateSetup: (id: number, name: string) =>
		request<Setup>('POST', `/setups/${id}/duplicate`, { name }),
	archiveSetup: (id: number) => request<Setup>('POST', `/setups/${id}/archive`),
	restoreSetup: (id: number) => request<Setup>('POST', `/setups/${id}/restore`),
	setItems: (id: number, items: SetupItemIn[]) =>
		request<Setup>('PUT', `/setups/${id}/items`, items),
	capabilities: (id: number, f?: Fetch) => getJson<Capabilities>(`/setups/${id}/capabilities`, f),
	activeCapabilities: (f?: Fetch) => getJson<Capabilities>('/setups/active/capabilities', f),
	previewDumbbell: (quantity: number, details: unknown) =>
		request<LoadsRead>('POST', '/loads/dumbbell', { quantity, details }),

	// plans
	plans: (query: { status?: string; week?: string } = {}, f?: Fetch) => {
		const q = new URLSearchParams();
		for (const [key, value] of Object.entries(query)) if (value) q.set(key, value);
		return getJson<PlanListItem[]>(`/plans${q.size ? `?${q}` : ''}`, f);
	},
	plan: (id: number, f?: Fetch) => getJson<PlanRead>(`/plans/${id}`, f),
	currentPlan: (f?: Fetch) => getJson<PlanRead>('/plans/current', f),
	generatePlan: (body: GenerateRequest) => request<PlanRead>('POST', '/plans/generate', body),
	/** TASK-017: 409 ACTIVE_PLAN_EXISTS when another plan of the week is active (ask, then replace). */
	activatePlan: (id: number, replace = false) =>
		request<PlanRead>('POST', `/plans/${id}/activate${replace ? '?replace=true' : ''}`),
	deletePlan: (id: number, confirm = false) =>
		request<void>('DELETE', `/plans/${id}${confirm ? '?confirm=true' : ''}`),

	// TASK-014: one Plan flow. A block runs as a job (poll `job(id)`); a week is planned at once.
	goals: (f?: Fetch) => getJson<GoalsRead>('/goals', f), // per user (profile_goal): not cached
	/** TASK-018: `signal` stops waiting (Stop); the server still finishes its model call. */
	suggestGoal: (text: string, form: Record<string, unknown>, signal?: AbortSignal) =>
		request<SuggestResult>('POST', '/plans/suggest', { text, form }, fetch, signal),
	startBlock: (body: BlockRequest) => request<JobRead>('POST', '/blocks', body),
	nextBlockWeek: (blockId: number) => request<JobRead>('POST', `/blocks/${blockId}/next-week`),
	changeBlockGoal: (id: number, body: GoalChange) =>
		request<BlockRead>('PATCH', `/blocks/${id}/goal`, body),
	blocks: (f?: Fetch) => getJson<BlockRead[]>('/blocks', f),
	block: (id: number, f?: Fetch) => getJson<BlockRead>(`/blocks/${id}`, f),
	deleteBlock: (id: number, confirm = false) =>
		request<void>('DELETE', `/blocks/${id}${confirm ? '?confirm=true' : ''}`),
	job: (id: number, f?: Fetch) => getJson<JobRead>(`/jobs/${id}`, f),
	jobs: (limit = 5, f?: Fetch) => getJson<JobRead[]>(`/jobs?limit=${limit}`, f),
	stopJob: (id: number) => request<JobRead>('POST', `/jobs/${id}/stop`),
	retryJob: (id: number) => request<JobRead>('POST', `/jobs/${id}/retry`),
	closeJob: (id: number) => request<void>('DELETE', `/jobs/${id}`),
	// the goal tester (admin)
	goalTest: (body: GoalTestRequest) => request<JobRead>('POST', '/plans/goal-test', body),
	rate: (body: RatingCreate) => request<RatingRead>('POST', '/ratings', body),
	ratings: (jobId?: number, f?: Fetch) =>
		getJson<RatingRead[]>(`/ratings${jobId !== undefined ? `?job_id=${jobId}` : ''}`, f),

	// training (TASK-010)
	startSession: (planSessionId: number) =>
		request<SessionRead>('POST', '/sessions/start', { plan_session_id: planSessionId }),
	currentSession: (f?: Fetch) => getJson<SessionRead>('/sessions/current', f),
	finishSession: (id: number, body: FinishBody) =>
		request<SessionRead>('POST', `/sessions/${id}/finish`, body),
	abandonSession: (id: number) => request<SessionRead>('POST', `/sessions/${id}/abandon`),
	logSet: (sessionId: number, body: SetCreate) =>
		request<SetRead>('POST', `/sessions/${sessionId}/sets`, body),
	editSet: (id: number, body: Partial<SetValues>) => request<SetRead>('PATCH', `/sets/${id}`, body),
	deleteSet: (id: number) => request<void>('DELETE', `/sets/${id}`),
	/** TASK-017: by the set's client id (the offline queue; replaying is safe). */
	editSetByClient: (logId: number, clientId: string, body: Partial<SetValues>) =>
		request<SetRead>('PATCH', `/sessions/${logId}/sets/by-client/${enc(clientId)}`, body),
	deleteSetByClient: (logId: number, clientId: string) =>
		request<void>('DELETE', `/sessions/${logId}/sets/by-client/${enc(clientId)}`),
	historySummary: (f?: Fetch) => getJson<HistorySummary>('/history/summary', f),
	historySessions: (limit = 30, f?: Fetch) =>
		getJson<SessionSummary[]>(`/history/sessions?limit=${limit}`, f),
	historySession: (id: number, f?: Fetch) => getJson<SessionRead>(`/history/sessions/${id}`, f),
	exerciseHistory: (exerciseId: string, f?: Fetch) =>
		getJson<ExerciseHistory>(`/history/exercises/${encodeURIComponent(exerciseId)}`, f),
	activities: (range: { from?: string; to?: string } = {}, f?: Fetch) => {
		const q = new URLSearchParams();
		if (range.from) q.set('from', range.from);
		if (range.to) q.set('to', range.to);
		return getJson<Activity[]>(`/activities${q.size ? `?${q}` : ''}`, f);
	},
	addActivity: (body: ActivityCreate) => request<Activity>('POST', '/activities', body),
	deleteActivity: (id: number) => request<void>('DELETE', `/activities/${id}`),
	// TASK-021: mobility
	mobility: (f?: Fetch) => getJson<MobilityRead>('/me/mobility', f),
	setMobility: (settings: MobilitySettings) =>
		request<MobilityRead>('PUT', '/me/mobility', settings),
	addMobilityCheck: (body: MobilityCheckCreate) =>
		request<MobilityCheck>('POST', '/me/mobility/checks', body),
	deleteMobilityCheck: (id: number) => request<void>('DELETE', `/me/mobility/checks/${id}`),
	// TASK-022: the sheet's "about N min" (the week planned in memory, nothing stored)
	estimatePlan: (body: GenerateRequest) => request<PlanEstimate>('POST', '/plans/estimate', body),
	// TASK-022: "Mobility only" (replaces "Add mobility to this week")
	mobilityOnlyPreview: (body: MobilityOnlyRequest) =>
		request<MobilityOnlyPreview>('POST', '/plans/mobility-only/preview', body),
	mobilityOnly: (body: MobilityOnlyRequest) =>
		request<PlanRead>('POST', '/plans/mobility-only', body),
	swapItem: (planId: number, itemId: number, exerciseId: string) =>
		request<PlanRead>('POST', `/plans/${planId}/items/${itemId}/swap`, { exercise_id: exerciseId }),
	explainItem: (planId: number, itemId: number) =>
		request<ExplainRead>('POST', `/plans/${planId}/items/${itemId}/explain`),

	// LLM assistant
	llmStatus: (f?: Fetch) => getJson<LlmStatus>('/llm/status', f),

	// admin
	invites: (f?: Fetch) => getJson<InviteRead[]>('/admin/invites', f),
	createInvite: (email: string | null, note: string | null = null) =>
		request<InviteCreated>('POST', '/admin/invites', {
			...(email ? { email } : {}),
			...(note ? { note } : {})
		}),
	revokeInvite: (id: number) => request<void>('DELETE', `/admin/invites/${id}`),
	users: (f?: Fetch) => getJson<UserListItem[]>('/admin/users', f),
	resetLink: (userId: string) => request<LinkRead>('POST', `/admin/users/${userId}/reset-link`),
	restoreUser: (userId: string) => request<UserListItem>('POST', `/admin/users/${userId}/restore`),
	emailStatus: (f?: Fetch) => getJson<EmailStatus>('/admin/email', f),
	sendTestEmail: () => request<{ to: string }>('POST', '/admin/email/test'),
	llmCalls: (limit = 20, f?: Fetch) => getJson<LlmCallRead[]>(`/admin/llm-calls?limit=${limit}`, f),
	/** TASK-020: version, connection, Access, backup, sign-in locks, recent errors. */
	system: (f?: Fetch) => getJson<SystemRead>('/admin/system', f),

	// TASK-027: System → Backups; a backup's id is "<folder>/<name>"
	backups: (f?: Fetch) => getJson<BackupsRead>('/admin/backups', f),
	backUpNow: (note: string, replace: string[]) =>
		request<{ id: string }>('POST', '/admin/backups', { note: note || null, replace }),
	runRestoreCheck: () => request<{ id: string }>('POST', '/admin/backups/restore-check'),
	deleteBackup: (id: string) =>
		request<{ id: string }>('DELETE', `/admin/backups/${id.split('/').map(enc).join('/')}`),
	downloadBackup: (id: string, password: string) =>
		requestFile(`/admin/backups/${id.split('/').map(enc).join('/')}/download`, { password })
};
