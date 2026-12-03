"""LLMPlanner: the model's `WeekPlan` → a `PlanDraft` the validator can check, text safety, the
violation messages sent back to the model, and the final step (loads from `progression.py`).

The model chooses exercises, roles and the number of sets (v3, TASK-011b); the app adds
everything deterministic: the dose (rep or second range as given, RIR, rest = lower bound, as
the RulePlanner picks), dates, slot ids, dosing profiles, load hints, loads and targets from the
logs, and reason codes.
"""

import re
from dataclasses import dataclass, field
from datetime import timedelta

from app.exercises.models import Catalogue
from app.explain.llm import WRONG_VOICE, _name_patterns, blocked_word
from app.planner import progression
from app.planner.base import PlanContext
from app.planner.llm_schema import LIMITS, WeekItem, WeekPlan
from app.planner.rule_planner import _rir  # the RulePlanner's RIR pick (§5 + §9)
from app.plans.schema import (
    WEEKDAYS,
    LoadHint,
    PlanDraft,
    PlanInputs,
    PlanItem,
    PlanSession,
    Reason,
    WeekModifier,
)
from app.rules.models import GoalMode
from app.validator.checks import Violation
from app.validator.rules_math import (
    RuleContext,
    achievable_loads,
    ctx_min_sets,
    dose_for,
    session_seconds,
    volume_lines,
)

PLANNER_NAME = "llm"
_WEEK_N = re.compile(r"\b(week|session)\s+\d+\b", re.IGNORECASE)


# --- text safety (TASK-009 checks, applied to every model text shown to the user) -----------


def text_problem(
    text: str,
    catalogue: Catalogue,
    allowed_names: set[str],
    allow_week_digits: bool,
    max_chars: int | None = None,
) -> str | None:
    t = text.strip()
    if not t:
        return "empty"
    if max_chars is not None and len(t) > max_chars:
        return f"too long ({len(t)} > {max_chars} characters)"  # rejected, never cut (H2)
    lower = t.lower()
    if word := blocked_word(lower):
        return f"blocked word {word!r}"
    if WRONG_VOICE.search(t):
        return "wrong voice"
    digits = _WEEK_N.sub(" ", t) if allow_week_digits else t
    if re.search(r"\d", digits):
        return "contains a digit"
    rest = t
    for name in sorted(allowed_names, key=len, reverse=True):
        rest = re.sub(re.escape(name), " ", rest, flags=re.IGNORECASE)
    others = tuple(sorted({e.name for e in catalogue.exercises} - allowed_names))
    for name, pattern in _name_patterns(catalogue.content_hash, others):
        if pattern.search(rest):
            return f"names another exercise ({name})"
    return None


@dataclass
class TextResult:
    text: str | None
    replaced: bool


def safe_text(
    text: str | None,
    catalogue: Catalogue,
    allowed_names: set[str],
    fallback: str | None,
    allow_week_digits: bool = False,
    max_chars: int | None = None,
) -> TextResult:
    if not text or not text.strip():
        return TextResult(fallback, False)
    if text_problem(text, catalogue, allowed_names, allow_week_digits, max_chars) is None:
        return TextResult(text.strip(), False)
    return TextResult(fallback, True)


# --- WeekPlan -> PlanDraft ------------------------------------------------------------------


@dataclass
class Converted:
    draft: PlanDraft
    notes: dict[tuple[int, str], str] = field(default_factory=dict)  # (session, slot) -> note
    sessions: dict[int, dict[str, str | None]] = field(default_factory=dict)  # title / focus
    week_note: str | None = None
    texts_replaced: int = 0
    problems: list[str] = field(default_factory=list)  # e.g. a missing session


def plan_inputs(ctx: PlanContext, rctx: RuleContext) -> PlanInputs:
    req = ctx.request
    return PlanInputs(
        goal_mode=rctx.goal_mode.value,
        level=rctx.level.value,
        sessions_per_week=req.sessions_per_week,
        max_session_min=req.max_session_min,
        finisher=ctx.profile.finisher,
        days=list(req.days),
        layout_week=0,
        days_since_last_session=req.days_since_last_session,
        limitations=dict(sorted(ctx.limitations.items())),
        prefs=dict(sorted(ctx.prefs.items())),
        pain_flagged=sorted(ctx.pain_flagged),
        climbing_days=sorted(
            c
            for c in ctx.log.climbing_days
            if req.week_start - timedelta(days=1) <= c <= req.week_start + timedelta(days=7)
        ),
        setup_id=ctx.setup_id,
        capabilities=ctx.capabilities,
    )


