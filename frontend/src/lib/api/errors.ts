// TASK-017: every API error the app shows goes through here. The backend answers with a code
// (`{detail: "SWAP_INVALID"}`, `{detail: {code: …}}`, a field list, or a job error starting with
// a code); the user sees the translated `api_error_<code>` message, or a plain sentence for the
// status. A raw code never reaches the screen.

import { m } from '../paraglide/messages.js';
import { hasMessage, message } from '../i18n.js';
import { ApiError } from './client.js';

const CODE = /^([A-Z][A-Z0-9_]{2,})\b/;

/** The backend code at the start of a detail ("PLAN_REJECTED: time_budget" → PLAN_REJECTED). */
export function errorCode(detail: string | null | undefined): string | null {
	if (!detail) return null;
	// field errors look like "week_start: WEEK_STARTED: this week…"
	const field = detail.match(/^[a-z_.0-9]+: ([A-Z][A-Z0-9_]{2,})\b/);
	if (field) return field[1];
	return detail.match(CODE)?.[1] ?? null;
}

/** The message key of a code (`api_error_<code>`), when there is one. */
export function codeKey(code: string): string {
	return `api_error_${code.toLowerCase()}`;
}

/** A translated sentence for a backend code, or null when the code has none. */
export function codeText(code: string | null): string | null {
	if (!code) return null;
	const key = codeKey(code);
	return hasMessage(key) ? message(key) : null;
}

export function errorMessage(err: unknown): string {
	if (!(err instanceof ApiError)) return m.api_error_generic();
	if (err.kind === 'network') return m.api_error_network();
	if (err.kind === 'access') return m.access_expired();
	if (err.kind === 'parse') return m.api_error_server();
	const known = codeText(errorCode(err.detail));
	if (known) return known;
	if (err.status === 401) return m.error_session_expired();
	if (err.status === 403) return m.api_error_forbidden();
	if (err.status === 404) return m.api_error_not_found();
	if (err.status === 409) return m.api_error_conflict();
	if (err.status === 422 || err.status === 400) return m.api_error_invalid();
	if (err.status !== null && err.status >= 500) return m.api_error_server();
	return m.api_error_generic();
}

/** A failed planner job's error: translated when it starts with a code, else the job's text. */
export function jobErrorText(error: string | null | undefined): string {
	if (!error) return m.api_error_generic();
	const known = codeText(errorCode(error));
	if (known) return known;
	return errorCode(error) ? m.api_error_generic() : error;
}
