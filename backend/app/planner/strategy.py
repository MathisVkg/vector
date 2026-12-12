"""Plan strategy (strategist mode; TASK-014: built from a goal profile, rules §17–§18).

The user picks a goal (goals.yaml); the form is the single truth. `strategy_for_goal` turns the
goal profile and the form into a `PlanStrategy`:

- the goal decides the mode, its presets, required patterns (in the week and in every session),
  favoured / excluded / limited exercises, the finisher, the other sport and, for ramp goals,
  the ramp weeks;
- the form gives the sessions, minutes, training days, the other sport's days, at most one extra
  focus (added after the goal's presets, within the cap) and the user's prefer / avoid lists;
- `clamp` fits it to the rules: training days off the other-sport days, the compatibility table,
  preset conflicts and the cap, required patterns the setup can't do, unknown or ineligible ids.
  Every change is a note (a translation key with parameters, shown on the plan page).

The RulePlanner then builds every week from the strategy. `default_strategy(form)` is the plan
of the form alone (no goal: old blocks of the removed assistant planner).
"""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import combinations
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from app.planner.base import InvalidRequest, check_days, default_days, split_order
from app.planner.mobility import MobilitySettings
from app.plans.schema import WEEKDAYS, Weekday
from app.rules.models import Goal, GoalMode, RuleSet
from app.validator.emphasis import active_presets, dropped_presets

StrategyMode = Literal["general_fitness", "climbing_complement"]
Activity = Literal[
    "none", "climbing", "running", "cycling", "team_sport", "racket_sport", "other"
]  # fmt: skip
FinisherChoice = Literal["auto", "always", "never"]
# emphasis.yaml preset names (a test checks they match the rules)
PresetName = Literal[
    "pull_priority",
    "push_priority",
    "single_leg_priority",
    "posterior_chain",
    "running_support",
    "shoulder_health",
    "core_priority",
    "conditioning",
    "lateral_power",  # 0.5.0
    "rotation_core",
    "leg_endurance",
    "arms_and_delts",
]
PatternName = Literal[
    "squat", "hinge", "lunge", "h_push", "v_push", "h_pull", "v_pull", "core_ext", "core_rot",
    "shoulder", "calves",
]  # fmt: skip

MAX_IDS = 3  # the user's prefer / avoid lists
FORM_FIELDS = ("mode", "sessions_per_week", "max_session_min", "days", "finisher")


def _old_mode(value: object) -> object:
    """TASK-013: `strength` was dropped from the modes (it planned as general fitness)."""
    return "general_fitness" if value == "strength" else value


# --- notes (translation keys, TASK-014 G) ----------------------------------------------------


class Note(BaseModel):
    """A note on the plan page: `strategy.note.<key>` with parameters (ids, names, days)."""

    model_config = ConfigDict(extra="forbid")

    key: str
    params: dict[str, str] = {}


def _old_notes(value: object) -> object:
    """Strategies before TASK-014 stored English sentences."""
    if isinstance(value, list):
        return [{"key": "text", "params": {"text": v}} if isinstance(v, str) else v for v in value]
    return value


def note(key: str, **params: str) -> Note:
    return Note(key=key, params=params)


# --- the strategy -----------------------------------------------------------------------------


class ExternalActivity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Activity = "none"
    days: list[Weekday] = []


class Favour(BaseModel):
    """A favoured exercise of the goal (goals.yaml): `ladder` plans it on the user's rung."""

    model_config = ConfigDict(extra="forbid")

    id: str
    level: Literal["strong", "normal"] = "normal"
    ladder: bool = False
    gate: bool = False  # the target (and harder) only once §8 progression reaches it


class Limit(BaseModel):
    """At most `max_per_week` items of these ids in the week (a goal's `limited`)."""

    model_config = ConfigDict(extra="forbid")

    ids: list[str]
    max_per_week: int
    group: str | None = None


