"""Strategist planner (TASK-012): the model sets the strategy once, the RulePlanner builds the
week from it.

    RulePlanner with the strategy (presets, required patterns, prefer / avoid, external activity)
    → the block week's volume level (`high`: +1 set on the focus items within §5 and §6)
    → preset balance (e.g. pull >= 1.3 x push): trim, then drop, secondary / accessory items
      on the other side (never a main, never a required pattern)
    → time fill (session.yaml `time_fill`, §4.2: sets first, then a new item with ≥ 2 sets)
    → emphasis minimums not met become `emphasis_unmet` warnings (§17)

The result passes the validator like every plan (`generate_strategist` in plans.service).
"""

from dataclasses import replace
from typing import Any

from app.planner.base import PlanContext
from app.planner.rule_planner import _dedupe, _Run, below_minimum
from app.planner.time_fill import TimeFill, refresh_estimates
from app.plans.schema import PlanDraft, PlanItem, PlanWarning, Reason, RemovedSlot
from app.validator import validate_plan
from app.validator.emphasis import (
    _balance,
    active_presets,
    effective_finisher,
    skipped_balances,
    unmet,
)
from app.validator.rules_math import (
    dose_for,
    session_seconds,
    sets_range,
    trims_of,
    volume_maximum,
    weekly_volume,
)

NAME = "strategist"


class StrategistPlanner:
    name = NAME

    def plan_week(self, ctx: PlanContext) -> PlanDraft:
        return self.plan(ctx)[0]

    def plan(self, ctx: PlanContext) -> tuple[PlanDraft, dict[str, Any]]:
        if ctx.strategy is None:
            raise ValueError("the strategist planner needs a strategy")
        st = ctx.strategy
        # 0.4.0: a goal week's finisher (block week, or the ramp week) wins over the goal's
        choice = ctx.week_focus.finisher if ctx.week_focus is not None else None
        if choice is None and st.ramp:
            ramp = _Run(ctx).ramp_week()
            choice = ramp.finisher if ramp is not None else None
        finisher = effective_finisher(ctx.rules, choice or st.finisher, st.emphasis,
                                      ctx.profile.finisher)  # fmt: skip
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
        filler = TimeFill(ctx, run)
        filled = filler.fill(draft)
        if validate_plan(_with_warnings(filled, ctx, run), ctx.rules, ctx.catalogue):
            meta["time_fill"] = ["skipped: the filled plan failed a check"]
        else:
            draft = filled
            meta["time_fill"] = list(filler.actions)
        draft = refresh_estimates(draft, ctx, run)
        meta["minutes_after_fill"] = [s.estimated_min for s in draft.sessions]
        draft = _with_warnings(draft, ctx, run)
        meta["emphasis_unmet"] = [w.params for w in draft.warnings if w.code == "emphasis_unmet"]
        return draft, meta


def _with_warnings(draft: PlanDraft, ctx: PlanContext, run: _Run) -> PlanDraft:
    """Replace the emphasis and §6 minimum warnings with what this week does not meet (after
    the balance and the time fill)."""
    stale = {"emphasis_unmet", "volume_below_minimum", "volume_below_minimum_group"}
    keep = [w for w in draft.warnings if w.code not in stale]
    keep += run.volume_warnings(draft.sessions)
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


