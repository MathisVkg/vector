"""Rules §12 [HARD] checks. Each check is a named function returning `Violation`s.

The validator only depends on the plan data (`app.plans.schema`), the rules and the catalogue,
never on a planner: it checks RulePlanner and strategist output, and edited plans. Plans of the
removed assistant planner (`llm`, `rule_fallback`, TASK-013) keep every check except the
template structure (they have no template): they stay readable, loggable and swappable.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from app.exercises.models import Catalogue
from app.plans.schema import WEEKDAYS, PlanDraft
from app.rules.models import GoalMode, Level, RuleSet, Stability
from app.validator.emphasis import all_presets, plan_layout, unmet
from app.validator.rules_math import (
    LOADED,
    RuleContext,
    achievable_loads,
    allowed_reps,
    dose_for,
    exclusion,
    item_seconds,
    measure_fits,
    rir_range,
    session_seconds,
    sets_range,
    shown_minutes,
    strategy_variants,
    trims_of,
    volume_maximum,
    weekly_volume,
)


@dataclass(frozen=True)
class Violation:
    code: str  # the check that failed
    session: int | None  # session order
    slot: str | None
    message: str

    def __str__(self) -> str:
        where = "".join(
            [
                f" session {self.session}" if self.session is not None else "",
                f" slot {self.slot}" if self.slot else "",
            ]
        )
        return f"[{self.code}]{where}: {self.message}"


Check = Callable[[PlanDraft, RuleContext], list[Violation]]


def context_for(plan: PlanDraft, rules: RuleSet, catalogue: Catalogue) -> RuleContext:
    i = plan.inputs
    return RuleContext(
        rules=rules,
        catalogue=catalogue,
        goal_mode=GoalMode(i.goal_mode),
        level=Level(i.level),
        sessions_per_week=i.sessions_per_week,
        max_session_min=i.max_session_min,
        capabilities=i.capabilities,
        limitations=dict(i.limitations),
        pain_flagged=frozenset(i.pain_flagged),
        emphasis=tuple((i.strategy or {}).get("emphasis", []))
        if plan.planner == "strategist"
        else (),
        dosing_variants=strategy_variants(rules, i.strategy)
        if plan.planner == "strategist"
        else (),
        time_factor=i.time_factor,
    )


# 1 ---------------------------------------------------------------------------------------


def check_exercises(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """Every exercise exists, is curated and passes the §10.1 filters for its slot."""
    out = []
    chains = ctx.rules.selection.slot_fallbacks
    goal = ctx.rules.goals.get((plan.inputs.strategy or {}).get("goal_id"))
    finishers = set(goal.finishers) if goal is not None else set()  # 0.4.2: any pattern
    for s in plan.sessions:
        for it in s.items:
            ex = ctx.exercise(it.exercise_id)
            if ex is None:
                out.append(
                    Violation(
                        "exercise", s.order, it.slot_id, f"unknown exercise {it.exercise_id!r}"
                    )
                )
                continue
            allowed = [it.slot_pattern, *chains.chain(it.slot_pattern)]
            if it.role == "finisher" and it.exercise_id in finishers:
                allowed.append(ex.pattern)
            if it.pattern not in allowed:
                out.append(
                    Violation(
                        "exercise",
                        s.order,
                        it.slot_id,
                        f"pattern {it.pattern!r} can't fill a {it.slot_pattern!r} slot",
                    )
                )
            dose = dose_for(ctx, it.dosing_profile, it.slot_pattern) if it.dosing_profile else None
            why = exclusion(ex, it.pattern, ctx, dose)
            if why == "measure":
                out.append(
                    Violation("exercise", s.order, it.slot_id, role_measure_text(ex, it, ctx))
                )
            elif why is not None:
                out.append(
                    Violation(
                        "exercise", s.order, it.slot_id, f"{ex.id} fails the §10.1 filter {why!r}"
                    )
                )
    return out


def role_measure_text(ex, it, ctx: RuleContext) -> str:
    """A dose that doesn't fit the exercise's measure (reps vs. seconds)."""
    return (
        f"The {it.dosing_profile or it.role} dose can't be used for `{ex.id}` "
        f"(measured in {ex.measure}); use another exercise."
    )


# 2 ---------------------------------------------------------------------------------------

REMOVE_REASONS_FINISHER = {
    "finisher_off",
    "finisher_no_time",
    "time_budget_trim",
    "no_candidate",
    "item_cap",
}


def check_slots_filled(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """Every template slot has an item, or its removal is logged with an allowed reason."""
    out = []
    layout = plan_layout(plan, ctx.rules, ctx.goal_mode)  # strategist plans (TASK-012)
    short = ctx.rules.session.is_short(ctx.max_session_min)
    templates = layout.templates if layout else ctx.rules.templates.resolved(ctx.goal_mode, short)
    fill_code = ctx.rules.session.time_fill.reason_code
    removable = _time_budget_removable(ctx)
    for s in plan.sessions:
        slots = templates.get(s.template)
        if slots is None:
            out.append(Violation("slot", s.order, None, f"unknown template session {s.template!r}"))
            continue
        filled = [it.slot_id for it in s.items]
        removed = {r.slot_id: r for r in s.removed}
        for slot_id in filled:
            if filled.count(slot_id) > 1:
                out.append(Violation("slot", s.order, slot_id, "slot filled twice"))
                break
        known = {slot.id for slot in slots}
        if layout is not None:
            # the strategist's time fill may add accessories (session.yaml time_fill)
            extra = {
                it.slot_id
                for it in s.items
                if it.slot_id not in known
                and it.role in ("accessory", "finisher")
                and any(r.code == fill_code for r in it.reasons)
            }
            filled = [x for x in filled if x not in extra]
        for slot_id in set(filled) | set(removed):
            if slot_id not in known:
                out.append(Violation("slot", s.order, slot_id, "slot is not in the template"))
        for slot in slots:
            if slot.id in filled:
                if slot.id in removed:
                    out.append(Violation("slot", s.order, slot.id, "slot both filled and removed"))
                continue
            r = removed.get(slot.id)
            if r is None:
                out.append(
                    Violation("slot", s.order, slot.id, "slot is neither filled nor removed")
                )
            elif slot.role.value == "finisher":
                if r.reason not in REMOVE_REASONS_FINISHER:
                    out.append(
                        Violation("slot", s.order, slot.id, f"bad removal reason {r.reason!r}")
                    )
            elif (
                r.reason == "time_budget_trim"
                and not removable(slot)
                and not (layout is not None and slot.id in layout.soft)  # 0.5.0 / 0.5.1
            ):
                out.append(
                    Violation(
                        "slot", s.order, slot.id, "the §4 reduction order never removes this slot"
                    )
                )
            elif r.reason == "emphasis_balance" and (
                layout is None or slot.role.value not in ("secondary", "accessory")
            ):
                out.append(
                    Violation(
                        "slot",
                        s.order,
                        slot.id,
                        "only strategist plans drop non-main items for a focus balance",
                    )  # fmt: skip
                )
            elif r.reason == "climbing_recovery" and layout is None:
                out.append(
                    Violation("slot", s.order, slot.id,
                              "only strategist plans leave a slot out for a climbing day")
                )  # fmt: skip
            elif r.reason == "volume_limit" and slot.role.value != "accessory":
                out.append(  # 0.4.0: the §6 cap drops an accessory instead of a one-set item
                    Violation("slot", s.order, slot.id, "the volume cap only drops accessories")
                )
            elif r.reason == "deload_same" and (
                plan.modifier is None or plan.modifier.kind != "deload_week"
            ):
                out.append(  # 0.8.0: only a deload week leaves a slot as last week had it
                    Violation("slot", s.order, slot.id, "only a deload week leaves out this slot")
                )
            elif r.reason == "item_cap" and slot.role.value != "accessory":
                out.append(
                    Violation("slot", s.order, slot.id, "the item cap only drops accessories")
                )
            elif r.reason not in (
                "time_budget_trim",
                "no_candidate",
                "emphasis_balance",
                "climbing_recovery",
                "item_cap",
                "volume_limit",
                "goal_rule_met",
                "deload_same",
            ):
                out.append(Violation("slot", s.order, slot.id, f"bad removal reason {r.reason!r}"))
    return out


LEGACY_PLANNERS = ("llm", "rule_fallback")  # the removed assistant planner (TASK-013)


def check_structure(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """Templates for the RulePlanner (check 2). Strategist plans (TASK-012): the templates with
    the strategy's preset changes, plus the strategy checks (required patterns, avoided
    exercises, emphasis minimums or warnings). Both: at most `max_items_per_session` items
    (0.3.1). Plans of the removed assistant planner have no template: not checked here."""
    if plan.planner in LEGACY_PLANNERS:
        return []
    out = check_items_per_session(plan, ctx) + check_slots_filled(plan, ctx)
    if plan.planner == "strategist":
        out += check_strategy(plan, ctx)
    return out


def check_items_per_session(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    cap = ctx.rules.session.item_cap(plan.inputs.max_session_min)  # 0.7.0: long sessions
    return [
        Violation("structure", s.order, None, f"{len(s.items)} items; at most {cap} a session")
        for s in plan.sessions
        if len(s.items) > cap
    ]


def check_strategy(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    st = plan.inputs.strategy or {}
    out: list[Violation] = []
    patterns = {p for s in plan.sessions for it in s.items for p in (it.pattern, it.slot_pattern)}
    for p in st.get("required_patterns", []):
        if p not in patterns:
            out.append(Violation("strategy", None, None, f"required pattern {p} is missing"))
    avoid = set(st.get("avoid_exercises", [])) | set(st.get("excluded_exercises", []))
    for s in plan.sessions:
        for it in s.items:
            if it.exercise_id in avoid:
                out.append(
                    Violation("strategy", s.order, it.slot_id, f"{it.exercise_id} is avoided")
                )
    # 0.4.0 goal profiles: patterns in every session, weekly limits
    for p in st.get("required_every_session", []):
        for s in plan.sessions:
            if not ctx.rules.templates.allows(s.template, p):
                continue  # 0.7.0 (§3.5): every session of its region
            if not any(p in (it.pattern, it.slot_pattern) for it in s.items):
                out.append(Violation("strategy", s.order, None, f"{p} is required every session"))
    for lim in st.get("limits", []):
        ids = set(lim.get("ids", []))
        count = sum(1 for s in plan.sessions for it in s.items if it.exercise_id in ids)
        if count > lim.get("max_per_week", 0):
            out.append(Violation("strategy", None, None,
                                 f"{count} items of {lim.get('group') or sorted(ids)} "
                                 f"> {lim.get('max_per_week')} a week"))  # fmt: skip
    warned = {
        (w.params.get("preset"), w.params.get("rule"))
        for w in plan.warnings
        if w.code == "emphasis_unmet"
    }
    sessions = sorted(plan.sessions, key=lambda s: s.order)
    for preset, rule in unmet(
        sessions, ctx.rules, ctx.catalogue, ctx, all_presets(st), plan.inputs.finisher
    ):
        if (preset, rule) not in warned:
            out.append(
                Violation(
                    "strategy", None, None, f"emphasis {preset}.{rule} not met and no warning"
                )
            )
    return out


def _time_budget_removable(ctx: RuleContext):
    steps = [
        s
        for s in ctx.rules.session.reduction_order
        if s.action in ("remove", "remove_one") and ctx.goal_mode not in s.not_in_modes
    ]

    def removable(slot) -> bool:
        return any(
            (st.role is not None and st.role == slot.role)
            or (st.pattern is not None and st.pattern == slot.pattern)
            for st in steps
        )

    return removable


# 3 ---------------------------------------------------------------------------------------


def check_session_time(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """Estimated session time ≤ max_session_min (recomputed, not taken from the plan)."""
    out = []
    budget = ctx.time_budget  # 0.8.0 (§4.4): in the user's own pace
    for s in plan.sessions:
        seconds = session_seconds(s.items, ctx.catalogue, ctx.rules, ctx.max_session_min)
        if seconds > budget + 1e-6:
            minutes = shown_minutes(seconds, ctx.time_factor)
            out.append(
                Violation("time", s.order, None, f"{minutes} min > {ctx.max_session_min} min")
            )
    return out


# 4 ---------------------------------------------------------------------------------------


def check_volume(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """Weekly sets per muscle ≤ the §6 maximum, mode caps respected."""
    out = []
    for muscle, sets in sorted(weekly_volume(plan.sessions, ctx).items()):
        maximum = volume_maximum(ctx, muscle)
        if sets > maximum + 1e-9:
            out.append(Violation("volume", None, None, f"{muscle}: {sets:g} sets > {maximum:g}"))
    return out


# 5 ---------------------------------------------------------------------------------------


def check_spacing(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """§7: no two sessions on consecutive days (0.7.0: except upper / lower of a split); at most
    sessions_per_week; dates in the week."""
    out = []
    if len(plan.sessions) > ctx.sessions_per_week:
        out.append(
            Violation(
                "spacing",
                None,
                None,
                f"{len(plan.sessions)} sessions > {ctx.sessions_per_week} per week",
            )
        )
    week_end = plan.week_start + timedelta(days=6)
    for s in plan.sessions:
        if not plan.week_start <= s.date <= week_end:
            out.append(Violation("spacing", s.order, None, f"{s.date} is outside the week"))
        if WEEKDAYS[s.date.weekday()] != s.weekday:
            out.append(Violation("spacing", s.order, None, f"{s.date} is not a {s.weekday}"))
    # 0.7.0 (§3.5): an upper and a lower session may be on consecutive days (a split layout);
    # never two sessions of the same region or a full-body one (no muscle hard two days in a row)
    t = ctx.rules.templates
    by_date = sorted(plan.sessions, key=lambda x: x.date)
    split = any(lay.split_rest_days_between is not None for lay in t.weekly_layouts.values())
    for x, y in zip(by_date, by_date[1:], strict=False):
        if (y.date - x.date).days >= 2:
            continue
        ra, rb = t.region_of(x.template), t.region_of(y.template)
        if split and ra is not None and rb is not None and ra != rb and x.date != y.date:
            continue
        out.append(
            Violation("spacing", None, None, f"sessions on {x.date} and {y.date} are too close")
        )
    return out


# 6 ---------------------------------------------------------------------------------------


def check_dose(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """Main slots ≥ main_min_sets; sets / reps / RIR / rest within the §5 ranges (scaled by the
    §9 modifier, minus one set per trim: §4 time budget, §6 volume limit)."""
    out = []
    fin = ctx.rules.session.finisher
    for s in plan.sessions:
        for it in s.items:
            v = lambda msg, it=it, s=s: out.append(Violation("dose", s.order, it.slot_id, msg))  # noqa: E731
            if it.role == "finisher":
                work, rest = fin.formats.intervals.work, fin.formats.intervals.rest
                if (it.seconds_min, it.seconds_max, it.rest_sec) != (work, work, rest):
                    v(f"finisher must be {work} s work / {rest} s rest intervals")
                total = it.sets * (work + rest)
                if total not in fin.duration:
                    v(f"finisher {total} s outside {fin.duration.min}-{fin.duration.max} s")
                continue
            dose = dose_for(ctx, it.dosing_profile, it.slot_pattern) if it.dosing_profile else None
            if dose is None:
                v(f"no dose for profile {it.dosing_profile!r}")
                continue
            if it.role == "main" and it.sets < ctx.rules.session.main_min_sets:
                v(f"main slot with {it.sets} sets < {ctx.rules.session.main_min_sets}")
            allowed = sets_range(dose, it.role, plan.modifier, trims_of(it.reasons))
            wf = ctx.rules.emphasis.week_focus
            if (
                wf is not None
                and plan.planner == "strategist"
                and any(r.code == wf.reason_code for r in it.reasons)
            ):  # 0.3.1: the block week's focus may add sets over the §5 range
                allowed = allowed.model_copy(update={"max": allowed.max + wf.above_range})
            hl = ctx.rules.emphasis.week_levels.get("high")
            if (
                hl is not None
                and hl.reason_code
                and plan.planner == "strategist"
                and any(r.code == hl.reason_code for r in it.reasons)
            ):  # 0.4.1: the block's high week may add a set over the §5 range
                allowed = allowed.model_copy(
                    update={"max": allowed.max + hl.above_range.get(it.role, 0)}
                )
            if it.sets not in allowed:
                v(f"{it.sets} sets outside {allowed.min}-{allowed.max}")
            ex = ctx.exercise(it.exercise_id)
            if ex is not None and not measure_fits(ex, dose):
                pass  # reported by check 1 (role / measure)
            elif ex is not None and ex.measure == "seconds":
                if dose.seconds is None or (it.seconds_min, it.seconds_max) != (
                    dose.seconds.min,
                    dose.seconds.max,
                ):
                    want = f"{dose.seconds.min}-{dose.seconds.max}" if dose.seconds else "none"
                    v(
                        f"seconds {it.seconds_min}-{it.seconds_max} do not match the dose: "
                        f"use exactly {want} ({it.dosing_profile})"
                    )
            else:
                reps = allowed_reps(ctx.rules, dose, it)  # §8.2: extended on ladder rungs 1–2
                if reps is None or (it.reps_min, it.reps_max) != (reps.min, reps.max):
                    want = f"{reps.min}-{reps.max}" if reps else "none"
                    v(
                        f"reps {it.reps_min}-{it.reps_max} do not match the dose: "
                        f"use exactly {want} ({it.dosing_profile})"
                    )
                elif (
                    it.progression
                    and it.progression.target_reps is not None
                    and not (reps.min <= it.progression.target_reps <= reps.max)
                ):
                    v(f"target {it.progression.target_reps} reps outside {reps.min}-{reps.max}")
            rir = rir_range(dose, plan.modifier)
            if (
                it.rir_min is None
                or it.rir_max is None
                or not (rir.min <= it.rir_min <= it.rir_max <= rir.max)
            ):
                v(f"RIR {it.rir_min}-{it.rir_max} outside {rir.min}-{rir.max}")
            if it.rest_sec not in dose.rest:
                v(f"rest {it.rest_sec} s outside {dose.rest.min}-{dose.rest.max} s")
    return out


# 7 ---------------------------------------------------------------------------------------


def check_loads(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """Loads (and load hints) are in the achievable set for the exercise's load type."""
    out = []
    caps = ctx.capabilities
    for s in plan.sessions:
        for it in s.items:
            ex = ctx.exercise(it.exercise_id)
            if ex is None:
                continue
            loads = achievable_loads(caps, ex.load)
            if ex.load not in LOADED:
                if it.load_kg is not None or it.load_hint is not None:
                    out.append(
                        Violation("load", s.order, it.slot_id, f"no load for a {ex.load} exercise")
                    )
                continue
            allowed = set(loads or [])
            if it.load_hint is None:
                out.append(
                    Violation("load", s.order, it.slot_id, "loaded exercise without load hint")
                )
            elif it.load_hint.load_type != ex.load or not set(it.load_hint.loads_kg) <= allowed:
                out.append(
                    Violation("load", s.order, it.slot_id, "load hint outside the achievable loads")
                )
            if it.load_kg is not None and it.load_kg not in allowed:
                out.append(
                    Violation("load", s.order, it.slot_id, f"{it.load_kg} kg is not achievable")
                )
    return out


