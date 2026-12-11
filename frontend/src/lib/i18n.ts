// Labels for catalogue and rule ids, looked up as message keys (`<prefix>_<id>`).
// Unknown ids fall back to the id itself, so new data never breaks a page.

import { m } from './paraglide/messages.js';
import type { ApiError } from './api/client.js';
import type { EquipmentGroups } from './api/types.js';
import { formatEquipmentGroups } from './exercises/format.js';

type Message = (inputs?: Record<string, never>) => string;
const messages = m as unknown as Record<string, Message | undefined>;

export function label(prefix: string, id: string): string {
	const message = messages[`${prefix}_${id}`];
	return typeof message === 'function' ? message() : id;
}

/** `<prefix>_<id>` with parameters, or null when there is no such key (the caller falls back). */
export function labelWith(
	prefix: string,
	id: string,
	params: Record<string, string>
): string | null {
	const message = messages[`${prefix}_${id}`];
	return typeof message === 'function'
		? (message as (p: Record<string, string>) => string)(params)
		: null;
}

/** TASK-017: is there a message for this key? */
export function hasMessage(key: string): boolean {
	return typeof messages[key] === 'function';
}

/** A whole message key with parameters (keys built in pure helpers); unknown keys show as is. */
export function message(key: string, params: Record<string, string> = {}): string {
	const fn = messages[key];
	return typeof fn === 'function' ? (fn as (p: Record<string, string>) => string)(params) : key;
}

export const patternLabel = (id: string) => label('pattern', id);
/** "chest,triceps" (a grouped volume warning) → "Chest, Triceps". */
export const muscleList = (ids: string | undefined) =>
	(ids ?? '')
		.split(',')
		.filter(Boolean)
		.map((id) => label('muscle', id.trim()))
		.join(', ');
export const muscleLabel = (id: string) => label('muscle', id);
export const equipmentLabel = (id: string) => label('equipment', id);
export const loadLabel = (id: string) => label('load', id);
export const jointLabel = (id: string) => label('joint', id);
export const stabilityLabel = (id: string) => label('stability', id);
export const statusLabel = (id: string) => label('status_value', id);
export const modeLabel = (id: string) => label('mode', id);
export const levelLabel = (id: string) => label('level', id);
export const roleLabel = (id: string) => label('role', id);
export const blockLabel = (id: string) => label('block', id);
export const severityLabel = (id: string) => label('severity', id);

export function equipmentText(groups: EquipmentGroups): string {
	return formatEquipmentGroups(groups, {
		label: equipmentLabel,
		and: m.common_and(),
		or: m.common_or(),
		none: m.detail_no_equipment()
	});
}

export function apiErrorText(error: ApiError): string {
	switch (error.kind) {
		case 'http':
			return m.error_http({ status: String(error.status), path: error.path });
		case 'network':
			return m.error_network({ path: error.path });
		case 'parse':
			return m.error_parse({ path: error.path });
		case 'access':
			return m.access_expired();
	}
}
/** A goal's name (TASK-014): `goal_<id>_label`. */
export const goalLabel = (id: string) => message(`goal_${id}_label`);

/** TASK-015: "4290" ms → "4.3 s" (the System page's latency columns). */
export function seconds(ms: number | null | undefined): string {
	return ms === null || ms === undefined ? '–' : `${(ms / 1000).toFixed(1)} s`;
}

/** TASK-015: the model call features, old names mapped to the current ones. */
const LLM_FEATURES: Record<string, string> = {
	goal_suggest: 'goal_suggest',
	planner_strategy: 'goal_suggest', // TASK-012/013, replaced by the goal suggestion
	parse_request: 'goal_suggest', // "Describe your week", replaced by the goal suggestion
	planner_outline: 'planner_outline',
	explain_item: 'explain_item'
};
export const llmFeatureLabel = (feature: string) =>
	message(`llm_feature_${LLM_FEATURES[feature] ?? 'other'}`);
/** TASK-015: a plan's goal label; an old plan without a goal shows its mode. */
export const goalOrModeLabel = (goalId: string | null | undefined, mode: string) =>
	goalId ? goalLabel(goalId) : modeLabel(mode);
/** The goal id stored in a plan's strategy snapshot (null for older plans). */
export function planGoalId(inputs: Record<string, unknown>): string | null {
	const s = inputs.strategy as { goal_id?: unknown } | null | undefined;
	return typeof s?.goal_id === 'string' ? s.goal_id : null;
}

/** A plan warning with its parameters (day, preset, muscles) in the text. */
export function warningText(w: { code: string; params: Record<string, string> }): string {
	const params = {
		...w.params,
		day: w.params.day ? label('weekday', w.params.day) : '',
		preset: w.params.preset ? label('emphasis', w.params.preset) : '',
		muscles: muscleList(w.params.muscles)
	};
	return labelWith('plan_warning', w.code, params) ?? w.code;
}
