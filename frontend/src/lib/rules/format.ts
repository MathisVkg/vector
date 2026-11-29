// Display helpers for the Rules page (pure).

import type { Range, Slot } from '../api/types.js';

export function isRange(value: unknown): value is Range {
	return (
		typeof value === 'object' &&
		value !== null &&
		Object.keys(value).length === 2 &&
		typeof (value as Range).min === 'number' &&
		typeof (value as Range).max === 'number'
	);
}

/** A rule value as short text: ranges as `a–b`, lists comma-separated, null as `–`. */
export function valueText(value: unknown): string {
	if (value === null || value === undefined) return '–';
	if (isRange(value)) return value.min === value.max ? `${value.min}` : `${value.min}–${value.max}`;
	if (Array.isArray(value)) return value.length ? value.map(valueText).join(', ') : '–';
	if (typeof value === 'object') {
		return Object.entries(value)
			.map(([k, v]) => `${k}: ${valueText(v)}`)
			.join('; ');
	}
	return typeof value === 'string' ? value : JSON.stringify(value);
}

/**
 * Nested rule objects as `[dotted.key, text]` rows, for sections shown as a plain table.
 * Ranges and lists stay one row; `version` keys are left out.
 */
export function flatten(value: unknown, prefix = ''): [string, string][] {
	if (typeof value !== 'object' || value === null || Array.isArray(value) || isRange(value)) {
		return [[prefix, valueText(value)]];
	}
	return Object.entries(value).flatMap(([key, v]) =>
		key === 'version' ? [] : flatten(v, prefix ? `${prefix}.${key}` : key)
	);
}

/** Slot ids whose pattern or dosing differ from the base session, or that are new. */
export function changedSlots(base: readonly Slot[], modified: readonly Slot[]): Set<string> {
	const byId = new Map(base.map((s) => [s.id, s]));
	return new Set(
		modified
			.filter((s) => {
				const b = byId.get(s.id);
				return !b || b.pattern !== s.pattern || b.dosing !== s.dosing || b.role !== s.role;
			})
			.map((s) => s.id)
	);
}

export function seconds(value: number): string {
	if (value < 60 || value % 60 !== 0) return `${value} s`;
	return `${value / 60} min`;
}