class RampWeek(BaseModel):
    """A week of the goal's ramp (goals.yaml `ramp`): replaces the §9 break rule."""

    model_config = ConfigDict(extra="forbid")

    sets_factor: float | None = None
    rir_delta: int = 0
    finisher: FinisherChoice | None = None


class PlanStrategy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal_id: str | None = None  # TASK-014; None: a strategy of TASK-012 / 013 or the form only
    mode: Annotated[StrategyMode, BeforeValidator(_old_mode)]
    sessions_per_week: int
    max_session_min: int
    days: list[Weekday]
    external_activity: ExternalActivity = ExternalActivity()
    emphasis: list[str] = []  # the goal's presets, then the extra focus
    extra_focus: str | None = None
    goal_rules: list[str] = []  # 0.4.1: internal presets of the goal (grip, core, legs)
    required_patterns: list[str] = []
    required_every_session: list[str] = []
    prefer_exercises: list[str] = []
    avoid_exercises: list[str] = []
    favoured: list[Favour] = []
    excluded_exercises: list[str] = []
    limits: list[Limit] = []
    difficulty_offset: int = 0
    finisher: FinisherChoice = "auto"
    ramp: list[RampWeek] = []
    # 0.5.0: the goal's dosing (dosing.yaml variants); left out of the JSON when None
    dosing_variant: str | None = Field(default=None, exclude_if=lambda v: v is None)
    # 0.5.1: the days are spaced as this many sessions (a started week, TASK-016; or 1 rest
    # day between gym sessions to keep off the day before the key sport day); None: normal
    spacing_sessions: int | None = Field(default=None, exclude_if=lambda v: v is None)
    # 0.6.0 (§19): the mobility add-on when it is on; left out of the JSON when off (None), so
    # plans without mobility are the 0.5.2 plans
    mobility: MobilitySettings | None = Field(default=None, exclude_if=lambda v: v is None)
    summary: str = ""
    notes: Annotated[list[Note], BeforeValidator(_old_notes)] = []
    fallback: bool = False
    # TASK-012 / 013 strategies (review card): kept so old blocks and plans still load
    sources: dict[str, str] = {}
    conflicts: list[dict[str, Any]] = []
    adjustments: list[dict[str, Any]] = []
    evidence: dict[str, str] = {}

    def goal_mode(self) -> GoalMode:
        if self.mode == "climbing_complement":
            return GoalMode.climbing_complement
        return GoalMode.general_fitness

    def line(self) -> dict[str, Any]:
        """The block page's strategy line (translated by the client)."""
        return {"goal": self.goal_id, "emphasis": list(self.emphasis),
                "required": list(self.required_patterns)}  # fmt: skip


@dataclass(frozen=True)
class FormValues:
    """What the Plan sheet shows (the request with the profile defaults applied). `given` lists
    the fields the user set for this request (the others come from the profile)."""

    goal_mode: str
    sessions_per_week: int
    max_session_min: int
    days: tuple[str, ...]
    finisher: str  # profile: auto / always / off
    given: frozenset[str] = frozenset()
    goal_id: str | None = None
    other_sport_days: tuple[str, ...] = ()
    extra_focus: str | None = None
    prefer: tuple[str, ...] = ()
    avoid: tuple[str, ...] = ()
    spacing_sessions: int | None = None  # TASK-016: a started week (see `check_days`)
    mobility: MobilitySettings | None = None  # 0.6.0: the mobility settings (None: off)

    def value(self, name: str) -> Any:
        return {
            "mode": self.goal_mode,
            "sessions_per_week": self.sessions_per_week,
            "max_session_min": self.max_session_min,
            "days": list(self.days),
            "finisher": profile_to_choice(self.finisher),
        }[name]


def mobility_on(m: MobilitySettings | None) -> MobilitySettings | None:
    """0.6.0: the strategy keeps the mobility settings only when mobility is on."""
    return m if m is not None and m.enabled else None


def profile_to_choice(profile_finisher: str) -> FinisherChoice:
    return {"off": "never", "always": "always"}.get(profile_finisher, "auto")  # type: ignore[return-value]


