"""What the strategy and the model calls know about the person's setup (TASK-014: moved here
from the removed `strategy_call`): the eligibility checks of a planner context, the setup
summary and the exercise ids this person can do, by pattern."""

from typing import Any

from app.planner.base import PlanContext
from app.planner.rule_planner import _Run
from app.planner.strategy import Checks
from app.validator.rules_math import achievable_loads, exclusion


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
    )


def setup_summary(ctx: PlanContext) -> dict[str, Any]:
    caps = ctx.capabilities
    loads = {}
    for kind in ("dumbbell_pair", "dumbbell_single", "kettlebell", "barbell"):
        values = achievable_loads(caps, kind) or []
        if values:
            loads[kind] = [min(values), max(values)]
    return {
        "equipment": sorted(caps.equipment),
        "best_support": caps.support.value if caps.support else None,
        "load_ranges_kg": loads,
    }


def eligible_by_pattern(ctx: PlanContext) -> dict[str, list[str]]:
    """Exercise ids passing the §10.1 hard filters for this person, by pattern."""
    rctx = _Run(ctx).rctx
    by_pattern: dict[str, list[str]] = {}
    for ex in sorted(ctx.catalogue.exercises, key=lambda e: e.id):
        if exclusion(ex, ex.pattern, rctx) is None:
            by_pattern.setdefault(ex.pattern, []).append(ex.id)
    return by_pattern
