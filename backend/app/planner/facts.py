"""What the strategy and the model calls know about the person's setup (TASK-014: moved here
from the removed `strategy_call`): the eligibility checks of a planner context."""

from app.planner.base import PlanContext
from app.planner.rule_planner import _Run
from app.planner.strategy import Checks
from app.validator.rules_math import exclusion


def checks_for(ctx: PlanContext) -> Checks:
    run = _Run(ctx)
    rctx = run.rctx
    cat = ctx.catalogue
    chains = ctx.rules.selection.slot_fallbacks

    def eligible(ex_id: str) -> bool:
        ex = cat.get(ex_id)
        return ex is not None and exclusion(ex, ex.pattern, rctx) is None

    def pattern_ok(pattern: str) -> bool:
        for p in (pattern, *chains.chain(pattern)):
            if any(exclusion(e, p, rctx) is None for e in cat.exercises if e.pattern == p):
                return True
        return False

    def name(ex_id: str) -> str:
        ex = cat.get(ex_id)
        return ex.name if ex is not None else ex_id

    return Checks(
        rules=ctx.rules,
        known=lambda i: cat.get(i) is not None,
        eligible=eligible,
        pattern_ok=pattern_ok,
        name=name,
        level=ctx.profile.level.value,  # 0.5.1: goal rules for some levels only
    )
