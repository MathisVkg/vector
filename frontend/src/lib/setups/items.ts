// Editor model for setup items: form fields are strings (what the user typed), converted to the
// API shape with validation. Pure, so it can be unit tested. The backend validates again.

import type { DumbbellDetails, ItemDetails, SetupItemIn, Stability } from '../api/types.js';

export interface PlateForm {
	kg: string;
	count: string;
}

export interface ItemForm {
	equipment_id: string;
	quantity: string;
	// dumbbell
	handle: string;
	plates: PlateForm[];
	maxPerSide: string;
	// kettlebell
	weights: string;
	// barbell (bar kg + the same plate rows)
	barKg: string;
	// support
	stability: Stability;
	label: string; // optional name, e.g. "Sofa extension" (max 40)
}

export type ItemField =
	'quantity' | 'handle' | 'plates' | 'maxPerSide' | 'weights' | 'barKg' | 'label';

export const SUPPORT_LABEL_MAX = 40;

export interface ItemErrors {
	fields: ItemField[];
	/** Indexes of plate rows with invalid values. */
	plateRows: number[];
}

/** Types with details; every other equipment has none. */
export const DETAIL_TYPES = ['dumbbell', 'kettlebell', 'barbell', 'support'] as const;
/** Only supports may appear more than once in a setup (e.g. sofa low + chair medium). */
export const REPEATABLE = new Set(['support']);

/** A number typed with `.` or `,` as decimal separator; null when empty or invalid. */
export function parseNumber(text: string): number | null {
	const t = text.trim().replace(',', '.');
	if (!t || !/^-?\d+(\.\d+)?$/.test(t)) return null;
	return Number(t);
}

function fmt(n: number | undefined | null): string {
	return n === undefined || n === null ? '' : String(n);
}

export function newItem(equipment_id: string): ItemForm {
	return {
		equipment_id,
		quantity: equipment_id === 'dumbbell' ? '2' : '1',
		handle: '',
		plates: equipment_id === 'dumbbell' || equipment_id === 'barbell' ? [newPlate()] : [],
		maxPerSide: '',
		weights: '',
		barKg: '',
		stability: 'medium',
		label: ''
	};
}

export function newPlate(): PlateForm {
	return { kg: '', count: '' };
}

export function itemFromApi(item: SetupItemIn): ItemForm {
	const form = newItem(item.equipment_id);
	form.quantity = String(item.quantity);
	const d = item.details as Record<string, unknown>;
	if (typeof d.handle_kg === 'number') form.handle = fmt(d.handle_kg);
	if (typeof d.bar_kg === 'number') form.barKg = fmt(d.bar_kg);
	if (Array.isArray(d.plates)) {
		const rows = (d.plates as { kg: number; count: number }[]).map((p) => ({
			kg: fmt(p.kg),
			count: fmt(p.count)
		}));
		form.plates = rows.length ? rows : [newPlate()];
	}
	if (typeof d.max_plates_per_side === 'number') form.maxPerSide = fmt(d.max_plates_per_side);
	if (Array.isArray(d.weights_kg)) form.weights = (d.weights_kg as number[]).join(', ');
	if (typeof d.stability === 'string') form.stability = d.stability as Stability;
	if (typeof d.label === 'string') form.label = d.label;
	return form;
}

/** Plate rows to API plates. Fully empty rows are ignored; partly filled rows are errors. */
export function parsePlates(rows: PlateForm[]): {
	plates: { kg: number; count: number }[];
	bad: number[];
} {
	const plates: { kg: number; count: number }[] = [];
	const bad: number[] = [];
	rows.forEach((row, i) => {
		if (!row.kg.trim() && !row.count.trim()) return;
		const kg = parseNumber(row.kg);
		const count = parseNumber(row.count);
		if (kg === null || kg <= 0 || count === null || count < 0 || !Number.isInteger(count)) {
			bad.push(i);
		} else {
			plates.push({ kg, count });
		}
	});
	return { plates, bad };
}

/** Dumbbell details from the editor fields (handle, plate rows, optional max plates per side). */
export function dumbbellDetails(form: Pick<ItemForm, 'handle' | 'plates' | 'maxPerSide'>): {
	details: DumbbellDetails | null;
	errors: ItemErrors;
} {
	const errors: ItemErrors = { fields: [], plateRows: [] };
	const handle = parseNumber(form.handle);
	if (handle === null || handle < 0) errors.fields.push('handle');
	const { plates, bad } = parsePlates(form.plates);
	if (bad.length) {
		errors.fields.push('plates');
		errors.plateRows = bad;
	}
	let max: number | undefined;
	if (form.maxPerSide.trim()) {
		const n = parseNumber(form.maxPerSide);
		if (n === null || n < 1 || !Number.isInteger(n)) errors.fields.push('maxPerSide');
		else max = n;
	}
	if (errors.fields.length || handle === null) return { details: null, errors };
	const details: DumbbellDetails = { handle_kg: handle, plates };
	if (max !== undefined) details.max_plates_per_side = max;
	return { details, errors };
}

export function itemToApi(form: ItemForm): { item: SetupItemIn | null; errors: ItemErrors } {
	const errors: ItemErrors = { fields: [], plateRows: [] };
	const quantity = parseNumber(form.quantity);
	if (quantity === null || quantity < 1 || !Number.isInteger(quantity))
		errors.fields.push('quantity');
	let details: ItemDetails = {};
	switch (form.equipment_id) {
		case 'dumbbell': {
			const d = dumbbellDetails(form);
			errors.fields.push(...d.errors.fields);
			errors.plateRows = d.errors.plateRows;
			if (d.details) details = d.details;
			break;
		}
		case 'kettlebell': {
			const parts = form.weights.split(/[;\s]+|,\s+/).filter(Boolean);
			const weights = parts.map(parseNumber);
			if (!weights.length || weights.some((w) => w === null || w <= 0)) {
				errors.fields.push('weights');
			} else {
				details = { weights_kg: weights as number[] };
			}
			break;
		}
		case 'barbell': {
			const bar = parseNumber(form.barKg);
			if (bar === null || bar <= 0) errors.fields.push('barKg');
			const { plates, bad } = parsePlates(form.plates);
			if (bad.length) {
				errors.fields.push('plates');
				errors.plateRows = bad;
			}
			if (bar !== null) details = { bar_kg: bar, plates };
			break;
		}
		case 'support': {
			const label = form.label.trim();
			if (label.length > SUPPORT_LABEL_MAX) errors.fields.push('label');
			details = label ? { stability: form.stability, label } : { stability: form.stability };
			break;
		}
	}
	if (errors.fields.length) return { item: null, errors };
	return { item: { equipment_id: form.equipment_id, quantity: quantity!, details }, errors };
}

/** Equipment ids that can still be added (each once, except supports). */
export function addable(all: readonly string[], items: readonly ItemForm[]): string[] {
	const used = new Set(items.map((i) => i.equipment_id));
	return all.filter((id) => REPEATABLE.has(id) || !used.has(id));
}
