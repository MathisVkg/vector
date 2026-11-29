// Progression ladder: walk `easier` / `harder` links from one exercise.

export interface LadderLinks {
	id: string;
	name: string;
	easier: string | null;
	harder: string | null;
}

export interface Rung {
	id: string;
	/** Null when the link points to an exercise that is not in the catalogue. */
	name: string | null;
	current: boolean;
	missing: boolean;
}

/** Safety limit; real ladders have 3–8 rungs. */
const MAX_RUNGS = 50;

/**
 * The whole ladder through `startId`, easiest first. A dangling link becomes a `missing` rung
 * and ends that side of the chain; a cycle stops at the first repeated exercise.
 */
export function walkLadder(startId: string, lookup: ReadonlyMap<string, LadderLinks>): Rung[] {
	const start = lookup.get(startId);
	if (!start) return [{ id: startId, name: null, current: true, missing: true }];

	const seen = new Set([start.id]);
	const walk = (direction: 'easier' | 'harder'): Rung[] => {
		const rungs: Rung[] = [];
		let next = start[direction];
		while (next && !seen.has(next) && rungs.length < MAX_RUNGS) {
			seen.add(next);
			const ex = lookup.get(next);
			if (!ex) {
				rungs.push({ id: next, name: null, current: false, missing: true });
				break;
			}
			rungs.push({ id: ex.id, name: ex.name, current: false, missing: false });
			next = ex[direction];
		}
		return rungs;
	};

	const easier = walk('easier').reverse();
	const harder = walk('harder');
	return [...easier, { id: start.id, name: start.name, current: true, missing: false }, ...harder];
}

export function ladderLookup(list: readonly LadderLinks[]): Map<string, LadderLinks> {
	return new Map(list.map((e) => [e.id, e]));
}