def _week_high(draft: PlanDraft, ctx: PlanContext, run: _Run) -> tuple[PlanDraft, list[str]]:
    """The block week's focus (TASK-013, F): a week with a focus preset gets +1 set on that
    preset's items (volume level `high`: `extra_sets`), unless it is a light or deload week; a
    `high` week without a preset gets them on the main items. Within the §5 range, the §6 caps
    and the time budget. The first entry of the result says what happened."""
    wf = ctx.week_focus
    level = ctx.rules.emphasis.week_levels.get("high")
    if wf is None:
        return draft, []
    light = wf.deload or wf.volume_level == "low" or run.modifier is not None
    if wf.preset is None and (wf.volume_level != "high" or level is None or not level.extra_sets):
        return draft, []
    if light:
        return draft, ["no change: a lighter week"]
    rule = ctx.rules.emphasis.week_focus
    extra = level.extra_sets if wf.volume_level == "high" and level and level.extra_sets else 1
    over = 0
    code = ctx.rules.emphasis.reason_code
    if wf.preset is not None and rule is not None:
        extra, over, code = rule.extra_sets, rule.above_range, rule.reason_code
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
            new_sets = min(it.sets + extra, sets_range(dose, it.role, run.modifier).max + over)
            if new_sets <= it.sets:
                continue
            trial = list(items)
            trial[k] = it.model_copy(
                update={
                    "sets": new_sets,
                    "reasons": _dedupe([*it.reasons, Reason(code=code)]),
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


def _last_of_required(draft: PlanDraft, si: int, item, strategy) -> bool:
    """The item is the week's last of a required pattern, or the session's last of an
    every-session pattern."""
    mine = {item.pattern, item.slot_pattern}

    def others(sessions) -> set[str]:
        return {p for s in sessions for it in s.items if it is not item
                for p in (it.pattern, it.slot_pattern)}  # fmt: skip

    if mine & (set(strategy.required_every_session) - others([draft.sessions[si]])):
        return True
    return bool(mine & (set(strategy.required_patterns) - others(draft.sessions)))


def _failing(draft: PlanDraft, rules_b, run: _Run) -> set[tuple[str, str]]:
    out = set()
    for name, b in rules_b:
        num, den = _balance(draft.sessions, b.by, b.numerator, b.denominator, run.rctx, b.roles)
        if den > 0 and num + 1e-9 < b.min * den:
            out.add((name, b.id))
    return out


def _rebalance(draft: PlanDraft, ctx: PlanContext, run: _Run) -> tuple[PlanDraft, list[str]]:
    """Meet the presets' pattern balances (e.g. pull >= 1.3 x push): first one more set on the
    favoured side (within the §5 range, the time budget and the §6 caps; 0.3.1, so the other
    side keeps its minimums), then work off the other side: a set down to the §5 minimum, then
    dropping the item (logged as a removed slot `emphasis_balance`; only secondary and accessory
    items of a non-required pattern). A change that breaks another balance (e.g. push >= 0.6 x
    pull) or a minimum is not made. Kept only if it validates."""
    skipped = skipped_balances(ctx.rules, run.mode, ctx.strategy.emphasis)
    rules_b = [(n, b) for n, p in active_presets(ctx.rules, ctx.strategy.emphasis)
               for b in p.balance if b.by == "patterns" and (n, b.id) not in skipped]  # fmt: skip
    if not rules_b or not _failing(draft, rules_b, run):
        return draft, []

    def other_rules(d: PlanDraft) -> set:
        # the presets' other minimums (e.g. pull_priority keeps two push items) and the §6
        # minimums of the muscles the change touches must not get worse
        missing = {x for x in unmet(d.sessions, ctx.rules, ctx.catalogue, run.rctx,
                                    ctx.strategy.emphasis, ctx.profile.finisher)
                   if x[1] not in {b.id for _, b in rules_b}}  # fmt: skip
        return missing | below_minimum(d.sessions, run)

    rank = {"accessory": 0, "secondary": 1}
    add_rank = {"main": 0, "secondary": 1, "accessory": 2}
    budget = ctx.request.max_session_min * 60
    code = ctx.rules.emphasis.reason_code

    def fits(d: PlanDraft, si: int) -> bool:
        minutes = ctx.request.max_session_min
        if session_seconds(d.sessions[si].items, ctx.catalogue, ctx.rules, minutes) > budget:
            return False
        volume = weekly_volume(d.sessions, run.rctx)
        return all(v <= volume_maximum(run.rctx, m) + 1e-9 for m, v in volume.items())

    original, notes = draft, []
    for _ in range(12):
        bad = _failing(draft, rules_b, run)
        if not bad:
            break
        name, b = next((n, b) for n, b in rules_b if (n, b.id) in bad)
        options = []
        for si, s in enumerate(draft.sessions):
            for it in s.items:  # 0.3.1: one more set on the favoured side first
                if it.role not in add_rank or it.pattern not in b.numerator:
                    continue
                if b.roles and it.role not in b.roles:
                    continue  # 0.4.0: this balance counts other roles only
                if not it.dosing_profile or trims_of(it.reasons):
                    continue
                dose = dose_for(run.rctx, it.dosing_profile)
                if dose is None or it.sets + 1 > sets_range(dose, it.role, run.modifier).max:
                    continue
                options.append((-1, add_rank[it.role], it.sets, si, it.order, it))
            for it in s.items:
                if b.roles and it.role not in b.roles:
                    continue
                if it.role == "main" and it.pattern in b.denominator and it.dosing_profile:
                    # 0.4.0: last, a main loses one set (never below 2, one trim at most)
                    dose = dose_for(run.rctx, it.dosing_profile)
                    if dose is not None and not trims_of(it.reasons):
                        low = sets_range(dose, it.role, run.modifier, trims=1).min
                        if it.sets > low:
                            options.append((2, 0, -it.sets, si, it.order, it))
                    continue
                if it.role not in rank or it.pattern not in b.denominator:
                    continue
                dose = dose_for(run.rctx, it.dosing_profile) if it.dosing_profile else None
                low = sets_range(dose, it.role, run.modifier).min if dose else it.sets
                kind = 0 if it.sets > low else 1  # trim before drop
                if kind == 1 and _last_of_required(draft, si, it, ctx.strategy):
                    continue  # 0.4.0: a required pattern keeps its last item (week / session)
                options.append((kind, rank[it.role], -it.sets, si, it.order, it))
        changed = False
        for kind, _r, _s, si, _o, it in sorted(options, key=lambda t: t[:5]):
            s = draft.sessions[si]
            if kind == -1:
                reasons = _dedupe([*it.reasons, Reason(code=code)])
                new = it.model_copy(update={"sets": it.sets + 1, "reasons": reasons})
                items = [new if x is it else x for x in s.items]
                removed = list(s.removed)
                what = f"+1 set {it.slot_id} ({it.exercise_id}) for {name} {b.id}"
            elif kind in (0, 2):
                trim = code if kind == 0 else ctx.rules.emphasis.trim_reason_code
                reasons = _dedupe([*it.reasons, Reason(code=trim)])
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
            if kind == -1 and not fits(trial, si):
                continue  # over the time budget or a §6 cap
            if _failing(trial, rules_b, run) - bad:
                continue  # it would break another balance
            if other_rules(trial) - other_rules(draft):
                continue  # it would break a minimum (push items, chest)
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
