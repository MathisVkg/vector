// The week modifier notice (§9: return after a break, deload week). TASK-011b: the RIR part
// is left out when the break adds no RIR ("20 % fewer sets." instead of "… and RIR +0").
// TASK-012: the light week of a strategist block (volume level "low").
import type { PlanRead } from '../api/types.js';

export type ModifierMessage =
	| { key: 'plan_modifier_deload'; params: { rir: string } }
	| { key: 'plan_modifier_break'; params: { percent: string; rir: string } }
	| { key: 'plan_modifier_break_sets'; params: { percent: string } }
	| { key: 'plan_modifier_light'; params: { percent: string } };

export function modifierMessage(mod: PlanRead['modifier']): ModifierMessage | null {
	if (!mod) return null;
	if (mod.kind === 'deload_week') {
		return { key: 'plan_modifier_deload', params: { rir: String(mod.rir_fixed ?? '') } };
	}
	const percent = String(Math.round((1 - mod.sets_factor) * 100));
	// TASK-012: a "low" week of a strategist block
	if (mod.kind === 'light_week') return { key: 'plan_modifier_light', params: { percent } };
	if (!mod.rir_delta) return { key: 'plan_modifier_break_sets', params: { percent } };
	return { key: 'plan_modifier_break', params: { percent, rir: String(mod.rir_delta) } };
}
