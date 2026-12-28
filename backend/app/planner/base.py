"""Planner interface (architecture §2): every planner turns a `PlanContext` into a `PlanDraft`.

`RulePlanner` is deterministic and needs no LLM. A later `LLMPlanner` implements the same
protocol; whatever produces the draft, the validator checks it before it is stored.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Protocol

from app.exercises.models import Catalogue
from app.plans.schema import WEEKDAYS, Capabilities, PlanDraft, PlanItem, Weekday, WeekModifier
from app.rules.models import GoalMode, Level, RuleSet


class PlanRejected(Exception):
    """The request can't produce a valid plan (e.g. the time budget is too short). Clean
    rejection with a message key for the user, never a half-valid plan."""

    def __init__(self, code: str, message_key: str, params: dict[str, str] | None = None):
        self.code = code
        self.message_key = message_key
        self.params = params or {}
        super().__init__(f"{code}: {message_key} {self.params}")


class InvalidRequest(ValueError):
    """Bad request options (e.g. days that break the spacing rules)."""

    def __init__(self, field: str, message: str):
        self.field = field
        self.message = message
        super().__init__(f"{field}: {message}")


@dataclass(frozen=True)
class PlanRequest:
    """Request options with the profile defaults already applied (see `resolve_request`)."""

    week_start: date
    goal_mode: GoalMode
    sessions_per_week: int
    max_session_min: int
    days: tuple[Weekday, ...]
    days_since_last_session: int | None  # None = unknown
    skip_break_rule: bool = False  # admin test toggle (TASK-012): no §9 break modifier
    # TASK-016 (§9): where `days_since_last_session` came from: "logs" (completed sessions,
    # they win), "entered" (the Plan sheet), "unknown"; None: not recorded (tests, old code)
    days_since_source: str | None = None
    # TASK-016: a started week keeps the spacing of the week asked for (Mon/Wed/Fri planned
    # from Wednesday is Wed/Fri, spaced as 3 sessions); None: spaced for `sessions_per_week`
    spacing_sessions: int | None = None


@dataclass(frozen=True)
class ProfileInputs:
    level: Level
    finisher: str  # auto / always / off


@dataclass(frozen=True)
class PreviousPlan:
    """What the planner uses from an earlier active plan (the only history before set logs)."""

    week_start: date
    layout_week: int
    modifier: WeekModifier | None
    slots: dict[str, str]  # slot id -> exercise id (first session using the slot)
    exercises: frozenset[str]
    last_session_date: date
    goal_id: str | None = None  # 0.4.0: the goal the week was planned for (strategist plans)
    # 0.5.2: slots whose exercise the user swapped (kept for the rest of the block)
    swapped: frozenset[str] = frozenset()
    # 0.6.0 (§19): last week's mobility items (session parts and rest-day sessions)
    mobility: tuple = ()
    # 0.8.0 (TASK-026): slot id -> plan item (the deload keeps them, a new block rotates some),
    # the block the week belongs to and the setup it was planned with
    items: dict[str, PlanItem] = field(default_factory=dict)
    block_id: int | None = None
    week_index: int | None = None
    setup_id: int | None = None

    @property
    def is_deload(self) -> bool:
        return self.modifier is not None and self.modifier.kind == "deload_week"


@dataclass(frozen=True)
class LoggedSet:
    reps: int | None
    seconds: int | None
    load_kg: float | None
    rir: int | None  # 0..3 (3 = "3+"); None = not logged


@dataclass(frozen=True)
class ExerciseLog:
    """One completed session's work on one exercise, with what had been prescribed."""

    date: date
    prescribed: PlanItem | None  # the plan item the sets were logged against
    sets: tuple[LoggedSet, ...]


@dataclass(frozen=True)
class TrainingLog:
    """What the planner uses from completed session logs (§7, §8, §9). Empty = no logs."""

    by_exercise: dict[str, tuple[ExerciseLog, ...]] = field(default_factory=dict)  # newest first
    efforts: tuple[tuple[date, int | None], ...] = ()  # completed sessions, newest first
    last_session_date: date | None = None
    climbing_days: frozenset[date] = frozenset()  # logged or planned (§7)

    def last(self, exercise_id: str) -> tuple[ExerciseLog, ...]:
        return self.by_exercise.get(exercise_id, ())


@dataclass(frozen=True)
class PlanContext:
    rules: RuleSet
    catalogue: Catalogue
    profile: ProfileInputs
    request: PlanRequest
    capabilities: Capabilities
    setup_id: int | None = None
    limitations: dict[str, str] = field(default_factory=dict)  # joint -> mild / severe
    prefs: dict[str, str] = field(default_factory=dict)  # exercise id -> like / dislike
    previous: tuple[PreviousPlan, ...] = ()  # newest first, all before `request.week_start`
    pain_flagged: frozenset[str] = frozenset()  # flagged in the 7 days before the week (§7)
    log: TrainingLog = field(default_factory=TrainingLog)  # completed session logs (§8)
    # strategist mode (TASK-012): the plan strategy (`app.planner.strategy.PlanStrategy`),
    # running days from it, and the block outline's week (volume level, deload, focus preset)
    strategy: Any = None
    running_days: frozenset[date] = frozenset()
    week_focus: "WeekFocus | None" = None
    # 0.5.0: other-sport days of a team / racket goal (recovery.yaml sport_days)
    sport_days: frozenset[date] = frozenset()
    # 0.8.0 (§4.4): the user's actual / estimated session time (None: not enough sessions)
    time_factor: float | None = None


