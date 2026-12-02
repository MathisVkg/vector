"""Rule arithmetic shared by the validator and every planner.

The validator owns these helpers so that it never depends on a planner: a planner imports them
to build a plan, and the validator uses the same definitions to check it.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.exercises.models import Catalogue, Exercise
from app.plans.schema import Capabilities, PlanItem, PlanSession, VolumeLine, WeekModifier
from app.rules.models import Dose, GoalMode, Level, Range, RuleSet

LOADED = ("dumbbell_pair", "dumbbell_single", "kettlebell", "barbell")
MAIN_MIN_SETS_ROLE = "main"
# Each allows one set below the range: §4 time budget, §6 volume limit, §8.4 stall (one week).
TRIM_REASONS = ("time_budget_trim", "volume_limit", "stall_sets_reduced")


def trims_of(reasons) -> int:
    """How many kinds of set trims an item carries (each allows one set below the range)."""
    codes = {r.code for r in reasons}
    return sum(code in codes for code in TRIM_REASONS)


# --- context -------------------------------------------------------------------------------


@dataclass(frozen=True)
class RuleContext:
    """The inputs every check and every planner step needs."""

    rules: RuleSet
    catalogue: Catalogue
    goal_mode: GoalMode
    level: Level
    sessions_per_week: int
    max_session_min: int
    capabilities: Capabilities
    limitations: dict[str, str] = field(default_factory=dict)  # joint -> mild / severe
    pain_flagged: frozenset[str] = frozenset()

    def exercise(self, exercise_id: str) -> Exercise | None:
        return self.catalogue.get(exercise_id)


# --- loads --------------------------------------------------------------------------------


def achievable_loads(caps: Capabilities, load_type: str) -> list[float] | None:
    """Achievable loads for a load type; None for types without a load (bodyweight, none,
    machine: no machine inventory is modelled)."""
    return {
        "dumbbell_pair": caps.dumbbell_pair,
        "dumbbell_single": caps.dumbbell_single,
        "kettlebell": caps.kettlebell,
        "barbell": caps.barbell,
    }.get(load_type)


# --- §10.1 filters -------------------------------------------------------------------------


def exclusion(ex: Exercise, pattern: str, ctx: RuleContext, dose: Dose | None = None) -> str | None:
    """Why `ex` can't fill a slot of `pattern` (None = it passes every §10.1 filter).

    Reasons: status, pattern, equipment, load, difficulty, joint:<joint>, pain, measure.
    """
    if ex.status != "curated":
        return "status"
    if ex.pattern != pattern:
        return "pattern"
    caps = ctx.capabilities
    if not ex.doable_with(set(caps.equipment), caps.support):
        return "equipment"
    loads = achievable_loads(caps, ex.load)
    if ex.load in LOADED and not loads:
        return "load"  # e.g. a pair exercise with a single dumbbell handle
    if ex.difficulty > ctx.rules.selection.difficulty.cap_by_level[ctx.level]:
        return "difficulty"
    allowed = ctx.rules.selection.joint_stress.allowed_by_severity
    for joint, severity in sorted(ctx.limitations.items()):
        limit = next(v for k, v in allowed.items() if k.value == severity)
        if ex.joint_stress.get(joint, 0) > limit:
            return f"joint:{joint}"
    if ex.id in ctx.pain_flagged:
        return "pain"
    if dose is not None and not measure_fits(ex, dose):
        return "measure"
    return None


def measure_fits(ex: Exercise, dose: Dose) -> bool:
    """A seconds-measured exercise needs a dose with seconds (e.g. core), reps need reps."""
    return dose.seconds is not None if ex.measure == "seconds" else dose.reps is not None


# --- §5 dosing and §9 modifiers ------------------------------------------------------------


def dose_for(ctx: RuleContext, profile: str) -> Dose | None:
    return ctx.rules.dosing.lookup(ctx.goal_mode, profile, ctx.level)


def scale_sets(sets: int, factor: float, role: str) -> int:
    """Sets after a §9 volume factor, rounded half up, never below the role's floor."""
    floor = ctx_min_sets(role)
    return max(floor, int(sets * factor + 0.5))