def default_strategy(form: FormValues, notes: list[Note] | None = None) -> PlanStrategy:
    """The form only: no goal, no emphasis, no preferences."""
    climbing = form.goal_mode == GoalMode.climbing_complement.value
    return PlanStrategy(
        mode=form.goal_mode,  # type: ignore[arg-type]
        sessions_per_week=form.sessions_per_week,
        max_session_min=form.max_session_min,
        days=list(form.days),  # type: ignore[arg-type]
        external_activity=ExternalActivity(type="climbing" if climbing else "none"),
        finisher=profile_to_choice(form.finisher),
        notes=list(notes or []),
        mobility=mobility_on(form.mobility),
    )


# --- building from a goal ---------------------------------------------------------------------


@dataclass
class Checks:
    """What `clamp` needs from the app: the rules, which exercise ids exist and are eligible
    for this user, their names, and which patterns have an eligible exercise."""

    rules: RuleSet
    known: Callable[[str], bool]
    eligible: Callable[[str], bool]
    pattern_ok: Callable[[str], bool]
    name: Callable[[str], str] = lambda i: i
    notes: list[str] = field(default_factory=list)
    level: str | None = None  # 0.5.1: the user's level (goal rules with `levels`)


def goal_of(rules: RuleSet, goal_id: str | None) -> Goal:
    """The goal profile (unknown or missing: the default goal)."""
    return rules.goals.get(goal_id) or rules.goals.get(rules.goals.default_goal)  # type: ignore[return-value]


def goal_presets(rules: RuleSet, strategy: PlanStrategy | dict | None) -> list[str]:
    """The presets the strategy's goal brings (relaxation never drops them)."""
    goal_id = (
        strategy.get("goal_id")
        if isinstance(strategy, dict)
        else getattr(strategy, "goal_id", None)
    )
    goal = rules.goals.get(goal_id) if goal_id else None
    return list(goal.presets) if goal else []


def strategy_for_goal(form: FormValues, checks: Checks) -> PlanStrategy:
    """The goal profile + the form → the strategy (clamped)."""
    rules = checks.rules
    goal = goal_of(rules, form.goal_id)
    notes: list[Note] = []
    emphasis = list(goal.presets)
    extra = form.extra_focus or None
    if extra and extra not in emphasis:
        if len(emphasis) >= rules.emphasis.max_presets:
            notes.append(note("extra_focus_full", preset=extra))
        else:
            emphasis.append(extra)
    sport = goal.other_sport
    activity = ExternalActivity(
        type=sport.type,
        days=list(form.other_sport_days) if sport.ask_days else [],  # type: ignore[arg-type]
    )
    groups = rules.goals.groups
    excluded = sorted(set(goal.excluded.ids) | rules.goals.group_ids(goal.excluded.groups))
    limits = [
        Limit(ids=sorted(set(lim.ids) | set(groups.get(lim.group or "", ()))),
              max_per_week=lim.max_per_week, group=lim.group)
        for lim in goal.limited
    ]  # fmt: skip
    favoured = [Favour(id=f.id, level=f.level, ladder=f.ladder, gate=f.gate) for f in goal.favoured
                if checks.known(f.id) and (f.ladder or checks.eligible(f.id))]  # fmt: skip
    finisher = goal.finisher if goal.finisher != "auto" else profile_to_choice(form.finisher)
    strategy = PlanStrategy(
        goal_id=goal.id,
        mode=goal.mode.value,  # type: ignore[arg-type]
        sessions_per_week=form.sessions_per_week,
        max_session_min=form.max_session_min,
        days=list(form.days),  # type: ignore[arg-type]
        external_activity=activity,
        emphasis=emphasis,
        extra_focus=extra,
        required_patterns=[p.value for p in goal.required_patterns],
        required_every_session=[p.value for p in goal.required_every_session],
        prefer_exercises=list(form.prefer),
        avoid_exercises=list(form.avoid),
        favoured=favoured,
        excluded_exercises=excluded,
        limits=limits,
        difficulty_offset=goal.difficulty_offset,
        dosing_variant=goal.dosing_variant,
        finisher=finisher,  # type: ignore[arg-type]
        ramp=[
            RampWeek(sets_factor=w.sets_factor, rir_delta=w.rir_delta or 0, finisher=w.finisher)
            for w in goal.block
        ]
        if goal.ramp
        else [],  # fmt: skip
        notes=notes,
        mobility=mobility_on(form.mobility),
    )
    s = clamp(strategy, form, checks)
    s.goal_rules = goal_rules_for(rules, goal, s.sessions_per_week, s.max_session_min, checks.level)
    return s


