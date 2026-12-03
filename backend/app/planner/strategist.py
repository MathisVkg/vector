"""Strategist planner (TASK-012): the model sets the strategy once, the RulePlanner builds the
week from it.

    RulePlanner with the strategy (presets, required patterns, prefer / avoid, external activity)
    → the block week's volume level (`high`: +1 set on the focus items within §5 and §6)
    → preset balance (e.g. pull >= 1.3 x push): trim, then drop, secondary / accessory items
      on the other side (never a main, never a required pattern)
    → time fill (structure.yaml `time_fill`, soft, as for the LLMPlanner)
    → emphasis minimums not met become `emphasis_unmet` warnings (§17)

The result passes the validator like every plan (`generate_strategist` in plans.service).
"""

from dataclasses import replace
from typing import Any

from app.planner.base import PlanContext
from app.planner.llm_convert import refresh_estimates
from app.planner.llm_repair import Repair
from app.planner.rule_planner import _dedupe, _Run
from app.plans.schema import PlanDraft, PlanItem, PlanWarning, Reason, RemovedSlot
from app.validator import validate_plan
from app.validator.emphasis import _balance, active_presets, effective_finisher, unmet
from app.validator.rules_math import dose_for, sets_range, trims_of, volume_maximum, weekly_volume

NAME = "strategist"


class StrategistPlanner:
    name = NAME

    def plan_week(self, ctx: PlanContext) -> PlanDraft:
        return self.plan(ctx)[0]

    def plan(self, ctx: PlanContext) -> tuple[PlanDraft, dict[str, Any]]:
        if ctx.strategy is None:
            raise ValueError("the strategist planner needs a strategy")
        st = ctx.strategy
        finisher = effective_finisher(ctx.rules, st.finisher, st.emphasis, ctx.profile.finisher)
        ctx = replace(ctx, profile=replace(ctx.profile, finisher=finisher))
        run = _Run(ctx)
        draft = run.build()
        meta: dict[str, Any] = {
            "planner": NAME,
            "strategy_notes": list(ctx.strategy.notes),
            "layout_notes": list(run.layout.notes) if run.layout else [],
            "minutes_before_fill": [s.estimated_min for s in draft.sessions],
        }
        draft, meta["week_focus"] = _week_high(draft, ctx, run)
        draft, meta["balance"] = _rebalance(draft, ctx, run)
        filler = Repair(ctx=ctx, run=run)
        filled = _no_llm_reasons(filler.fill_time(draft))
        if validate_plan(_with_warnings(filled, ctx, run), ctx.rules, ctx.catalogue):
            meta["time_fill"] = ["skipped: the filled plan failed a check"]
        else:
            draft = filled
            meta["time_fill"] = list(filler.actions)
        draft = refresh_estimates(draft, ctx, run.rctx)
        meta["minutes_after_fill"] = [s.estimated_min for s in draft.sessions]
        draft = _with_warnings(draft, ctx, run)
        meta["emphasis_unmet"] = [w.params for w in draft.warnings if w.code == "emphasis_unmet"]
        return draft, meta


def _with_warnings(draft: PlanDraft, ctx: PlanContext, run: _Run) -> PlanDraft:
    """Replace the emphasis warnings with the minimums this week does not meet."""
    keep = [w for w in draft.warnings if w.code != "emphasis_unmet"]
    missing = unmet(
        draft.sessions,
        ctx.rules,
        ctx.catalogue,
        run.rctx,
        ctx.strategy.emphasis,
        ctx.profile.finisher,
    )
    keep += [
        PlanWarning(code="emphasis_unmet", params={"preset": p, "rule": r}) for p, r in missing
    ]
    return draft.model_copy(update={"warnings": keep})


def _no_llm_reasons(draft: PlanDraft) -> PlanDraft:
    """Items added by the shared time fill carry the app's codes, not the assistant's."""
    sessions = []
    for s in draft.sessions:
        items = [
            it.model_copy(update={"reasons": [r for r in it.reasons if r.code != "llm_choice"]})
            for it in s.items
        ]
        sessions.append(s.model_copy(update={"items": items}))
    return draft.model_copy(update={"sessions": sessions})


