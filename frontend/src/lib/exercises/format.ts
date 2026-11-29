// Display helpers for exercise data (pure, so they can be unit tested without the i18n runtime).

import type { EquipmentGroups } from '../api/types.js';

export interface GroupWords {
	label: (id: string) => string;
	and: string;
	or: string;
	none: string;
}

/**
 * Requirement groups as text: [[a], [b, c]] → "A and (B or C)".
 * Every group is required; inside a group any item is enough.
 */
export function formatEquipmentGroups(groups: EquipmentGroups, words: GroupWords): string {
	const parts = groups
		.filter((group) => group.length > 0)
		.map((group) => {
			const items = group.map(words.label);
			const text = items.join(` ${words.or} `);
			return items.length > 1 && groups.length > 1 ? `(${text})` : text;
		});
	return parts.length ? parts.join(` ${words.and} `) : words.none;
}

export function formatRange(range: { min: number; max: number } | null | undefined): string {
	if (!range) return '–';
	return range.min === range.max ? `${range.min}` : `${range.min}–${range.max}`;
}

export function shortHash(hash: string, length = 12): string {
	return hash.slice(0, length);
}