def goal_rules_for(
    rules: RuleSet,
    goal,
    sessions_per_week: int,
    minutes: int | None = None,
    level: str | None = None,
) -> list[str]:
    """0.4.1: the goal's internal presets: its `rules`, plus at 2 sessions a week its
    `two_session_rules` (default: the file's, e.g. a core item every session). 0.5.1: a rule
    with `min_sessions` / `min_session_min` only from that many sessions / minutes, with
    `levels` only for those levels."""
    two = goal.two_session_rules
    if two is None:
        two = rules.goals.two_session_rules
    names = [*goal.rules, *(two if sessions_per_week == 2 else ())]
    known = rules.emphasis.presets

    def fits(p) -> bool:
        return (
            (p.min_sessions is None or sessions_per_week >= p.min_sessions)
            and (p.min_session_min is None or minutes is None or minutes >= p.min_session_min)
            and (not p.levels or level is None or level in {lv.value for lv in p.levels})
        )

    return [n for n in dict.fromkeys(names) if n in known and known[n].internal and fits(known[n])]


def clamp(strategy: PlanStrategy, form: FormValues, checks: Checks) -> PlanStrategy:
    """Fit the strategy to the rules; every change is a note."""
    rules = checks.rules
    s = strategy.model_copy(deep=True)
    notes = list(s.notes)

    def add(n: Note) -> None:
        if n not in notes:
            notes.append(n)

    inputs = rules.rule_set.inputs
    lo, hi = inputs.sessions_per_week.min, inputs.sessions_per_week.max
    spw = min(max(s.sessions_per_week, lo), hi)
    if spw != s.sessions_per_week:
        add(note("range", field="sessions_per_week", value=str(s.sessions_per_week),
                 min=str(lo), max=str(hi)))  # fmt: skip
    goal = rules.goals.get(s.goal_id) if s.goal_id else None
    if goal is not None and goal.max_sessions is not None and spw > goal.max_sessions:
        # 0.7.0 (TASK-022): back after a break builds up first (up to 3 sessions)
        add(note("goal_max_sessions", value=str(spw), max=str(goal.max_sessions)))
        spw = goal.max_sessions
    s.sessions_per_week = spw
    lo, hi = inputs.max_session_min.min, inputs.max_session_min.max
    minutes = min(max(s.max_session_min, lo), hi)
    if minutes != s.max_session_min:
        add(note("range", field="max_session_min", value=str(s.max_session_min),
                 min=str(lo), max=str(hi)))  # fmt: skip
    minutes = _fit_length(rules, goal, spw, minutes, add)
    s.max_session_min = minutes
    # other sport: days in week order; climbing complement needs climbing (§17)
    act = s.external_activity
    act.days = sorted(set(act.days), key=WEEKDAYS.index) if act.type != "none" else []
    if s.mode == "climbing_complement" and act.type == "none":
        act.type = "climbing"  # the mode says the user climbs; no days known
    if s.mode == "climbing_complement" and act.type != "climbing":
        s.mode = "general_fitness"
    # training days: not on other-sport days, fitting the sessions and the spacing rules
    asked = list(s.days)
    days, why, spacing = _fit_days(rules, spw, asked, set(act.days), form, act.type)
    s.spacing_sessions = spacing
    if days != sorted(asked, key=lambda d: WEEKDAYS.index(d) if d in WEEKDAYS else 9):
        add(note(why, days=",".join(days), asked=",".join(asked)))
    s.days = days  # type: ignore[assignment]
    # compatibility (emphasis.yaml): parts that can't work in this mode are dropped
    mode = s.goal_mode()
    for c in rules.emphasis.compatibility:
        if not c.applies(mode, s.emphasis):
            continue
        for p in [p for p in s.emphasis if p in c.drop_presets]:
            add(note("preset_incompatible", preset=p, mode=mode.value))
        s.emphasis = [p for p in s.emphasis if p not in c.drop_presets]
        drop = {p.value for p in c.drop_required}
        for p in [p for p in s.required_patterns if p in drop]:
            add(note("required_incompatible", pattern=p, mode=mode.value))
        s.required_patterns = [p for p in s.required_patterns if p not in drop]
    # presets: known, conflicts dropped (the goal's first), at most max_presets
    for p in s.emphasis:
        if p not in rules.emphasis.presets:
            add(note("preset_unknown", preset=p))
    known = [p for p in s.emphasis if p in rules.emphasis.presets]
    for p in dropped_presets(rules, known):
        add(note("preset_conflict", preset=p))
    s.emphasis = [n for n, _ in active_presets(rules, known)]
    if s.extra_focus and s.extra_focus not in s.emphasis:
        s.extra_focus = None
    # required patterns: known and possible with the equipment
    for name in ("required_patterns", "required_every_session"):
        req: list[str] = []
        for p in getattr(s, name):
            if p == "conditioning" or p in req:
                continue
            if not checks.pattern_ok(p):
                add(note("required_no_equipment", pattern=p))
                continue
            req.append(p)
        setattr(s, name, req)
    # the user's exercise ids: unknown or ineligible are dropped; avoid wins over prefer
    for name in ("avoid_exercises", "prefer_exercises"):
        ids = _ids(list(getattr(s, name)), checks, name.split("_")[0], add)
        if name == "prefer_exercises":
            ids = [i for i in ids if i not in s.avoid_exercises]
        setattr(s, name, ids)
    s.favoured = [f for f in s.favoured if f.id not in s.avoid_exercises]
    s.notes = notes
    return s