def _week_high(draft: PlanDraft, ctx: PlanContext, run: _Run) -> tuple[PlanDraft, list[str]]:
    """Block week with volume level `high`: +1 set on the items of the week's focus preset (or
    on the main items without one), within the §5 range, the §6 caps and the time budget."""
    wf = ctx.week_focus
    level = ctx.rules.emphasis.week_levels.get("high")
    if wf is None or wf.volume_level != "high" or level is None or not level.extra_sets:
        return draft, []
    focus = None
    if wf.preset:
        focus = next((p.bonus for n, p in active_presets(ctx.rules, [wf.preset])), None)
    budget = ctx.request.max_session_min * 60
    done: list[str] = []
    sessions = [list(s.items) for s in draft.sessions]
    for si, items in enumerate(sessions):
        for k, it in enumerate(items):
            if not _focus_item(it, focus, ctx) or not it.dosing_profile or trims_of(it.reasons):
                continue
            dose = dose_for(run.rctx, it.dosing_profile)
            if dose is None:
                continue
            new_sets = min(it.sets + level.extra_sets, sets_range(dose, it.role, run.modifier).max)
            if new_sets <= it.sets:
                continue
            trial = list(items)
            trial[k] = it.model_copy(
                update={
                    "sets": new_sets,
                    "reasons": _dedupe([*it.reasons, Reason(code=ctx.rules.emphasis.reason_code)]),
                }
            )
            test = [
                s.model_copy(update={"items": trial if i == si else sessions[i]})
                for i, s in enumerate(draft.sessions)
            ]
            seconds = run._seconds_items(trial)
            volume = weekly_volume(test, run.rctx)
            if seconds > budget or any(
                v > volume_maximum(run.rctx, m) + 1e-9 for m, v in volume.items()
            ):
                continue
            items[k] = trial[k]
            done.append(f"+{new_sets - it.sets} set {it.slot_id} ({it.exercise_id})")
    out = draft.model_copy(
        update={
            "sessions": [
                s.model_copy(update={"items": sessions[i]}) for i, s in enumerate(draft.sessions)
            ]
        }
    )
    if not done:
        done.append("no item could take another set (set ranges, caps or time)")
    return out, done


def _failing(draft: PlanDraft, rules_b, run: _Run) -> set[tuple[str, str]]:
    out = set()
    for name, b in rules_b:
        num, den = _balance(draft.sessions, b.by, b.numerator, b.denominator, run.rctx)
        if den > 0 and num + 1e-9 < b.min * den:
            out.add((name, b.id))
    return out


def _rebalance(draft: PlanDraft, ctx: PlanContext, run: _Run) -> tuple[PlanDraft, list[str]]:
    """Meet the presets' pattern balances (e.g. pull >= 1.3 x push) by taking work off the other
    side: first a set down to the §5 minimum, then dropping the item (logged as a removed slot
    `emphasis_balance`). Only secondary and accessory items of a non-required pattern; a change
    that breaks another balance (e.g. push >= 0.6 x pull) is not made. Kept only if it validates."""
    rules_b = [(n, b) for n, p in active_presets(ctx.rules, ctx.strategy.emphasis)
               for b in p.balance if b.by == "patterns"]  # fmt: skip
    if not rules_b or not _failing(draft, rules_b, run):
        return draft, []
    rank = {"accessory": 0, "secondary": 1}
    code = ctx.rules.emphasis.reason_code
    original, notes = draft, []
    for _ in range(12):
        bad = _failing(draft, rules_b, run)
        if not bad:
            break
        name, b = next((n, b) for n, b in rules_b if (n, b.id) in bad)
        options = []
        for si, s in enumerate(draft.sessions):
            for it in s.items:
                if it.role not in rank or it.pattern not in b.denominator:
                    continue
                if {it.pattern, it.slot_pattern} & set(ctx.strategy.required_patterns):
                    continue
                dose = dose_for(run.rctx, it.dosing_profile) if it.dosing_profile else None
                low = sets_range(dose, it.role, run.modifier).min if dose else it.sets
                kind = 0 if it.sets > low else 1  # trim before drop
                options.append((kind, rank[it.role], -it.sets, si, it.order, it))
        changed = False
        for kind, _r, _s, si, _o, it in sorted(options, key=lambda t: t[:5]):
            s = draft.sessions[si]
            if kind == 0:
                reasons = _dedupe([*it.reasons, Reason(code=code)])
                new = it.model_copy(update={"sets": it.sets - 1, "reasons": reasons})
                items = [new if x is it else x for x in s.items]
                removed = list(s.removed)
                what = f"-1 set {it.slot_id} ({it.exercise_id}) for {name} {b.id}"
            else:
                items = [x for x in s.items if x is not it]
                items = [x.model_copy(update={"order": k}) for k, x in enumerate(items)]
                removed = [*s.removed, RemovedSlot(slot_id=it.slot_id, pattern=it.slot_pattern,
                                                   reason="emphasis_balance")]  # fmt: skip
                what = f"dropped {it.slot_id} ({it.exercise_id}) for {name} {b.id}"
            trial = draft.model_copy(update={"sessions": [
                x.model_copy(update={"items": items, "removed": removed}) if i == si else x
                for i, x in enumerate(draft.sessions)
            ]})  # fmt: skip
            if _failing(trial, rules_b, run) - bad:
                continue  # it would break another balance
            draft, changed = trial, True
            notes.append(what)
            break
        if not changed:
            notes.append(f"{name} {b.id}: nothing left to take off")
            break
    if draft is not original and validate_plan(
        _with_warnings(draft, ctx, run), ctx.rules, ctx.catalogue
    ):
        return original, ["skipped: the balanced plan failed a check"]
    return draft, notes


def _focus_item(it: PlanItem, focus, ctx: PlanContext) -> bool:
    if it.role == "finisher":
        return False
    if focus is None:
        return it.role == "main"
    ex = ctx.catalogue.get(it.exercise_id)
    return ex is not None and focus.matches(ex)
