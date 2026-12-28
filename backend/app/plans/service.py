"""Plan generation and swaps: builds the planner context from the database, validates, stores.

Every plan that reaches the database has passed the validator (`validate_plan`).
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exercises.models import Catalogue
from app.planner.base import (
    InvalidRequest,
    PlanContext,
    PlanRejected,
    PlanRequest,
    ProfileInputs,
    WeekFocus,
    check_days,
    default_days,
    default_week_start,
)
from app.planner.mobility import MobilitySettings
from app.planner.strategist import StrategistPlanner
from app.planner.strategy import (
    Checks,
    FormValues,
    PlanStrategy,
    goal_of,
    relaxations,
    strategy_options,
)
from app.plans.schema import (
    WEEKDAYS,
    Capabilities,
    LoadHint,
    PlanDraft,
    PlanItem,
    PlanWarning,
    Reason,
)
from app.plans.store import previous_plans
from app.profiles.setups import Item, setup_capabilities
from app.profiles.tables import EquipmentSetup, Profile, SetupItem, UserExercisePref, UserLimitation
from app.rules.models import GoalMode, Level, RuleSet
from app.tracking.history import pain_flagged, time_ratio, training_log
from app.validator import Violation, context_for, validate_plan
from app.validator.emphasis import all_presets, unmet
from app.validator.rules_math import (
    achievable_loads,
    dose_for,
    exclusion,
    session_seconds,
    shown_minutes,
    volume_lines,
)

logger = logging.getLogger(__name__)


class PlanInvalid(Exception):
    """The planner produced a plan that fails the validator: a planner bug, never stored."""

    def __init__(self, violations: list[Violation]):
        self.violations = violations
        super().__init__("; ".join(str(v) for v in violations))


@dataclass(frozen=True)
class GenerateOptions:
    week_start: date | None = None
    sessions_per_week: int | None = None
    max_session_min: int | None = None
    goal_mode: str | None = None
    days: tuple[str, ...] | None = None
    days_since_last_session: int | None = None  # None = unknown
    skip_break_rule: bool = False  # admin test toggle (TASK-012)
    # TASK-014: the goal and the Plan sheet's goal fields
    goal_id: str | None = None
    other_sport_days: tuple[str, ...] = ()
    extra_focus: str | None = None
    prefer: tuple[str, ...] = ()
    avoid: tuple[str, ...] = ()
    # TASK-016: set for a started week: the days are spaced as this many sessions
    spacing_sessions: int | None = None
    # TASK-021: the mobility settings of the request (None: the profile's)
    mobility: dict | None = None
    # TASK-026: the setup to plan for (None: the user's default setup)
    setup_id: int | None = None


async def setup_capabilities_of(
    session: AsyncSession, user_id: uuid.UUID, setup_id: int | None = None
) -> tuple[int | None, Capabilities]:
    """The capabilities of one of the user's setups (a block's may be archived by now), or of
    the default one when `setup_id` is None."""
    which = (
        EquipmentSetup.is_active.is_(True) if setup_id is None else EquipmentSetup.id == setup_id
    )
    setup = await session.scalar(
        select(EquipmentSetup).where(EquipmentSetup.user_id == user_id, which)
    )
    if setup is None and setup_id is not None:
        raise InvalidRequest("setup_id", "unknown setup")
    if setup is None:
        return None, Capabilities(equipment=[], support=None)
    rows = (await session.scalars(select(SetupItem).where(SetupItem.setup_id == setup.id))).all()
    caps = setup_capabilities(Item(r.equipment_id, r.quantity, r.details) for r in rows)
    return setup.id, Capabilities(
        equipment=list(caps.equipment),
        support=caps.support,
        dumbbell_pair=list(caps.dumbbell_pair),
        dumbbell_single=list(caps.dumbbell_single),
        kettlebell=list(caps.kettlebell),
        barbell=list(caps.barbell),
    )


async def build_context(
    session: AsyncSession,
    user_id: uuid.UUID,
    profile: Profile,
    options: GenerateOptions,
    rules: RuleSet,
    catalogue: Catalogue,
    today: date,
) -> PlanContext:
    """Request options with the profile defaults applied; raises InvalidRequest."""
    inputs = rules.rule_set.inputs
    week_start = options.week_start or default_week_start(today, options.days)
    if week_start.weekday() != 0:
        raise InvalidRequest("week_start", "must be a Monday")
    spw = options.sessions_per_week or profile.sessions_per_week
    if spw not in inputs.sessions_per_week:
        raise InvalidRequest(
            "sessions_per_week",
            f"must be between {inputs.sessions_per_week.min} and {inputs.sessions_per_week.max}",
        )
    minutes = options.max_session_min or profile.max_session_min
    if minutes not in inputs.max_session_min:
        raise InvalidRequest(
            "max_session_min",
            f"must be between {inputs.max_session_min.min} and {inputs.max_session_min.max}",
        )
    mode = options.goal_mode or profile.goal_mode
    if mode not in {m.value for m in rules.rule_set.goal_modes}:
        raise InvalidRequest("goal_mode", f"unknown goal mode {mode!r}")
    days = check_days(
        rules,
        spw,
        tuple(options.days) if options.days else default_days(rules, spw),
        options.spacing_sessions,
    )
    if options.days_since_last_session is not None and options.days_since_last_session < 0:
        raise InvalidRequest("days_since_last_session", "must be 0 or more")

    setup_id, caps = await setup_capabilities_of(session, user_id, options.setup_id)
    limitations = {
        r.joint: r.severity
        for r in await session.scalars(
            select(UserLimitation).where(UserLimitation.user_id == user_id)
        )
    }
    if profile.health_consent_at is None:
        limitations = {}
    prefs = {
        r.exercise_id: r.pref
        for r in await session.scalars(
            select(UserExercisePref).where(UserExercisePref.user_id == user_id)
        )
    }
    # Completed session logs (§8 progression, §9 breaks, §8.4 effort) and climbing days around
    # the week (§7: the day before the week up to the day after it). TASK-016: logs up to the
    # first planned day (a started week counts the sessions logged earlier that week).
    first_day = week_start + timedelta(days=WEEKDAYS.index(days[0]))
    log = await training_log(
        session,
        user_id,
        first_day,
        (week_start - timedelta(days=1), week_start + timedelta(days=7)),
    )
    # TASK-016 (§9): logged sessions win over the sheet's value, which wins over "unknown"
    days_since = options.days_since_last_session
    source = "entered" if days_since is not None else "unknown"
    if log.last_session_date is not None:
        days_since = max(0, (first_day - log.last_session_date).days)
        source = "logs"
    # §7 pain flags are health data: only with consent.
    pain = frozenset()
    if profile.health_consent_at is not None:
        pain = await pain_flagged(
            session, user_id, week_start, rules.recovery.pain_flag.exclude_days
        )
    return PlanContext(
        rules=rules,
        catalogue=catalogue,
        profile=ProfileInputs(level=Level(profile.level), finisher=profile.finisher),
        request=PlanRequest(
            week_start=week_start,
            goal_mode=GoalMode(mode),
            sessions_per_week=spw,
            max_session_min=minutes,
            days=days,
            days_since_last_session=days_since,
            skip_break_rule=options.skip_break_rule,
            days_since_source=source,
            spacing_sessions=options.spacing_sessions,
        ),
        capabilities=caps,
        setup_id=setup_id,
        limitations=limitations,
        prefs=prefs,
        previous=await previous_plans(session, user_id, week_start),
        pain_flagged=pain,
        log=log,
        time_factor=await time_ratio(session, user_id, first_day, rules.session.time_correction),
    )


# --- strategist mode (TASK-012) -------------------------------------------------------------


def profile_goal(profile: Profile, rules: RuleSet) -> str:
    """The profile's default goal (TASK-014), else the one of its old goal mode."""
    goal = getattr(profile, "goal_id", None)
    if goal and rules.goals.get(goal):
        return goal
    mode = GoalMode(profile.goal_mode) if profile.goal_mode in GoalMode else None
    return (
        rules.goals.from_goal_mode.get(mode, rules.goals.default_goal)
        if mode
        else (rules.goals.default_goal)
    )