def length_limits(rules: RuleSet, goal, sessions: int) -> tuple[int | None, int]:
    """0.7.1 (TASK-022b): (the goal's minimum at this session count or None, the longest session
    at this session count): 4 sessions at most 60 min; get_stronger / build_muscle at 4
    sessions at least 45 min."""
    least = goal.min_session_min_by_sessions.get(sessions) if goal is not None else None
    return least, rules.rule_set.inputs.max_minutes(sessions)


def _fit_length(rules: RuleSet, goal, sessions: int, minutes: int, add) -> int:
    """Clamp the session length to `length_limits`, with a note for each change."""
    least, top = length_limits(rules, goal, sessions)
    if minutes > top:
        add(note("sessions_max_minutes", value=str(minutes), max=str(top), sessions=str(sessions)))
        minutes = top
    if least is not None and minutes < least:
        add(note("goal_min_minutes", value=str(minutes), min=str(least), sessions=str(sessions)))
        minutes = least
    return minutes


def _fit_days(
    rules: RuleSet,
    spw: int,
    asked: list[str],
    sport: set[str],
    form: FormValues,
    sport_type: str | None = None,
) -> tuple[list[str], str, int | None]:
    """Training days off the other-sport days that fit the layout: the asked days with the
    sport days replaced (form days first), else the form's days, else any valid days.
    0.5.1 (recovery.yaml sport_day_light): with a key sport day (the match, the long run),
    see `_fit_light_days`. Returns (days, note, spacing_sessions)."""
    light = rules.recovery.sport_day_light
    if light is not None and light.applies(sport_type) and sport and form.spacing_sessions is None:
        found = _fit_light_days(rules, spw, asked, sport, form, light)
        if found is not None:
            return found
    days, why = _fit_days_plain(rules, spw, asked, sport, form)
    return days, why, form.spacing_sessions