def ctx_min_sets(role: str) -> int:
    return 2 if role == MAIN_MIN_SETS_ROLE else 1


def sets_range(dose: Dose, role: str, modifier: WeekModifier | None, trims: int = 0) -> Range:
    """Allowed sets for an item: the §5 range, scaled by the week modifier; one set less for
    each trim it carries (§4 time budget, §6 volume limit), never below 2 for mains."""
    factor = modifier.sets_factor if modifier else 1.0
    low = scale_sets(dose.sets.min, factor, role)
    high = scale_sets(dose.sets.max, factor, role)
    if trims:
        low = max(ctx_min_sets(role), low - trims)
    return Range(min=min(low, high), max=high)


def rir_range(dose: Dose, modifier: WeekModifier | None) -> Range:
    if modifier and modifier.rir_fixed is not None:
        return Range(min=modifier.rir_fixed, max=modifier.rir_fixed)
    delta = modifier.rir_delta if modifier else 0
    return Range(min=dose.rir.min + delta, max=dose.rir.max + delta)


# --- §8.2 load-cap ladder rungs --------------------------------------------------------------

EXTENDED_RUNGS = ("extended", "tempo")


def _rung(rules: RuleSet, rung_id: str):
    return next((r for r in rules.progression.load_cap_ladder.rungs if r.id == rung_id), None)


def extended_range(rules: RuleSet, base: Range) -> Range:
    """§8.2 rung 1: the extended rep range of a base range (8-12 -> 12-20)."""
    rung = _rung(rules, "extend_rep_range")
    return rung.extension.apply(base) if rung and rung.extension else base


def tempo_seconds(rules: RuleSet) -> tuple[int, int]:
    """§8.2 rung 2: (eccentric, pause) seconds added to every rep."""
    rung = _rung(rules, "tempo_or_pause")
    return (rung.tempo.eccentric, rung.tempo.pause) if rung and rung.tempo else (0, 0)


def allowed_reps(rules: RuleSet, dose: Dose, item: PlanItem) -> Range | None:
    """The rep range an item may prescribe: the dose's, or its extension on rungs 1–2."""
    if dose.reps is None:
        return None
    if item.progression is not None and item.progression.rung in EXTENDED_RUNGS:
        return extended_range(rules, dose.reps)
    return dose.reps


# --- §4 time ------------------------------------------------------------------------------


def item_seconds(item: PlanItem, ex: Exercise | None, rules: RuleSet) -> int:
    """`sets × (work + rest)`; work = reps × sec_per_rep (or seconds), × 2 when unilateral.
    Uses the top of the range, so the estimate is on the safe side."""
    if item.role == "finisher":
        return item.sets * ((item.seconds_max or 0) + item.rest_sec)
    sides = (
        2
        if ex is not None and ex.unilateral and rules.session.set_time.unilateral_counts_each_side
        else 1
    )
    if item.seconds_max is not None:
        work = item.seconds_max
    else:
        per_rep = (ex.sec_per_rep if ex and ex.sec_per_rep else None) or (
            rules.session.set_time.default_sec_per_rep
        )
        if item.progression is not None and item.progression.rung == "tempo":
            per_rep += sum(tempo_seconds(rules))  # slower lowering and a pause (§8.2)
        work = (item.reps_max or 0) * per_rep
    return item.sets * (work * sides + item.rest_sec)


def fixed_block_seconds(rules: RuleSet) -> int:
    """Warm-up and cool-down (fixed durations in session.yaml)."""
    total = 0
    for block in rules.session.blocks:
        if block.name.value in ("warmup", "cooldown") and block.duration != "computed":
            total += block.duration.max
    return total


def session_seconds(items: Iterable[PlanItem], catalogue: Catalogue, rules: RuleSet) -> int:
    return fixed_block_seconds(rules) + sum(
        item_seconds(i, catalogue.get(i.exercise_id), rules) for i in items
    )


# --- §6 volume ----------------------------------------------------------------------------