def goal_options(options: GenerateOptions, profile: Profile, rules: RuleSet) -> GenerateOptions:
    """The request with its goal resolved: the goal's mode is the plan's goal mode."""
    goal = goal_of(rules, options.goal_id or profile_goal(profile, rules))
    return replace(options, goal_id=goal.id, goal_mode=goal.mode.value)


def form_values(profile: Profile, options: GenerateOptions, rules: RuleSet) -> FormValues:
    """What the form shows: the request options with the profile defaults applied."""
    spw = options.sessions_per_week or profile.sessions_per_week
    given = {
        name
        for name, value in (
            ("mode", options.goal_mode),
            ("sessions_per_week", options.sessions_per_week),
            ("max_session_min", options.max_session_min),
            ("days", options.days),
        )
        if value
    }
    try:
        days = (
            check_days(rules, spw, tuple(options.days), options.spacing_sessions)
            if options.days
            else None
        )
    except InvalidRequest:
        days = None
    return FormValues(
        goal_mode=options.goal_mode or profile.goal_mode,
        sessions_per_week=spw,
        max_session_min=options.max_session_min or profile.max_session_min,
        days=tuple(days or default_days(rules, spw)),
        finisher=profile.finisher,
        given=frozenset(given),
        goal_id=options.goal_id,
        other_sport_days=tuple(options.other_sport_days),
        extra_focus=options.extra_focus,
        prefer=tuple(options.prefer),
        avoid=tuple(options.avoid),
        spacing_sessions=options.spacing_sessions,
        mobility=mobility_settings(options.mobility, profile),
    )


