// TASK-026: a week's subtitle, "Preparing for climbing · Intermediate · Home" (Today and the plan
// pages). The setup is the one the plan was made for, not today's default.
import type { PlanRead } from '../api/types.js';
import { goalOrModeLabel, levelLabel, planGoalId } from '../i18n.js';

/** `goal` false: the line it follows already names the goal. */
export function planSubtitle(plan: PlanRead, goal = true): string {
	const mobilityOnly = plan.planner_meta?.planner === 'mobility_only'; // mats only: no setup
	return [
		goal ? goalOrModeLabel(planGoalId(plan.inputs), plan.inputs.goal_mode) : null,
		levelLabel(plan.inputs.level),
		mobilityOnly ? null : plan.setup_name
	]
		.filter(Boolean)
		.join(' · ');
}