# 8 ---------------------------------------------------------------------------------------


def check_pain_flags(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """No exercise pain-flagged in the last 7 days (no session logs yet: the list is empty)."""
    return [
        Violation("pain", s.order, it.slot_id, f"{it.exercise_id} is pain-flagged")
        for s in plan.sessions
        for it in s.items
        if it.exercise_id in ctx.pain_flagged
    ]


# 9 ---------------------------------------------------------------------------------------


def check_rules_version(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """The rule set version (and hash) the plan was checked against is recorded on it."""
    out = []
    if plan.rules_version != ctx.rules.version or plan.rules_hash != ctx.rules.content_hash:
        out.append(
            Violation(
                "rules_version",
                None,
                None,
                f"plan made with rules {plan.rules_version} ({plan.rules_hash[:12]}), "
                f"loaded {ctx.rules.version} ({ctx.rules.content_hash[:12]})",
            )
        )
    return out


# 10 --------------------------------------------------------------------------------------


def check_support(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """Exercises needing a support use one whose stability meets the minimum (§10.4)."""
    out = []
    order = list(Stability)
    best = ctx.capabilities.support
    for s in plan.sessions:
        for it in s.items:
            ex = ctx.exercise(it.exercise_id)
            if ex is None or ex.support is None:
                continue
            if best is None or order.index(best) < order.index(ex.support):
                out.append(
                    Violation(
                        "support",
                        s.order,
                        it.slot_id,
                        f"{ex.id} needs {ex.support.value} support, setup has {best}",
                    )
                )
    return out


CHECKS: tuple[Check, ...] = (
    check_exercises,
    check_structure,  # templates (rule, strategist); none for legacy assistant plans
    check_session_time,
    check_volume,
    check_spacing,
    check_dose,
    check_loads,
    check_pain_flags,
    check_rules_version,
    check_support,
)


def strength_view(plan: PlanDraft) -> PlanDraft:
    """0.6.0 (§19): the plan without its mobility (the strength checks' view). A slot the
    mobility part made room for reads as a §4 time-budget trim."""
    has = (
        bool(plan.mobility_sessions)
        or any(it.block == "mobility" for s in plan.sessions for it in s.items)
        or any(r.reason == "mobility_room" for s in plan.sessions for r in s.removed)
    )
    if not has:
        return plan
    sessions = [
        s.model_copy(
            update={
                "items": [it for it in s.items if it.block != "mobility"],
                "removed": [
                    r.model_copy(update={"reason": "time_budget_trim"})
                    if r.reason == "mobility_room"
                    else r
                    for r in s.removed
                ],
            }
        )
        for s in plan.sessions
    ]
    return plan.model_copy(update={"sessions": sessions, "mobility_sessions": []})


def check_mobility(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """0.6.0 (§19): mobility items are gentle catalogue `mobility` exercises that pass the
    §10.1 filters; a session's mobility part is the last block, 3–4 holds, 5–8 min, with a
    hamstring or lower-back item; a rest-day session is on a non-training day, 5–7 items with
    the dynamic openers first, within ±1 min of its length."""
    out: list[Violation] = []
    mob = ctx.rules.mobility
    dose = dose_for(ctx, "mobility", "mobility")
    training = {s.date for s in plan.sessions}

    def item_checks(order: int, it) -> None:
        ex = ctx.exercise(it.exercise_id)
        if ex is None or ex.pattern != "mobility" or ex.mobility is None:
            out.append(Violation("mobility", order, it.slot_id,
                                 f"{it.exercise_id!r} is not a mobility exercise"))  # fmt: skip
            return
        if (it.role, it.pattern, it.slot_pattern, it.dosing_profile) != (
            "mobility",
            "mobility",
            "mobility",
            "mobility",
        ):
            out.append(Violation("mobility", order, it.slot_id, "not a mobility item"))
        why = exclusion(ex, "mobility", ctx, dose)
        if why is not None:
            out.append(Violation("mobility", order, it.slot_id,
                                 f"{ex.id} fails the §10.1 filter {why!r}"))  # fmt: skip
        if it.sets not in dose.sets if dose else False:
            out.append(Violation("mobility", order, it.slot_id, f"{it.sets} rounds"))

    for s in plan.sessions:
        part = [it for it in s.items if it.block == "mobility"]
        if not part:
            continue
        for it in part:
            item_checks(s.order, it)
        others = [it.order for it in s.items if it.block != "mobility"]
        if others and min(it.order for it in part) < max(others):
            out.append(Violation("mobility", s.order, None, "the mobility part comes last"))
        cfg = mob.session_part
        seconds = sum(item_seconds(it, ctx.exercise(it.exercise_id), ctx.rules) for it in part)
        # 0.6.1: a short part (2–3 holds, 2–4 min) when the full one couldn't fit
        short = (
            cfg.short is not None and len(part) in cfg.short.items and seconds in cfg.short.duration
        )
        if len(part) not in cfg.items and not short:
            out.append(Violation("mobility", s.order, None, f"{len(part)} mobility items"))
        if seconds not in cfg.duration and not short:
            out.append(Violation("mobility", s.order, None,
                                 f"mobility part {seconds / 60:.1f} min"))  # fmt: skip
        kinds = {(ex.mobility.kind if (ex := ctx.exercise(it.exercise_id)) and ex.mobility
                  else None) for it in part}  # fmt: skip
        if kinds != {cfg.kind}:
            out.append(Violation("mobility", s.order, None, "the mobility part is holds only"))
        areas = {a for it in part if (ex := ctx.exercise(it.exercise_id)) and ex.mobility
                 for a in ex.mobility.areas}  # fmt: skip
        if not areas & set(cfg.first_areas):
            out.append(Violation("mobility", s.order, None, "no hamstring or lower-back item"))
    days: set = set()
    rd = mob.rest_day
    for s in plan.mobility_sessions:
        if s.template not in rd.templates:
            out.append(Violation("mobility", s.order, None, f"unknown template {s.template!r}"))
        if s.date in training or s.date in days:
            out.append(Violation("mobility", s.order, None, "a rest-day session on a busy day"))
        days.add(s.date)
        if len(s.items) not in rd.items:
            out.append(Violation("mobility", s.order, None, f"{len(s.items)} items"))
        kinds = [
            ex.mobility.kind
            for it in s.items
            if (ex := ctx.exercise(it.exercise_id)) is not None and ex.mobility is not None
        ]
        openers = len(kinds) - len(kinds[next((i for i, k in enumerate(kinds) if k == "hold"),
                                              len(kinds)):])  # fmt: skip
        if openers not in rd.openers or "dynamic" in kinds[openers:]:
            out.append(Violation("mobility", s.order, None, "1–2 dynamic openers, then holds"))
        for it in s.items:
            if it.block != "mobility":
                out.append(Violation("mobility", s.order, it.slot_id, "not a mobility item"))
            item_checks(s.order, it)
        seconds = sum(item_seconds(it, ctx.exercise(it.exercise_id), ctx.rules) for it in s.items)
        if s.length_min is not None and abs(seconds - s.length_min * 60) > rd.fit_tolerance_sec:
            text = f"{seconds / 60:.1f} min for a {s.length_min}-min session"
            out.append(Violation("mobility", s.order, None, text))
    return out


def validate_plan(plan: PlanDraft, rules: RuleSet, catalogue: Catalogue) -> list[Violation]:
    ctx = context_for(plan, rules, catalogue)
    strength = strength_view(plan)  # 0.6.0: mobility is checked on its own
    out: list[Violation] = []
    for check in CHECKS:
        out += check(plan if check is check_session_time else strength, ctx)
    if strength is not plan:
        out += check_mobility(plan, ctx)
    return out
