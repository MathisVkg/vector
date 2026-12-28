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

from collections import Counter
from dataclasses import replace
from typing import Any

from app.planner import mobility
from app.planner.base import PlanContext
from app.planner.rule_planner import _dedupe, _Run, below_minimum, held_sets
from app.planner.time_fill import TimeFill, refresh_estimates
from app.plans.schema import PlanDraft, PlanItem, PlanWarning, Reason, RemovedSlot
from app.validator import validate_plan
from app.validator.emphasis import (
    LOWER_BODY,
    _balance,
    active_presets,
    all_presets,
    effective_finisher,
    skipped_balances,
    unmet,
)
from app.validator.rules_math import (
    dose_for,
    session_seconds,
    sets_range,
    trims_of,
    volume_lines,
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
        if run.deload_prev is None:
            draft, meta["balance"] = _rebalance(draft, ctx, run)
        else:  # 0.8.0 (§9): last week was balanced; a deload only lowers sets and effort
            meta["balance"] = []
        if run.rotation_notes:
            meta["block_rotation"] = list(run.rotation_notes)
        filler = TimeFill(ctx, run)
        filled = filler.fill(draft)
        if validate_plan(_with_warnings(filled, ctx, run), ctx.rules, ctx.catalogue):
            meta["time_fill"] = ["skipped: the filled plan failed a check"]
        else:
            draft = filled
            meta["time_fill"] = list(filler.actions)
        draft = refresh_estimates(draft, ctx, run)
        meta["minutes_after_fill"] = [s.estimated_min for s in draft.sessions]
        settings = mobility.settings_of(ctx.strategy)
        if settings is not None:  # 0.6.0 (§19): the mobility add-on
            draft, meta["mobility"] = add_mobility(draft, ctx, run, settings)
        draft = _with_warnings(draft, ctx, run)
        if changes := block_changes(draft, ctx.rules, ctx.catalogue):
            meta["block_changes"] = changes
        meta["emphasis_unmet"] = [w.params for w in draft.warnings if w.code == "emphasis_unmet"]
        return draft, meta


def block_changes(draft: PlanDraft, rules, catalogue) -> list[dict[str, str]]:
    """§10.5 (0.8.0): what this new block changed, for the block page: each new exercise, the one
    it replaces and why."""
    cfg = rules.selection.block_rotation
    if cfg is None:
        return []
    out: dict[str, dict[str, str]] = {}
    for s in draft.sessions:
        for it in s.items:
            for r in it.reasons:
                if r.code not in (cfg.reason_code, cfg.setup_reason_code):
                    continue
                ex = catalogue.get(it.exercise_id)
                out.setdefault(it.slot_id, {
                    "slot": it.slot_id,
                    "exercise_id": it.exercise_id,
                    "name": ex.name if ex is not None else it.exercise_id,
                    "replaces": r.params.get("from", ""),
                    "reason": r.code,
                    "unused_equipment": "yes" if "unused" in r.params.get("why", "") else "",
                })  # fmt: skip
    return list(out.values())


def add_mobility(
    draft: PlanDraft, ctx: PlanContext, run: _Run, settings: mobility.MobilitySettings
) -> tuple[PlanDraft, dict[str, Any]]:
    """0.6.0 (§19): the mobility part at the end of each training session (when chosen) and
    the rest-day mobility sessions. The strength plan is planned first; the part then makes its
    room (finisher, the lowest-value accessory, a shorter part), never cutting mains or the
    goal's required items."""
    prev = run._previous_week()
    deload = (draft.modifier is not None and draft.modifier.kind == "deload_week") or (
        ctx.week_focus is not None and ctx.week_focus.deload
    )
    sel = mobility.selector_for(
        draft,
        ctx.rules,
        ctx.catalogue,
        settings,
        prev_items=prev.mobility if prev is not None else (),
        keep_slots=run.block_prev is not None,
        deload=deload,
    )
    meta: dict[str, Any] = {"settings": settings.model_dump(mode="json")}
    if settings.in_sessions:
        # TASK-022: the plan's own warnings (an unmet goal rule, a relaxed one) are added after
        # this step, so a change is valid when it adds no violation the strength plan lacks
        base = {str(v) for v in validate_plan(draft, ctx.rules, ctx.catalogue)}

        def valid(d: PlanDraft) -> bool:
            return {str(v) for v in validate_plan(d, ctx.rules, ctx.catalogue)} <= base

        res = mobility.add_session_parts(
            draft,
            sel,
            lambda d, si, it: _removable(run, ctx, d, si, it),
            valid,
            ctx.request.max_session_min,
            ctx.time_factor,
        )
        draft = res.draft.model_copy(update={"volume": volume_lines(res.draft.sessions, run.rctx)})
        meta.update(part=res.actions, minutes_before=res.minutes_before,
                    minutes_after=res.minutes_after)  # fmt: skip
    first = None
    if ctx.request.spacing_sessions is not None and draft.sessions:  # a started week
        first = min(s.date for s in draft.sessions)
    rest = mobility.rest_day_sessions(sel, draft.week_start, *mobility.week_days(draft, ctx),
                                      first_day=first)  # fmt: skip
    meta["rest_days"] = [f"{s.template} {s.weekday} {s.estimated_min} min" for s in rest]
    return draft.model_copy(update={"mobility_sessions": rest}), meta


def _removable(run: _Run, ctx: PlanContext, draft: PlanDraft, si: int, item: PlanItem) -> bool:
    """0.6.0 (§19.2): what the mobility part may take out of a session: a finisher the goal
    doesn't insist on, and accessories that aren't a goal's (or a preset's) required items."""
    if item.role == "finisher":
        return ctx.profile.finisher != "always"
    if item.role != "accessory":
        return False
    if run.strategy is not None and _last_of_required(draft, si, item, run.strategy):
        return False
    template = draft.sessions[si].template
    pick = next((p for p in run.picks if p.template == template and p.slot.id == item.slot_id),
                None)  # fmt: skip
    return not (pick is not None and run._protected(pick))


def _with_warnings(draft: PlanDraft, ctx: PlanContext, run: _Run) -> PlanDraft:
    """Replace the emphasis and §6 minimum warnings with what this week does not meet (after
    the balance and the time fill)."""
    stale = {"emphasis_unmet", "volume_below_minimum", "volume_below_minimum_group"}
    keep = [w for w in draft.warnings if w.code not in stale]
    light = lighter_week(ctx, run)  # 0.4.1: kept, but not shown to the user
    keep += run.volume_warnings(draft.sessions, lighter=light)
    missing = unmet(
        draft.sessions,
        ctx.rules,
        ctx.catalogue,
        run.rctx,
        all_presets(ctx.strategy),
        ctx.profile.finisher,
    )
    keep += [
        PlanWarning(code="emphasis_unmet", params={"preset": p, "rule": r}, suppressed=light)
        for p, r in missing
    ]
    return draft.model_copy(update={"warnings": keep})


def lighter_week(ctx: PlanContext, run: _Run) -> bool:
    """0.4.1: a week with a lightening modifier (break / return, goal ramp, deload) or a
    block `low` week: its emphasis and §6 minimum warnings are noise (suppressed)."""
    wf = ctx.week_focus
    return run.modifier is not None or (wf is not None and (wf.deload or wf.volume_level == "low"))


def _week_high(draft: PlanDraft, ctx: PlanContext, run: _Run) -> tuple[PlanDraft, list[str]]:
    """The block week's focus and volume level, never in a lighter week.

    - a week with a focus preset (TASK-013, F): +`week_focus.extra_sets` on that preset's
      items, up to `above_range` over the §5 range (reason `week_focus`);
    - 0.4.1, a `high` week: +`extra_sets` on every item of `week_levels.high.roles`, in that
      order (secondaries and accessories, then mains), up to the role's `above_range`
      (reason `block_high_week`); items the focus already raised, held at maintenance or
      trimmed are left alone.

    Each set is kept only within the §6 caps and the time budget. The result lists what
    happened (meta `week_focus`)."""
    wf = ctx.week_focus
    if wf is None:
        return draft, []
    level = ctx.rules.emphasis.week_levels.get("high") if wf.volume_level == "high" else None
    high = level is not None and bool(level.extra_sets) and bool(level.roles)
    if wf.preset is None and not high:
        return draft, []
    if lighter_week(ctx, run):
        return draft, ["no change: a lighter week"]
    budget = run.budget
    sessions = [list(s.items) for s in draft.sessions]
    balances = []  # TASK-015: the focus balances a high-week set must not break
    if ctx.strategy is not None:
        skipped = skipped_balances(ctx.rules, run.mode, ctx.strategy.emphasis)
        balances = [
            (n, b)
            for n, p in active_presets(ctx.rules, ctx.strategy.emphasis)
            for b in p.balance
            if b.by == "patterns" and (n, b.id) not in skipped
        ]
    failing_before = _failing(draft, balances, run)
    done: list[str] = []
    raised: set[tuple[int, int]] = set()
    # TASK-020 F1: why focus items took no set ("why: max_sets / no_time / weekly_max <muscle>")
    why: list[str] = []

    def bump(si: int, k: int, extra: int, over: int, code: str) -> None:
        focus_item = code == rule_code
        it = sessions[si][k]
        if not it.dosing_profile or trims_of(it.reasons) or held_sets(it):
            if focus_item:
                why.append("max_sets")
            return
        dose = dose_for(run.rctx, it.dosing_profile, it.slot_pattern)
        if dose is None:
            return
        new_sets = min(it.sets + extra, sets_range(dose, it.role, run.modifier).max + over)
        if new_sets <= it.sets:
            if focus_item:
                why.append("max_sets")
            return
        trial = list(sessions[si])
        trial[k] = it.model_copy(update={
            "sets": new_sets, "reasons": _dedupe([*it.reasons, Reason(code=code)]),
        })  # fmt: skip
        test = [s.model_copy(update={"items": trial if i == si else sessions[i]})
                for i, s in enumerate(draft.sessions)]  # fmt: skip
        if run._seconds_items(trial) > budget:
            if focus_item:
                why.append("no_time")
            return
        if code != rule_code:  # TASK-015: the high week never works against a focus balance
            failing = _failing(draft.model_copy(update={"sessions": test}), balances, run)
            if failing - failing_before or any(
                (n, b.id) in failing and it.pattern in b.denominator for n, b in balances
            ):
                return
            # 0.5.1 (`high_week_favoured_only`): while such a balance fails, only its favoured
            # side takes a set (the time is left for the time fill: skiing, legs ≥ 1.5 × upper)
            if any(
                b.high_week_favoured_only
                and it.pattern not in b.numerator
                and _needs_fill(test, b, run)
                for _n, b in balances
            ):
                return
        volume = weekly_volume(test, run.rctx)
        over_max = [m for m, v in volume.items() if v > volume_maximum(run.rctx, m) + 1e-9]
        if over_max:
            if focus_item:
                why.append(f"weekly_max {sorted(over_max)[0]}")
            return
        sessions[si][k] = trial[k]
        raised.add((si, k))
        done.append(f"+{new_sets - it.sets} set {it.slot_id} ({it.exercise_id}) {code}")

    rule = ctx.rules.emphasis.week_focus
    rule_code = rule.reason_code if rule is not None else None
    if wf.preset is not None and rule is not None:
        focus = next((p.bonus for n, p in active_presets(ctx.rules, [wf.preset])), None)
        for si, items in enumerate(sessions):
            for k, it in enumerate(items):
                if _focus_item(it, focus, ctx):
                    bump(si, k, rule.extra_sets, rule.above_range, rule.reason_code)
    if high:
        code = level.reason_code or ctx.rules.emphasis.reason_code
        # TASK-015 (live check): the high week never undoes a goal rule or a balance — legs
        # held at maintenance stay there, and a main trimmed for a balance stays trimmed
        st = ctx.strategy
        legs_held = st is not None and any(
            p.lower_body_secondary_sets for _n, p in active_presets(ctx.rules, all_presets(st))
        )
        balance_trim = ctx.rules.emphasis.trim_reason_code
        for role in level.roles:
            for si, items in enumerate(sessions):
                for k, it in enumerate(items):
                    if it.role != role or (si, k) in raised:
                        continue
                    if legs_held and {it.pattern, it.slot_pattern} & LOWER_BODY:
                        continue
                    if balance_trim and any(r.code == balance_trim for r in it.reasons):
                        continue
                    bump(si, k, level.extra_sets, level.above_range.get(role, 0), code)
    out = draft.model_copy(update={"sessions": [
        s.model_copy(update={"items": sessions[i]}) for i, s in enumerate(draft.sessions)
    ]})  # fmt: skip
    if not done:
        done.append("no item could take another set (set ranges, caps or time)")
    if why and not any(c.endswith(f" {rule_code}") for c in done):
        # the most common cause first (weekly maximum, then time, then the set ranges on a tie)
        order = {"weekly_max": 0, "no_time": 1, "max_sets": 2}
        counts = Counter(w.split(" ")[0] for w in why)
        top = min(counts, key=lambda c: (-counts[c], order[c]))
        detail = next(w for w in why if w.startswith(top))
        done.append(f"why: {detail}")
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


def _needs_fill(sessions, b, run: _Run) -> bool:
    """0.5.1: the balance fails even with every secondary / accessory of its other side
    dropped (what the rebalance can do), so only the time fill can meet it."""
    num, den = _balance(sessions, b.by, b.numerator, b.denominator, run.rctx, b.roles)
    drop = sum(it.sets for s in sessions for it in s.items
               if it.role in ("secondary", "accessory")
               and it.pattern in b.denominator)  # fmt: skip
    return num + 1e-9 < b.min * (den - drop)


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
                                    all_presets(ctx.strategy), ctx.profile.finisher)
                   if x[1] not in {b.id for _, b in rules_b}}  # fmt: skip
        # 0.5.1: not the quiet muscles (lighter on purpose, e.g. skiing's upper body)
        return missing | (below_minimum(d.sessions, run) - run.quiet_muscles)

    rank = {"accessory": 0, "secondary": 1}
    add_rank = {"main": 0, "secondary": 1, "accessory": 2}
    budget = run.budget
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
                dose = dose_for(run.rctx, it.dosing_profile, it.slot_pattern)
                if dose is None or it.sets + 1 > sets_range(dose, it.role, run.modifier).max:
                    continue
                options.append((-1, add_rank[it.role], it.sets, si, it.order, it))
            for it in s.items:
                if b.roles and it.role not in b.roles:
                    continue
                if it.role == "main" and it.pattern in b.denominator and it.dosing_profile:
                    # 0.4.0: last, a main loses one set (never below 2, one trim at most)
                    dose = dose_for(run.rctx, it.dosing_profile, it.slot_pattern)
                    if dose is not None and not trims_of(it.reasons):
                        low = sets_range(dose, it.role, run.modifier, trims=1).min
                        if it.sets > low:
                            options.append((2, 0, -it.sets, si, it.order, it))
                    continue
                if it.role not in rank or it.pattern not in b.denominator:
                    continue
                dose = (
                    dose_for(run.rctx, it.dosing_profile, it.slot_pattern)
                    if it.dosing_profile
                    else None
                )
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