def mobility_settings(requested: dict | None, profile: Profile) -> MobilitySettings | None:
    """TASK-021: the request's mobility settings, else the profile's (None: off)."""
    raw = requested if requested is not None else getattr(profile, "mobility", None)
    return MobilitySettings.model_validate(raw) if raw else None


def strategy_request(options: GenerateOptions, strategy: PlanStrategy) -> GenerateOptions:
    """The request planned with: the strategy's mode, sessions, minutes and days. 0.5.1: its
    day spacing when it has one (else the request's, e.g. a started week)."""
    opts = strategy_options(strategy)
    if opts.get("spacing_sessions") is None:
        opts["spacing_sessions"] = options.spacing_sessions
    return replace(options, **{k: (tuple(v) if k == "days" else v)
                               for k, v in opts.items()})  # fmt: skip


def with_strategy(ctx: PlanContext, strategy: PlanStrategy, week_focus=None) -> PlanContext:
    """Attach the strategy: its external activity days become climbing / running / (0.5.0)
    sport days."""
    act = strategy.external_activity
    dates: set[date] = set()
    for day in act.days:
        i = WEEKDAYS.index(day)
        for week in (-1, 0, 1):
            dates.add(ctx.request.week_start + timedelta(days=7 * week + i))
    log = ctx.log
    running: frozenset[date] = frozenset()
    if act.type == "climbing" and dates:
        log = replace(log, climbing_days=frozenset(log.climbing_days | dates))
    elif act.type == "running" and dates:
        running = frozenset(dates)
    # 0.5.0: team / racket sport days (recovery.yaml sport_days)
    sport = frozenset(dates) if act.type in ("team_sport", "racket_sport") else frozenset()
    return replace(ctx, strategy=strategy, log=log, running_days=running, week_focus=week_focus,
                   sport_days=sport)  # fmt: skip


def emphasis_warnings(draft: PlanDraft, rules: RuleSet, catalogue: Catalogue) -> PlanDraft:
    """Recompute the `emphasis_unmet` warnings of a strategist plan (after a swap)."""
    st = draft.inputs.strategy or {}
    ctx = context_for(draft, rules, catalogue)
    missing = unmet(
        sorted(draft.sessions, key=lambda s: s.order),
        rules,
        catalogue,
        ctx,
        all_presets(st),
        draft.inputs.finisher,
    )
    keep = [w for w in draft.warnings if w.code != "emphasis_unmet"]
    wf = draft.inputs.week_focus or {}
    light = draft.modifier is not None or bool(wf.get("deload")) or wf.get("volume_level") == "low"
    keep += [
        PlanWarning(code="emphasis_unmet", params={"preset": p, "rule": r}, suppressed=light)
        for p, r in missing
    ]
    return draft.model_copy(update={"warnings": keep})