@dataclass(frozen=True)
class WeekFocus:
    """The block outline's plan for one week (strategist blocks)."""

    volume_level: str = "normal"  # low / normal / high
    deload: bool = False
    preset: str | None = None  # one of the block's own presets
    week_index: int | None = None  # 0.4.0: the block week (1-4); the goal's ramp week
    finisher: str | None = None  # 0.4.0: the goal's week finisher (never / always / auto)


class Planner(Protocol):
    name: str

    def plan_week(self, ctx: PlanContext) -> PlanDraft: ...


# --- request defaults ----------------------------------------------------------------------


def default_week_start(today: date, days: tuple[str, ...] | None = None) -> date:
    """Next Monday, or today when today is a Monday. TASK-016: with the training days, this
    week's Monday when at least `MIN_DAYS_LEFT` of them are today or later."""
    if days is not None:
        monday = today - timedelta(days=today.weekday())
        left = sum(1 for d in days if d in WEEKDAYS and WEEKDAYS.index(d) >= today.weekday())
        return monday if left >= MIN_DAYS_LEFT else monday + timedelta(weeks=1)
    return today + timedelta(days=(7 - today.weekday()) % 7)


MIN_DAYS_LEFT = 2  # TASK-016: a started week is planned only with at least 2 days left


def default_days(rules: RuleSet, sessions_per_week: int) -> tuple[Weekday, ...]:
    layout = rules.templates.weekly_layouts.get(sessions_per_week)
    if layout is None or not layout.example_days:
        raise InvalidRequest("sessions_per_week", "no weekly layout for this number of sessions")
    return tuple(layout.example_days)


def check_days(
    rules: RuleSet,
    sessions_per_week: int,
    days: tuple[str, ...],
    spacing_sessions: int | None = None,
) -> tuple[Weekday, ...]:
    """Validate request days against the layout and §7 spacing. Returns them in week order.
    `spacing_sessions` (TASK-016, a started week): space the days as that many sessions."""
    layout = rules.templates.weekly_layouts.get(sessions_per_week)
    if layout is None:
        raise InvalidRequest("sessions_per_week", "no weekly layout for this number of sessions")
    if spacing_sessions is not None:
        layout = rules.templates.weekly_layouts.get(spacing_sessions, layout)
    unknown = [d for d in days if d not in WEEKDAYS]
    if unknown:
        raise InvalidRequest("days", f"unknown weekdays {unknown}")
    if len(set(days)) != len(days):
        raise InvalidRequest("days", "a weekday is listed twice")
    if len(days) != sessions_per_week:
        raise InvalidRequest("days", f"pick exactly {sessions_per_week} days")
    ordered = tuple(sorted(days, key=WEEKDAYS.index))
    regions = [rules.templates.region_of(t) for t in split_order(layout, len(ordered))]
    for k, (a, b) in enumerate(zip(ordered, ordered[1:], strict=False)):
        rest = layout.rest_days(regions[k], regions[k + 1])  # 0.7.0: upper then lower: 0
        if WEEKDAYS.index(b) - WEEKDAYS.index(a) < rest + 1:
            raise InvalidRequest(
                "days",
                f"{a} and {b} are too close: at least {rest} rest "
                "day(s) between sessions (rules §3.2, §7)",
            )
    return ordered  # type: ignore[return-value]


def split_order(layout, n: int) -> tuple[str, ...]:
    """The templates of `n` sessions in week order. 0.7.0 (§3.5): a split layout planned from a
    started week keeps the templates of the days left (the last `n`: Upper 2 / Lower 2 from
    Thursday); other layouts: their first week (only its regions matter here)."""
    week = layout.weeks[0]
    if layout.split_rest_days_between is not None and n <= len(week):
        return tuple(week[len(week) - n :])
    return tuple((list(week) * n)[:n])


def previous_from_draft(draft) -> PreviousPlan:
    """The history view of an earlier plan (`PlanDraft`)."""
    slots: dict[str, str] = {}
    items: dict[str, PlanItem] = {}
    swapped: set[str] = set()
    for session in sorted(draft.sessions, key=lambda s: s.order):
        for item in session.items:
            if item.block == "mobility":
                continue  # 0.6.0: kept apart (`mobility`), never a strength slot
            # 0.5.2: a swap in any session of the week wins (the user's choice for the slot)
            if any(r.code == "user_swap" for r in item.reasons):
                if item.slot_id not in swapped:
                    slots[item.slot_id] = item.exercise_id
                    items[item.slot_id] = item
                swapped.add(item.slot_id)
            else:
                slots.setdefault(item.slot_id, item.exercise_id)
                items.setdefault(item.slot_id, item)
    return PreviousPlan(
        week_start=draft.week_start,
        layout_week=draft.inputs.layout_week,
        modifier=draft.modifier,
        slots=slots,
        exercises=frozenset(slots.values()),
        last_session_date=max((s.date for s in draft.sessions), default=draft.week_start),
        goal_id=(draft.inputs.strategy or {}).get("goal_id"),
        swapped=frozenset(swapped),
        mobility=tuple(
            it
            for s in (*draft.sessions, *getattr(draft, "mobility_sessions", []))
            for it in s.items
            if it.block == "mobility"
        ),
        items=items,
        setup_id=draft.inputs.setup_id,
    )
