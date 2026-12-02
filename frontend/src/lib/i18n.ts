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

export const patternLabel = (id: string) => label('pattern', id);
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
	}
}
