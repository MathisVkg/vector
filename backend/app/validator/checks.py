"""Rules §12 [HARD] checks. Each check is a named function returning `Violation`s.

The validator only depends on the plan data (`app.plans.schema`), the rules and the catalogue,
never on a planner: it checks RulePlanner output, later LLMPlanner output, and edited plans.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from app.exercises.models import Catalogue
from app.plans.schema import WEEKDAYS, PlanDraft
from app.rules.models import GoalMode, Level, RuleSet, Stability
from app.validator.emphasis import plan_layout, unmet
from app.validator.rules_math import (
    LOADED,
    RuleContext,
    achievable_loads,
    allowed_reps,
    allowed_roles,
    dose_for,
    exclusion,
    linked,
    measure_fits,
    model_role_of,
    push_pull_sets,
    rir_range,
    session_seconds,
    sets_range,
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
    )


# 1 ---------------------------------------------------------------------------------------


def check_exercises(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """Every exercise exists, is curated and passes the §10.1 filters for its slot."""
    out = []
    chains = ctx.rules.selection.slot_fallbacks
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
            if it.pattern not in allowed:
                out.append(
                    Violation(
                        "exercise",
                        s.order,
                        it.slot_id,
                        f"pattern {it.pattern!r} can't fill a {it.slot_pattern!r} slot",
                    )
                )
            dose = dose_for(ctx, it.dosing_profile) if it.dosing_profile else None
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
    """TASK-011b: a role whose dose doesn't fit the exercise's measure (reps vs. seconds)."""
    role = model_role_of(it, ctx) or it.role
    options = [r for r in allowed_roles(ex, ctx) if r != role]
    use = " or ".join(f"`{r}`" for r in options[:3])
    return f"Role `{role}` can't be used for `{ex.id}` (measured in {ex.measure}); " + (
        f"use {use} or another exercise." if use else "use another exercise."
    )


# 2 ---------------------------------------------------------------------------------------

REMOVE_REASONS_FINISHER = {"finisher_off", "finisher_no_time", "time_budget_trim", "no_candidate"}


def check_slots_filled(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """Every template slot has an item, or its removal is logged with an allowed reason."""
    out = []
    layout = plan_layout(plan, ctx.rules, ctx.goal_mode)  # strategist plans (TASK-012)
    templates = layout.templates if layout else ctx.rules.templates.resolved(ctx.goal_mode)
    fill_code = ctx.rules.structure.llm_structure.time_fill.reason_code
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
            # the strategist's time fill may add accessories and a finisher (structure.yaml)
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
            elif r.reason == "time_budget_trim" and not removable(slot):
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
            elif r.reason not in ("time_budget_trim", "no_candidate", "emphasis_balance"):
                out.append(Violation("slot", s.order, slot.id, f"bad removal reason {r.reason!r}"))
    return out


def check_structure(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """Templates for the RulePlanner (check 2); `llm_structure` for plans without a template.
    Strategist plans (TASK-012): the templates with the strategy's preset changes, plus the
    strategy checks (required patterns, avoided exercises, emphasis minimums or warnings)."""
    if plan.planner == "rule":
        return check_slots_filled(plan, ctx)
    if plan.planner == "strategist":
        return check_slots_filled(plan, ctx) + check_strategy(plan, ctx)
    return check_llm_structure(plan, ctx)


def check_strategy(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    st = plan.inputs.strategy or {}
    out: list[Violation] = []
    patterns = {p for s in plan.sessions for it in s.items for p in (it.pattern, it.slot_pattern)}
    for p in st.get("required_patterns", []):
        if p not in patterns:
            out.append(Violation("strategy", None, None, f"required pattern {p} is missing"))
    avoid = set(st.get("avoid_exercises", []))
    for s in plan.sessions:
        for it in s.items:
            if it.exercise_id in avoid:
                out.append(
                    Violation("strategy", s.order, it.slot_id, f"{it.exercise_id} is avoided")
                )
    warned = {
        (w.params.get("preset"), w.params.get("rule"))
        for w in plan.warnings
        if w.code == "emphasis_unmet"
    }
    sessions = sorted(plan.sessions, key=lambda s: s.order)
    for preset, rule in unmet(
        sessions, ctx.rules, ctx.catalogue, ctx, st.get("emphasis", []), plan.inputs.finisher
    ):
        if (preset, rule) not in warned:
            out.append(
                Violation(
                    "strategy", None, None, f"emphasis {preset}.{rule} not met and no warning"
                )
            )
    return out


def check_llm_structure(plan: PlanDraft, ctx: RuleContext) -> list[Violation]:
    """structure.yaml `llm_structure` (§3.4): items per session, roles and their dosing
    profiles, repeats, weekly coverage, climbing push items."""
    s = ctx.rules.structure.llm_structure
    out: list[Violation] = []
    v = lambda session, slot, msg: out.append(Violation("structure", session, slot, msg))  # noqa: E731
    week_counts: dict[str, int] = {}
    for sess in plan.sessions:
        work = [it for it in sess.items if it.role != "finisher"]
        finishers = [it for it in sess.items if it.role == "finisher"]
        if len(work) not in s.work_items_per_session:
            v(
                sess.order,
                None,
                f"{len(work)} work items; a session needs "
                f"{s.work_items_per_session.min}-{s.work_items_per_session.max}",
            )
        if sum(it.role == "main" for it in work) < s.min_main_items_per_session:
            v(sess.order, None, f"needs at least {s.min_main_items_per_session} main item")
        if len(finishers) > s.max_finishers_per_session:
            v(
                sess.order,
                None,
                f"{len(finishers)} finishers; at most {s.max_finishers_per_session}",
            )
        seen: dict[str, int] = {}
        for it in sess.items:
            seen[it.exercise_id] = seen.get(it.exercise_id, 0) + 1
            if seen[it.exercise_id] == s.same_exercise.max_per_session + 1:
                v(sess.order, it.slot_id, f"{it.exercise_id} is used more than once in a session")
            week_counts[it.exercise_id] = week_counts.get(it.exercise_id, 0) + 1
            if not _role_allowed(it, ctx):
                v(
                    sess.order,
                    it.slot_id,
                    f"role {it.role!r} with dosing {it.dosing_profile!r} is not allowed "
                    f"for a {it.pattern} item",
                )
        by_pattern: dict[str, int] = {}
        for it in work:
            by_pattern[it.pattern] = by_pattern.get(it.pattern, 0) + 1
        for pattern, n in sorted(by_pattern.items()):
            if n > s.max_items_per_pattern_per_session:
                v(
                    sess.order,
                    None,
                    f"{n} {pattern} items; at most {s.max_items_per_pattern_per_session} "
                    "of one pattern per session",
                )
        if s.no_linked_variants_in_session:
            for i, a in enumerate(work):
                ea = ctx.exercise(a.exercise_id)
                for b in work[i + 1 :]:
                    eb = ctx.exercise(b.exercise_id)
                    if ea is not None and eb is not None and linked(ea, eb):
                        v(
                            sess.order,
                            b.slot_id,
                            f"{eb.id} is a variant of {ea.id} in the same session; "
                            "use a different exercise",
                        )
    if ctx.goal_mode is GoalMode.climbing_complement:
        push, pull = push_pull_sets(plan.sessions, ctx.rules)
        ratio = s.climbing_complement.min_push_to_pull_ratio
        if push < ratio * pull - 1e-9:
            v(
                None,
                None,
                f"climbing complement: {push} push sets < {pull} pull sets this week; "
                "add push work or reduce pull work",
            )
    for exercise_id, n in sorted(week_counts.items()):
        if n > s.same_exercise.max_per_week:
            v(
                None,
                None,
                f"{exercise_id} is used {n} times; at most {s.same_exercise.max_per_week}",
            )
    for group in s.weekly_coverage:
        patterns = {p.value for p in group.patterns}
        if group.use_fallbacks and not _any_eligible(patterns, ctx):
            chains = ctx.rules.selection.slot_fallbacks
            patterns |= {c for p in list(patterns) for c in chains.chain(p)}
        hit = any(
            it.pattern in patterns and (group.role == "any" or it.role == group.role)
            for sess in plan.sessions
            for it in sess.items
            if it.role != "finisher"
        )
        if not hit:
            what = "a main item" if group.role == "main" else "an item"
            v(None, None, f"the week needs {what} from {'/'.join(sorted(patterns))} ({group.id})")
    return out


def _role_allowed(it, ctx: RuleContext) -> bool:
    s = ctx.rules.structure.llm_structure
    for name, mapping in s.roles.items():
        if mapping.role.value != it.role:
            continue
        if s.dosing_for(ctx.goal_mode, name, it.pattern) == it.dosing_profile:
            return it.role != "finisher" or it.block == "finisher"
    return False


def _any_eligible(patterns: set[str], ctx: RuleContext) -> bool:
    """Some catalogue exercise of these patterns passes the §10.1 filters for this setup."""
    return any(
        exclusion(ex, ex.pattern, ctx) is None
        for ex in ctx.catalogue.exercises
        if ex.pattern in patterns
    )


def _time_budget_removable(ctx: RuleContext):
    steps = [
        s
        for s in ctx.rules.session.reduction_order
        if s.action == "remove" and ctx.goal_mode not in s.not_in_modes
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
    budget = ctx.max_session_min * 60
    for s in plan.sessions:
        seconds = session_seconds(s.items, ctx.catalogue, ctx.rules)
        if seconds > budget:
            out.append(
                Violation(
                    "time", s.order, None, f"{seconds / 60:.1f} min > {ctx.max_session_min} min"
                )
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
    """§7: no two sessions on consecutive days; at most sessions_per_week; dates in the week."""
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
    dates = sorted(s.date for s in plan.sessions)
    for s in plan.sessions:
        if not plan.week_start <= s.date <= week_end:
            out.append(Violation("spacing", s.order, None, f"{s.date} is outside the week"))
        if WEEKDAYS[s.date.weekday()] != s.weekday:
            out.append(Violation("spacing", s.order, None, f"{s.date} is not a {s.weekday}"))
    for a, b in zip(dates, dates[1:], strict=False):
        if (b - a).days < 2:
            out.append(Violation("spacing", None, None, f"sessions on {a} and {b} are too close"))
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
            dose = dose_for(ctx, it.dosing_profile) if it.dosing_profile else None
            if dose is None:
                v(f"no dose for profile {it.dosing_profile!r}")
                continue
            if it.role == "main" and it.sets < ctx.rules.session.main_min_sets:
                v(f"main slot with {it.sets} sets < {ctx.rules.session.main_min_sets}")
            allowed = sets_range(dose, it.role, plan.modifier, trims_of(it.reasons))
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
    check_structure,  # templates (rule) or llm_structure (other planners)
    check_session_time,
    check_volume,
    check_spacing,
    check_dose,
    check_loads,
    check_pain_flags,
    check_rules_version,
    check_support,
)


def validate_plan(plan: PlanDraft, rules: RuleSet, catalogue: Catalogue) -> list[Violation]:
    ctx = context_for(plan, rules, catalogue)
    out: list[Violation] = []
    for check in CHECKS:
        out += check(plan, ctx)
    return out
