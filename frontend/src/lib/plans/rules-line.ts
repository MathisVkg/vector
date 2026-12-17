// TASK-024: a block's weeks planned with different rules versions: the plan page says so under
// the week title ("Planned with rules 0.7.1 (block started with 0.6.1)."). Nothing when the
// same, or when the week isn't in a block.
import type { PlanRead } from '../api/types.js';

export function rulesChanged(
	plan: Pick<PlanRead, 'rules_version' | 'block_rules_version'>
): boolean {
	const first = plan.block_rules_version;
	return Boolean(first) && first !== plan.rules_version;
}