def weekly_volume(sessions: Iterable[PlanSession], ctx: RuleContext) -> dict[str, float]:
    """Sets per muscle: primary = 1, secondary = 0.5 (rules counting). The finisher is not
    counted (intervals, not hard sets); `cap_exempt_muscles` are left out."""
    counting = ctx.rules.volume.counting
    exempt = set(ctx.rules.volume.cap_exempt_muscles)
    out: dict[str, float] = defaultdict(float)
    for session in sessions:
        for item in session.items:
            ex = ctx.exercise(item.exercise_id)
            if ex is None or item.role == "finisher":
                continue
            for m in ex.muscles.primary:
                if m not in exempt:
                    out[m] += item.sets * counting.primary
            for m in ex.muscles.secondary:
                if m not in exempt:
                    out[m] += item.sets * counting.secondary
    return dict(out)


def volume_maximum(ctx: RuleContext, muscle: str) -> float:
    """§6 maximum for the level, or the lower mode cap (e.g. climbing lats / biceps)."""
    maximum: float = ctx.rules.volume.levels[ctx.level].maximum
    for cap in ctx.rules.volume.mode_caps.get(ctx.goal_mode, ()):
        if muscle in cap.muscles:
            maximum = min(maximum, cap.max_sets)
    return maximum


def volume_lines(sessions: Iterable[PlanSession], ctx: RuleContext) -> dict[str, VolumeLine]:
    """The plan's volume summary: sets per muscle against the §6 minimum / target / maximum."""
    level = ctx.rules.volume.levels[ctx.level]
    volume = weekly_volume(sessions, ctx)
    return {
        muscle: VolumeLine(
            sets=round(volume[muscle], 1),
            minimum=level.minimum,
            target_min=level.target.min,
            target_max=level.target.max,
            maximum=int(volume_maximum(ctx, muscle)),
        )
        for muscle in sorted(volume)
    }


# --- 0.2.1 structure helpers (LLMPlanner plans, TASK-011b) ---------------------------------


def linked(a: Exercise, b: Exercise) -> bool:
    """Substitutes of each other, or adjacent rungs of one ladder (easier / harder)."""
    if a.id == b.id:
        return False
    return (
        b.id in a.substitutes
        or a.id in b.substitutes
        or a.harder == b.id
        or a.easier == b.id
        or b.harder == a.id
        or b.easier == a.id
    )


def push_pull_sets(sessions, rules: RuleSet) -> tuple[int, int]:
    """Weekly hard sets of push and pull work items (climbing complement, §3.4)."""
    c = rules.structure.llm_structure.climbing_complement
    push = {p.value for p in c.push_patterns}
    pull = {p.value for p in c.pull_patterns}
    items = [it for s in sessions for it in s.items if it.role != "finisher"]
    return (
        sum(it.sets for it in items if it.pattern in push),
        sum(it.sets for it in items if it.pattern in pull),
    )


def model_role_of(item: PlanItem, ctx: "RuleContext") -> str | None:
    """The §3.4 model role (main, secondary, accessory, shoulder, core, finisher) of an item."""
    s = ctx.rules.structure.llm_structure
    for name, mapping in s.roles.items():
        if mapping.role.value != item.role:
            continue
        if s.dosing_for(ctx.goal_mode, name, item.pattern) == item.dosing_profile:
            return name
    return None


def allowed_roles(ex: Exercise, ctx: "RuleContext", finisher: bool = True) -> list[str]:
    """Model roles an exercise can take: its measure fits the role's dose (reps vs. seconds)
    and it passes every §10.1 filter; `finisher` for conditioning exercises."""
    s = ctx.rules.structure.llm_structure
    out = []
    for name, mapping in s.roles.items():
        if mapping.dosing is None:
            if finisher and ex.pattern == "conditioning" and exclusion(ex, ex.pattern, ctx) is None:
                out.append(name)
            continue
        profile = s.dosing_for(ctx.goal_mode, name, ex.pattern)
        dose = dose_for(ctx, profile) if profile else None
        if dose is not None and exclusion(ex, ex.pattern, ctx, dose) is None:
            out.append(name)
    return out