def base_reasons(
    pattern: str, ctx: PlanContext, rctx: RuleContext, modifier: WeekModifier | None
) -> list[Reason]:
    """Deterministic reason codes the app adds to every model item."""
    out = [Reason(code="fits_equipment"), Reason(code="llm_choice")]
    for joint in sorted(ctx.limitations):
        out.append(Reason(code="joint_friendly", params={"joint": joint}))
    if rctx.goal_mode is GoalMode.climbing_complement:
        push = {p.value for p in ctx.rules.templates.climbing_complement.push_patterns}
        if pattern in push or pattern == "shoulder":
            out.append(Reason(code="climbing_antagonist"))
    if modifier is not None:
        out.append(Reason(code=modifier.reason_code))
    return out


def item_from(
    w: WeekItem,
    session_index: int,
    order: int,
    ctx: PlanContext,
    rctx: RuleContext,
    modifier: WeekModifier | None,
) -> PlanItem:
    ex = ctx.catalogue.get(w.exercise_id)
    pattern = ex.pattern if ex else "unknown"
    s = ctx.rules.structure.llm_structure
    mapping = s.roles[w.role]
    dosing = s.dosing_for(rctx.goal_mode, w.role, pattern)
    seconds = ex is not None and ex.measure == "seconds"
    loads = achievable_loads(ctx.capabilities, ex.load) if ex else None
    dose = dose_for(rctx, dosing) if dosing else None
    reps = dose.reps if dose and not seconds else None
    secs = dose.seconds if dose and seconds else None
    rir = _rir(dose, modifier) if dose else (None, None)
    return PlanItem(
        block="main" if mapping.role.value in ("main", "secondary") else "accessory",
        order=order,
        slot_id=f"S{session_index + 1}I{order + 1}",
        slot_pattern=pattern,
        pattern=pattern,
        role=mapping.role.value,
        dosing_profile=dosing,
        exercise_id=w.exercise_id,
        sets=w.sets,
        reps_min=reps.min if reps else None,
        reps_max=reps.max if reps else None,
        seconds_min=secs.min if secs else None,
        seconds_max=secs.max if secs else None,
        rir_min=rir[0],
        rir_max=rir[1],
        rest_sec=dose.rest.min if dose else 0,
        load_hint=LoadHint(load_type=ex.load, loads_kg=list(loads)) if ex and loads else None,
        reasons=base_reasons(pattern, ctx, rctx, modifier),
    )


def finisher_item(exercise_id: str, rounds: int, session_index: int, order: int,
                  ctx: PlanContext) -> PlanItem:  # fmt: skip
    fin = ctx.rules.session.finisher
    ex = ctx.catalogue.get(exercise_id)
    loads = achievable_loads(ctx.capabilities, ex.load) if ex else None
    interval = fin.formats.intervals
    return PlanItem(
        block="finisher",
        order=order,
        slot_id=f"S{session_index + 1}F",
        slot_pattern="conditioning",
        pattern=ex.pattern if ex else "unknown",
        role="finisher",
        dosing_profile=None,
        exercise_id=exercise_id,
        sets=rounds,
        seconds_min=interval.work,
        seconds_max=interval.work,
        rest_sec=interval.rest,
        load_hint=LoadHint(load_type=ex.load, loads_kg=list(loads)) if ex and loads else None,
        reasons=[Reason(code="fits_equipment"), Reason(code="llm_choice")],
    )


def convert(
    week: WeekPlan, ctx: PlanContext, rctx: RuleContext, modifier: WeekModifier | None
) -> Converted:
    req = ctx.request
    wanted = list(req.days)
    by_day: dict[str, object] = {}
    for sess in week.sessions:
        by_day.setdefault(sess.day, sess)
    # Sessions on other days than requested are matched to the requested days in order.
    leftovers = [s for s in week.sessions if s.day not in wanted]
    chosen = []
    problems = []
    for day in wanted:
        sess = by_day.get(day) or (leftovers.pop(0) if leftovers else None)
        if sess is None:
            problems.append(f"Session {day.capitalize()}: missing (one session per requested day)")
            continue
        chosen.append((day, sess))
    sessions: list[PlanSession] = []
    out = Converted(draft=None)  # type: ignore[arg-type]
    finisher_off = ctx.profile.finisher == "off"
    for i, (day, sess) in enumerate(chosen):
        items = [item_from(w, i, k, ctx, rctx, modifier) for k, w in enumerate(sess.items)]
        if sess.finisher is not None and not finisher_off:
            items.append(finisher_item(sess.finisher.exercise_id, sess.finisher.rounds, i,
                                       len(items), ctx))  # fmt: skip
        session = PlanSession(
            order=i,
            date=req.week_start + timedelta(days=WEEKDAYS.index(day)),
            weekday=day,
            template=str(i + 1),
            estimated_min=0,
            items=items,
        )
        sessions.append(session)
        out.sessions[i] = {"title": sess.title, "focus": sess.focus or None}
        for k, w in enumerate(sess.items):
            if w.note:
                out.notes[(i, f"S{i + 1}I{k + 1}")] = w.note
    out.week_note = week.week_note or None
    out.problems = problems
    out.draft = PlanDraft(
        week_start=req.week_start,
        planner=PLANNER_NAME,
        rules_version=ctx.rules.version,
        rules_hash=ctx.rules.content_hash,
        catalogue_hash=ctx.catalogue.content_hash,
        inputs=plan_inputs(ctx, rctx),
        modifier=modifier,
        sessions=sessions,
    )
    return out