def _fit_light_days(rules, spw, asked, sport, form, light):
    """0.5.1: the asked days win when they avoid the sport days (normal spacing, or 1 rest day
    between gym sessions when they also avoid the day before the key sport day); else the days
    with the fewest sessions the day before the key day, normal spacing before relaxed, then
    the most asked / form days."""
    last = max(sport, key=WEEKDAYS.index)
    before = {WEEKDAYS[(WEEKDAYS.index(last) - k) % 7] for k in range(1, light.days_before + 1)}
    relaxed = next((n for n, lay in sorted(rules.templates.weekly_layouts.items())
                    if lay.min_rest_days_between <= light.relaxed_min_rest_days), None)  # fmt: skip

    def valid(days, spacing) -> list[str] | None:
        try:
            return list(check_days(rules, spw, tuple(days), spacing))
        except InvalidRequest:
            return None

    def wraps(days, spacing) -> bool:  # the gap from the last day to next week's first one
        lay = rules.templates.weekly_layouts.get(spacing or spw)
        idx = sorted(WEEKDAYS.index(d) for d in days)
        if lay is None or len(idx) < 2:
            return True
        order = split_order(lay, len(idx))  # 0.7.0: Lower 2 then Upper 1 may be Sun / Mon
        region = rules.templates.region_of
        return idx[0] + 7 - idx[-1] > lay.rest_days(region(order[-1]), region(order[0]))

    clean = [d for d in dict.fromkeys(asked) if d in WEEKDAYS]
    if not sport & set(clean):
        if ok := valid(clean, None):
            return ok, "days_fit", None
        if relaxed is not None and not before & set(clean) and (ok := valid(clean, relaxed)):
            return ok, "days_fit", relaxed
    best = None
    free = [d for d in WEEKDAYS if d not in sport]
    for combo in combinations(free, spw):
        for spacing in (None, relaxed) if relaxed is not None else (None,):
            ok = valid(combo, spacing)
            if ok is None or not wraps(ok, spacing):
                continue
            key = (len(before & set(ok)), spacing is not None, -len(set(ok) & set(asked)),
                   -len(set(ok) & set(form.days)), [WEEKDAYS.index(d) for d in ok])  # fmt: skip
            if best is None or key < best[0]:
                best = (key, ok, spacing)
            break  # normal spacing found: no need to relax
    if best is None:
        return None
    why = "days_overlap" if sport & set(asked) else "days_fit"
    return best[1], why, best[2]


def _fit_days_plain(
    rules: RuleSet, spw: int, asked: list[str], sport: set[str], form: FormValues
) -> tuple[list[str], str]:
    def valid(days) -> list[str] | None:
        try:
            return list(check_days(rules, spw, tuple(days), form.spacing_sessions))
        except InvalidRequest:
            return None

    if not sport & set(asked) and (ok := valid(asked)):
        return ok, "days_fit"
    why = "days_overlap" if sport & set(asked) else "days_fit"
    pool_order = [*form.days, *WEEKDAYS]
    pool = [d for d in dict.fromkeys(pool_order) if d not in sport]
    keep = [d for d in dict.fromkeys(asked) if d not in sport and d in WEEKDAYS][:spw]
    for base in (keep, [d for d in form.days if d not in sport][:spw], []):
        rest = [d for d in pool if d not in base]
        for extra in combinations(rest, max(0, spw - len(base))):
            if ok := valid([*base, *extra]):
                return ok, why
    for days in (list(form.days), list(default_days(rules, spw))):  # sport days can't be avoided
        if ok := valid(days):
            return ok, why
    return list(default_days(rules, spw)), why


def _ids(ids: list[str], checks: Checks, what: str, add) -> list[str]:
    out: list[str] = []
    for i in ids:
        if i in out:
            continue
        if not checks.known(i):
            add(note("exercise_unknown", exercise=i, list=what))
        elif not checks.eligible(i):
            add(note("exercise_ineligible", exercise=checks.name(i), list=what))
        else:
            out.append(i)
    return out[:MAX_IDS]


