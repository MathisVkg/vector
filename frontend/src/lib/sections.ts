// TASK-024: Profile and System are split into sections. The section is in the URL
// (`?section=mobility`), so reload, back and links work; the default is the first one.

export interface SectionItem<T extends string = string> {
	id: T;
	/** the menu label (PC) and switch label (phone, unless `short`) */
	label: string;
	/** the one-line note under the label (PC menu) */
	note: string;
	/** a shorter switch label on phone ("Tools") */
	short?: string;
	/** a small orange badge on PC ("1 pending"); a dot on phone */
	badge?: string | null;
}

/** The section the URL names, or the first one (unknown or missing). */
export function sectionFrom<T extends string>(
	url: { searchParams: { get(name: string): string | null } },
	ids: readonly T[]
): T {
	const asked = url.searchParams.get('section');
	return (ids as readonly string[]).includes(asked ?? '') ? (asked as T) : ids[0];
}

/** TASK-026: more sections than this are a scrollable row on the phone. */
export const SWITCH_FIT = 4;

/** Where a scrollable row must stand so that one of its items is in the middle (px). */
export function centredScroll(
	row: { clientWidth: number; scrollWidth: number },
	item: { offsetLeft: number; offsetWidth: number }
): number {
	const wanted = item.offsetLeft - (row.clientWidth - item.offsetWidth) / 2;
	return Math.max(0, Math.min(wanted, row.scrollWidth - row.clientWidth));
}

/** The link to a section of the same page (the default one without the parameter). */
export function sectionHref<T extends string>(path: string, id: T, ids: readonly T[]): string {
	return id === ids[0] ? path : `${path}?section=${encodeURIComponent(id)}`;
}