def generate_strategist(ctx: PlanContext) -> tuple[PlanDraft, dict]:
    """Strategist plan and its meta, validated (same errors as `generate`)."""
    draft, meta = StrategistPlanner().plan(ctx)
    if ctx.setup_id is None:
        draft.warnings.insert(0, PlanWarning(code="no_active_setup"))
    violations = validate_plan(draft, ctx.rules, ctx.catalogue)
    if violations:
        raise PlanInvalid(violations)
    return draft, meta


async def generate_relaxed(
    strategy: PlanStrategy,
    form: FormValues,
    base_context: Callable[[PlanStrategy], Awaitable[PlanContext]],
    week_focus=None,
    rules: RuleSet | None = None,
) -> tuple[PlanDraft, dict, PlanStrategy]:
    """TASK-013 (B2): the strategist never fails. When the week can't be planned with the
    strategy, it is relaxed step by step, with a note at each step: the required patterns the
    week can't meet, the second preset, the first preset, the preferred exercises, then
    `default_strategy(form)`. Only a failing options-only plan is an error. `base_context`
    builds the planner context of a strategy's request (without the strategy attached).
    TASK-014: first the extra focus and the preferred exercises; the goal's own parts only as
    a last resort (the goal sweep checks it never happens in the supported frames)."""
    contexts: dict[tuple, PlanContext] = {}
    failed: list[str] = []
    error: Exception | None = None
    for s, step in [(strategy, "strategy"), *relaxations(strategy, form, rules)]:
        key = tuple((k, tuple(v) if isinstance(v, list) else v)
                    for k, v in strategy_options(s).items())  # fmt: skip
        try:
            if key not in contexts:
                contexts[key] = await base_context(s)
            wf = week_focus
            if wf is not None and wf.preset not in s.emphasis:
                wf = replace(wf, preset=None)
            draft, meta = generate_strategist(with_strategy(contexts[key], s, wf))
        except (PlanRejected, PlanInvalid, InvalidRequest) as exc:
            if isinstance(exc, PlanInvalid):
                logger.warning("strategist plan failed the rules check (%s): %s", step,
                               [str(v) for v in exc.violations][:5])  # fmt: skip
            failed.append(f"{step}: {getattr(exc, 'code', type(exc).__name__)}")
            error = exc
            continue
        meta["relaxed"] = failed
        if step != "strategy":
            meta["relaxed_to"] = step  # 0.4.1: the step that planned the week
        return draft, meta, s
    assert error is not None
    raise error


def goal_week_focus(rules: RuleSet, strategy: PlanStrategy, n: int | None) -> WeekFocus | None:
    """Week `n` (1-4) of the goal's block: volume level, week preset, ramp week, finisher.
    None for a one-week plan."""
    if not n:
        return None
    goal = goal_of(rules, strategy.goal_id)
    w = goal.block[min(n, len(goal.block)) - 1]
    return WeekFocus(
        volume_level=w.volume_level,
        deload=w.volume_level == "low",
        preset=w.preset if w.preset in strategy.emphasis else None,
        week_index=n,
        finisher=w.finisher,
    )


async def resolve_strategy(
    session: AsyncSession,
    user_id: uuid.UUID,
    profile: Profile,
    options: GenerateOptions,
    rules: RuleSet,
    catalogue: Catalogue,
    today: date,
    strategy_update: Callable[[PlanStrategy, FormValues, Checks], PlanStrategy] | None = None,
) -> PlanStrategy:
    """The goal profile + the form → the strategy, fitted to this person (clamped)."""
    from app.planner.facts import checks_for
    from app.planner.strategy import strategy_for_goal

    options = goal_options(options, profile, rules)
    form = form_values(profile, options, rules)
    base = await build_context(session, user_id, profile, options, rules, catalogue, today)
    checks = checks_for(base)
    strategy = strategy_for_goal(form, checks)
    if strategy_update is not None:
        strategy = strategy_update(strategy, form, checks)
    return strategy