def strategy_options(strategy: PlanStrategy) -> dict[str, Any]:
    """Request options (GenerateOptions fields) planned with."""
    return {
        "goal_mode": strategy.goal_mode().value,
        "sessions_per_week": strategy.sessions_per_week,
        "max_session_min": strategy.max_session_min,
        "days": list(strategy.days),
        "spacing_sessions": strategy.spacing_sessions,  # 0.5.1
    }


# --- relaxation (TASK-013 B2; TASK-014: never the goal's own) -----------------------------------


def relaxations(strategy: PlanStrategy, form: FormValues, rules: RuleSet | None = None):
    """The strategy, then ever simpler ones when a week can't be planned: (strategy, step).
    First what the user added (the extra focus, preferred exercises), then — only as a last
    resort, noted and never expected (the goal sweep checks it) — the goal's own parts."""
    s = strategy
    own = set(goal_presets(rules, strategy)) if rules is not None else set()
    if strategy.extra_focus and strategy.extra_focus in strategy.emphasis:
        p = strategy.extra_focus
        s = s.model_copy(deep=True, update={
            "emphasis": [x for x in s.emphasis if x != p],
            "extra_focus": None,
            "notes": [*s.notes, note("relax_preset", preset=p)],
        })  # fmt: skip
        yield s, f"extra:{p}"
    if strategy.prefer_exercises:
        s = s.model_copy(deep=True, update={
            "prefer_exercises": [],
            "notes": [*s.notes, note("relax_prefer")],
        })  # fmt: skip
        yield s, "prefer"
    # last resort: the goal's own parts (goal rules, TASK-013 order), then the form only.
    # 0.5.1: the 2-session rules (a core item every session) last, after the goal's own rules
    # (racket sports 2 x 30: the weekly wrist item goes before the core item)
    goal = rules.goals.get(strategy.goal_id) if rules is not None else None
    two = set()
    if goal is not None:
        two = set(goal.two_session_rules if goal.two_session_rules is not None
                  else rules.goals.two_session_rules)  # fmt: skip
    for r in sorted(reversed(list(s.goal_rules)), key=lambda x: x in two):
        s = s.model_copy(deep=True, update={
            "goal_rules": [x for x in s.goal_rules if x != r],
            "notes": [*s.notes, note("relax_goal_rule", rule=r)],
        })  # fmt: skip
        yield s, f"goal_rule:{r}"
    for p in reversed(list(s.required_patterns)):
        s = s.model_copy(deep=True, update={
            "required_patterns": [x for x in s.required_patterns if x != p],
            "notes": [*s.notes, note("relax_required", pattern=p)],
        })  # fmt: skip
        yield s, f"goal_required:{p}"
    for p in reversed(list(s.emphasis)):
        s = s.model_copy(deep=True, update={
            "emphasis": [x for x in s.emphasis if x != p],
            "notes": [*s.notes, note("relax_goal_preset" if p in own else "relax_preset",
                                     preset=p)],
        })  # fmt: skip
        yield s, f"goal_preset:{p}"
    base = default_strategy(form)
    yield (
        base.model_copy(
            update={"goal_id": strategy.goal_id, "notes": [*strategy.notes, note("relax_default")]}
        ),
        "default",
    )


# --- quotes (the goal suggestion, goal_suggest/2) -------------------------------------------

_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "_": " "})
_EDGE = " \t.,;:!?\"'()"
EVIDENCE_MAX = 60


def normalize(text: str) -> str:
    """Case, whitespace, curly quotes, underscores and Unicode forms ignored."""
    t = unicodedata.normalize("NFKC", text).translate(_QUOTES).lower()
    return re.sub(r"\s+", " ", t).strip()


def quote_ok(quote: str | None, goal: str, max_len: int = EVIDENCE_MAX) -> bool:
    """An exact quote from the goal text of at most `max_len` characters."""
    if not quote:
        return False
    q = normalize(quote).strip(_EDGE)
    return bool(q) and len(q) <= max_len and q in normalize(goal)
