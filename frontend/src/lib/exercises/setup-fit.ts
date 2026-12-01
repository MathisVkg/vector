// "With your setup: …" on the exercise detail (pure).

import type { Capabilities, Exercise } from '../api/types.js';
import { doableWith, setupFilter } from './filters.js';

export type SetupFit =
	| { kind: 'no_setup' }
	| { kind: 'not_possible' }
	| { kind: 'bodyweight' }
	| { kind: 'load'; loadType: string; maxKg: number };

const LOADS: Record<string, keyof Capabilities['loads']> = {
	dumbbell_pair: 'dumbbell_pair',
	dumbbell_single: 'dumbbell_single',
	kettlebell: 'kettlebell',
	barbell: 'barbell'
};

export function setupFit(ex: Exercise, caps: Capabilities | null): SetupFit {
	if (!caps) return { kind: 'no_setup' };
	const f = setupFilter(caps);
	if (!doableWith(ex, f.equipment ?? [], f.support)) return { kind: 'not_possible' };
	const key = LOADS[ex.load];
	if (!key) return { kind: 'bodyweight' };
	const loads = caps.loads[key] ?? [];
	if (!loads.length) return { kind: 'not_possible' };
	return { kind: 'load', loadType: ex.load, maxKg: Math.max(...loads) };
}