async def plan_for_goal(
    session: AsyncSession,
    user_id: uuid.UUID,
    profile: Profile,
    options: GenerateOptions,
    rules: RuleSet,
    catalogue: Catalogue,
    today: date,
    week_index: int | None = None,
    strategy_update: Callable[[PlanStrategy, FormValues, Checks], PlanStrategy] | None = None,
) -> tuple[PlanDraft, dict, PlanStrategy]:
    """TASK-014, the one Plan flow: the goal profile + the form → the strategy → the week
    (relaxed when it can't be planned). `week_index` is the block week (None: one week).
    Returns the draft, its meta (with the strategy used) and the resolved strategy."""
    options = goal_options(options, profile, rules)
    options, started = started_week(options, profile, rules, today)
    form = form_values(profile, options, rules)
    strategy = await resolve_strategy(
        session, user_id, profile, options, rules, catalogue, today, strategy_update
    )

    async def base_context(s: PlanStrategy) -> PlanContext:
        return await build_context(
            session, user_id, profile, strategy_request(options, s), rules, catalogue, today
        )

    focus = goal_week_focus(rules, strategy, week_index)
    draft, meta, used = await generate_relaxed(strategy, form, base_context, focus, rules)
    meta["strategy"] = used.model_dump(mode="json")
    if started is not None:  # TASK-016: "2 sessions this week: the week had already started."
        meta["started_week"] = started
        warning = PlanWarning(code="week_started", params={"n": str(len(draft.sessions))})
        draft = draft.model_copy(update={"warnings": [warning, *draft.warnings]})
    return draft, meta, strategy


def started_week(
    options: GenerateOptions, profile: Profile, rules: RuleSet, today: date
) -> tuple[GenerateOptions, dict | None]:
    """TASK-016: a week that has already started is planned only from today. Training days
    before today are dropped and the sessions reduced to the days left; fewer days left than
    the smallest session count → InvalidRequest (the sheet moves to next Monday). Returns the
    options to plan with and what was dropped (None: nothing)."""
    spw = options.sessions_per_week or profile.sessions_per_week
    days = tuple(options.days) if options.days else default_days(rules, spw)
    week_start = options.week_start or default_week_start(today, days)
    if not week_start <= today < week_start + timedelta(weeks=1):
        return options, None
    left = tuple(d for d in days if week_start + timedelta(days=WEEKDAYS.index(d)) >= today)
    if len(left) == len(days):
        return options, None
    if len(left) < rules.rule_set.inputs.sessions_per_week.min:
        raise InvalidRequest(
            "week_start",
            "WEEK_STARTED: this week has fewer training days left than sessions can be planned; "
            "plan from next Monday",
        )
    dropped = [d for d in days if d not in left]
    info = {"dropped": dropped, "sessions": len(left), "requested_sessions": spw,
            "requested_days": list(days)}  # fmt: skip
    trimmed = replace(options, week_start=week_start, days=left, sessions_per_week=len(left),
                      spacing_sessions=spw)  # fmt: skip
    return trimmed, info


# --- swap ---------------------------------------------------------------------------------

DROP_ON_SWAP = {
    "continuity_block",
    "variety_rotation",
    "joint_friendly",
    "volume_limit",
    # §8: the new exercise has no logs yet (its load and ladder rung start over)
    "progression_load_up",
    "progression_reps",
    "progression_range_extended",
    "progression_tempo",
    "progression_ladder",
    "load_down",
    "pain_substitute",
    "llm_choice",  # TASK-011: the user chose instead of the assistant
    # 0.5.2: why a block week changed last week's exercise (the user's choice replaces it)
    "ladder_up",
    "ladder_down",
    "week_focus_change",
    "not_eligible",
    "goal_rule",
    # 0.8.0: what a new block changed
    "block_rotation",
    "setup_change",
}


# TASK-016: the checks a plan made with older rules may fail for reasons the swap didn't cause
OLD_RULES = {"rules_version", "structure", "strategy", "slot", "dose"}


class SwapRefused(Exception):
    def __init__(self, code: str, message: str, violations: list[Violation] | None = None):
        self.code = code
        self.message = message
        self.violations = violations or []
        super().__init__(f"{code}: {message}")