def refresh_estimates(draft: PlanDraft, ctx: PlanContext, rctx: RuleContext) -> PlanDraft:
    sessions = [
        s.model_copy(
            update={
                "estimated_min": round(session_seconds(s.items, ctx.catalogue, ctx.rules) / 60, 1)
            }
        )
        for s in draft.sessions
    ]
    return draft.model_copy(update={"sessions": sessions, "volume": volume_lines(sessions, rctx)})


def safe_texts(conv: Converted, ctx: PlanContext) -> Converted:
    """Run every model text through the checks; a failed text becomes its template."""
    cat = ctx.catalogue
    plan_names = {
        cat.get(it.exercise_id).name
        for s in conv.draft.sessions
        for it in s.items
        if cat.get(it.exercise_id)
    }
    replaced = 0
    for i, meta in conv.sessions.items():
        t = safe_text(meta["title"], cat, plan_names, f"Session {i + 1}", allow_week_digits=True,
                      max_chars=LIMITS["session_title"])  # fmt: skip
        f = safe_text(meta["focus"], cat, plan_names, None, allow_week_digits=True,
                      max_chars=LIMITS["session_focus"])  # fmt: skip
        replaced += t.replaced + f.replaced
        conv.sessions[i] = {"title": t.text, "focus": f.text}
    items = {(s.order, it.slot_id): it for s in conv.draft.sessions for it in s.items}
    for key, note in list(conv.notes.items()):
        it = items.get(key)
        own = {cat.get(it.exercise_id).name} if it and cat.get(it.exercise_id) else set()
        r = safe_text(note, cat, own, None, max_chars=LIMITS["item_note"])
        replaced += r.replaced
        if r.text is None:
            del conv.notes[key]  # the card shows the reason sentences instead
        else:
            conv.notes[key] = r.text
    w = safe_text(conv.week_note, cat, plan_names, None, allow_week_digits=True,
                  max_chars=LIMITS["week_note"])  # fmt: skip
    replaced += w.replaced
    conv.week_note = w.text
    conv.texts_replaced += replaced
    return conv


# --- violation messages for the model --------------------------------------------------------


def violation_text(v: Violation, draft: PlanDraft) -> str:
    """ "Session Wed, item 3 (barbell_back_squat): …" – short and specific."""
    where = []
    session = next((s for s in draft.sessions if s.order == v.session), None)
    if session is not None:
        where.append(f"Session {session.weekday.capitalize()}")
    if v.slot and session is not None:
        it = next((x for x in session.items if x.slot_id == v.slot), None)
        if it is not None:
            label = "finisher" if it.role == "finisher" else f"item {it.order + 1}"
            where.append(f"{label} ({it.exercise_id})")
    prefix = ", ".join(where) or "Week"
    return f"{prefix}: {v.message}"


# --- final step: loads, targets and ladder state from the logs ---------------------------------


def apply_progression(
    draft: PlanDraft, ctx: PlanContext, rctx: RuleContext, load_steps_delta: int = 0
) -> PlanDraft:
    """§8 for the chosen exercises, exactly as the RulePlanner (the model never sets loads)."""
    sessions = []
    for s in draft.sessions:
        items = []
        for it in s.items:
            ex = ctx.catalogue.get(it.exercise_id)
            dose = dose_for(rctx, it.dosing_profile) if it.dosing_profile else None
            if ex is None or dose is None or it.role == "finisher":
                items.append(it)
                continue
            rx = progression.prescribe(
                ex,
                dose.reps,
                ctx.log.last(ex.id),
                achievable_loads(ctx.capabilities, ex.load),
                ctx.rules,
                draft.modifier,
                harder=lambda _e: None,
                load_steps_delta=load_steps_delta,
            )
            update: dict = {"load_kg": rx.load_kg, "progression": rx.progression}
            if rx.reps is not None and ex.measure != "seconds":
                update |= {"reps_min": rx.reps.min, "reps_max": rx.reps.max}
            if rx.sets_delta:
                update["sets"] = max(ctx_min_sets(it.role), it.sets + rx.sets_delta)
            if rx.reasons:
                codes = {(r.code, tuple(r.params.items())) for r in it.reasons}
                extra = [r for r in rx.reasons if (r.code, tuple(r.params.items())) not in codes]
                update["reasons"] = [*it.reasons, *extra]
            items.append(it.model_copy(update=update))
        sessions.append(s.model_copy(update={"items": items}))
    return refresh_estimates(draft.model_copy(update={"sessions": sessions}), ctx, rctx)
