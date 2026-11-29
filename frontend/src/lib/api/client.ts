// Typed client for the backend API. In the browser the API lives under /api (Caddy in
// production, the Vite proxy in `pnpm dev`); both strip the prefix before the backend.

import type {
	CatalogueInfo,
	Exercise,
	ExerciseSummary,
	Health,
	RulesContent,
	RulesInfo
} from './types.js';

export const API_BASE = '/api';

export type ApiErrorKind = 'http' | 'network' | 'parse';

export class ApiError extends Error {
	constructor(
		readonly kind: ApiErrorKind,
		readonly path: string,
		readonly status: number | null = null,
		readonly detail: string | null = null
	) {
		super(`${kind} error for ${path}${status ? ` (${status})` : ''}`);
		this.name = 'ApiError';
	}
}

export type Fetch = typeof fetch;

export async function getJson<T>(path: string, fetchFn: Fetch = fetch): Promise<T> {
	const url = API_BASE + path;
	let response: Response;
	try {
		response = await fetchFn(url, { headers: { accept: 'application/json' } });
	} catch {
		throw new ApiError('network', url);
	}
	if (!response.ok) {
		throw new ApiError('http', url, response.status, await errorDetail(response));
	}
	try {
		return (await response.json()) as T;
	} catch {
		throw new ApiError('parse', url, response.status);
	}
}

async function errorDetail(response: Response): Promise<string | null> {
	try {
		const body: unknown = await response.json();
		if (body && typeof body === 'object' && 'detail' in body) {
			const detail = body.detail;
			return typeof detail === 'string' ? detail : JSON.stringify(detail);
		}
	} catch {
		// not JSON (e.g. a proxy error page)
	}
	return null;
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

export const api = {
	health: (f?: Fetch) => getJson<Health>('/health', f),
	rules: (f?: Fetch) => getJson<RulesInfo>('/rules', f),
	rulesContent: (f?: Fetch) => getJson<RulesContent>('/rules/content', f),
	catalogue: (f?: Fetch) => getJson<CatalogueInfo>('/catalogue', f),
	exercises(f?: Fetch): Promise<ExerciseSummary[]> {
		exerciseList ??= getJson<ExerciseSummary[]>('/exercises', f).catch((error: unknown) => {
			exerciseList = null; // retry on the next call
			throw error;
		});
		return exerciseList;
	},
	exercise: (id: string, f?: Fetch) => getJson<Exercise>(`/exercises/${encodeURIComponent(id)}`, f)
};