def swap(
    draft: PlanDraft,
    session_order: int,
    slot_id: str,
    exercise_id: str,
    rules: RuleSet,
    catalogue: Catalogue,
) -> PlanDraft:
    """Replace the exercise of one slot (in every session of the same template), redose for
    the new exercise, and re-validate the whole plan. Raises SwapRefused."""
    session = next(s for s in draft.sessions if s.order == session_order)
    item = next(i for i in session.items if i.slot_id == slot_id)
    ex = catalogue.get(exercise_id)
    if ex is None:
        raise SwapRefused("UNKNOWN_EXERCISE", f"unknown exercise {exercise_id!r}")
    if exercise_id == item.exercise_id:
        return draft
    ctx = context_for(draft, rules, catalogue)
    dose = dose_for(ctx, item.dosing_profile, item.slot_pattern) if item.dosing_profile else None
    candidate = exercise_id in {c.exercise_id for c in item.candidates}
    why = exclusion(ex, item.pattern, ctx, dose)
    if why is not None:
        raise SwapRefused("SWAP_NOT_ALLOWED", f"{exercise_id} fails the slot filter {why!r}")
    # TASK-017: the user's choice wins: an exercise already planned elsewhere this week (or in
    # this session) may be chosen; the plan notes it once (`user_duplicate`). The planner itself
    # still avoids duplicates when it builds a week.
    new_item = _redo(item, ex, dose, ctx, candidate)
    sessions = []
    for s in draft.sessions:
        if s.template != session.template:
            sessions.append(s)
            continue
        items = [new_item.model_copy(update={"order": i.order}) if i.slot_id == slot_id else i
                 for i in s.items]  # fmt: skip
        sessions.append(s.model_copy(update={"items": items}))
    updated = draft.model_copy(update={"sessions": sessions})
    if updated.planner == "strategist":
        updated = emphasis_warnings(updated, rules, catalogue)  # the user's choice may miss one
    updated = duplicate_warning(updated, catalogue)
    violations = validate_plan(updated, rules, catalogue)
    if updated.rules_version != rules.version:
        # TASK-016: a week planned with older rules (e.g. a running 0.4.1 week after the
        # 0.4.2 update) is checked where the swap changes it, not against the new templates
        violations = [v for v in violations if v.slot == slot_id or v.code not in OLD_RULES]
    if violations:
        raise SwapRefused("SWAP_INVALID", "the plan would break the rules", violations)
    ctx_sessions = [
        s.model_copy(
            update={
                "estimated_min": shown_minutes(  # TASK-026: in the plan's own correction
                    session_seconds(s.items, catalogue, rules, updated.inputs.max_session_min),
                    updated.inputs.time_factor,
                )
            }
        )  # fmt: skip
        for s in updated.sessions
    ]
    return updated.model_copy(
        update={"sessions": ctx_sessions, "volume": volume_lines(ctx_sessions, ctx)}
    )


def duplicate_warning(draft: PlanDraft, catalogue: Catalogue) -> PlanDraft:
    """TASK-017: at most one quiet line for an exercise the user put in two slots of the week
    ("Jump squat appears twice this week")."""
    slots: dict[str, set[str]] = {}
    for s in draft.sessions:
        for it in s.items:
            slots.setdefault(it.exercise_id, set()).add(it.slot_id)
    warnings = [w for w in draft.warnings if w.code != "user_duplicate"]
    twice = sorted(e for e, used in slots.items() if len(used) > 1)
    if twice:
        ex = catalogue.get(twice[0])
        warnings.append(
            PlanWarning(
                code="user_duplicate",
                params={"exercise_id": twice[0], "name": ex.name if ex else twice[0]},
            )
        )
    return draft.model_copy(update={"warnings": warnings})


def _redo(item: PlanItem, ex, dose, ctx, candidate: bool) -> PlanItem:
    seconds = ex.measure == "seconds"
    update: dict = {"exercise_id": ex.id}
    if dose is not None and item.role != "finisher":
        update |= {
            "reps_min": None if seconds else dose.reps.min,
            "reps_max": None if seconds else dose.reps.max,
            "seconds_min": dose.seconds.min if seconds else None,
            "seconds_max": dose.seconds.max if seconds else None,
        }
    loads = achievable_loads(ctx.capabilities, ex.load)
    update["load_hint"] = LoadHint(load_type=ex.load, loads_kg=list(loads)) if loads else None
    update["load_kg"] = None
    update["progression"] = None  # base rep range again (set above from the dose)
    reasons = [r for r in item.reasons if r.code not in DROP_ON_SWAP]
    reasons.append(Reason(code="user_swap"))
    update["reasons"] = reasons
    return item.model_copy(update=update)
