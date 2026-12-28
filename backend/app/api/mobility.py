"""Mobility (TASK-021, rules 0.6.0, spec §19): settings, mobility checks, "Add mobility to this
week" and swapping a mobility item.

- `GET / PUT /me/mobility`: the user's settings (Profile → Mobility; the Plan sheet sends the
  same settings with a plan) and the mobility checks' history.
- `POST / DELETE /me/mobility/checks`: the optional checks (toe touch, deep squat hold,
  overhead reach). No scores, no comparisons.
- `POST /plans/{id}/mobility`: rest-day mobility sessions for the plan's week from today on.
  The strength sessions, their items and their logs are never touched; the mobility part at
  the end of training sessions starts with the next planned week.
"""

import datetime as dt
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.db import get_async_session
from app.exercises import get_catalogue
from app.planner import mobility
from app.planner.mobility import MobilitySettings
from app.plans import store
from app.plans.schema import WEEKDAYS, PlanDraft, PlanInputs, Reason, Weekday
from app.plans.service import setup_capabilities_of
from app.plans.tables import Plan, PlanItemRow, PlanSessionRow
from app.profiles.tables import Profile, UserExercisePref, UserLimitation
from app.profiles.users import CurrentUser, current_user, default_profile
from app.rules import get_rules
from app.tracking.history import training_log
from app.tracking.tables import MobilityCheck, SessionLog
from app.validator.rules_math import exclusion, item_seconds, session_seconds

router = APIRouter(tags=["mobility"], dependencies=[Depends(current_user)])
Session = Annotated[AsyncSession, Depends(get_async_session)]


class CheckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: dt.date | None = None  # default: the user's today
    toe_touch_cm: float | None = Field(default=None, ge=-60, le=100)
    deep_squat_s: int | None = Field(default=None, ge=0, le=900)
    overhead_reach: Literal["wall", "almost", "no"] | None = None


class CheckRead(BaseModel):
    id: int
    date: dt.date
    toe_touch_cm: float | None
    deep_squat_s: int | None
    overhead_reach: str | None


class MobilityRead(BaseModel):
    settings: MobilitySettings
    checks: list[CheckRead]  # newest first
    check_every_weeks: int
    safety_key: str


def _check(c: MobilityCheck) -> CheckRead:
    return CheckRead(id=c.id, date=c.date, toe_touch_cm=c.toe_touch_cm,
                     deep_squat_s=c.deep_squat_s, overhead_reach=c.overhead_reach)  # fmt: skip


async def _profile(session: AsyncSession, user: CurrentUser) -> Profile:
    profile = await session.get(Profile, user.id)
    if profile is None:
        profile = default_profile(user)
        session.add(profile)
        await session.flush()
    return profile


def settings_of(profile: Profile) -> MobilitySettings:
    return MobilitySettings.model_validate(profile.mobility or {})


async def _read(session: AsyncSession, user: CurrentUser, profile: Profile) -> MobilityRead:
    checks = (
        await session.scalars(
            select(MobilityCheck)
            .where(MobilityCheck.user_id == user.id)
            .order_by(MobilityCheck.date.desc(), MobilityCheck.id.desc())
            .limit(24)
        )
    ).all()
    mob = get_rules().mobility
    return MobilityRead(
        settings=settings_of(profile),
        checks=[_check(c) for c in checks],
        check_every_weeks=mob.checks.every_weeks,
        safety_key=mob.safety.key,
    )


@router.get("/me/mobility", response_model=MobilityRead)
async def get_mobility(user: CurrentUser, session: Session) -> MobilityRead:
    profile = await _profile(session, user)
    await session.commit()
    return await _read(session, user, profile)


@router.put("/me/mobility", response_model=MobilityRead)
async def put_mobility(body: MobilitySettings, user: CurrentUser, session: Session) -> MobilityRead:
    """Save the settings. Plans already made keep theirs; the next planned week uses these."""
    profile = await _profile(session, user)
    profile.mobility = body.model_dump(mode="json")
    await session.commit()
    return await _read(session, user, profile)


@router.post("/me/mobility/checks", status_code=status.HTTP_201_CREATED, response_model=CheckRead)
async def add_check(body: CheckBody, user: CurrentUser, session: Session) -> CheckRead:
    if body.toe_touch_cm is None and body.deep_squat_s is None and body.overhead_reach is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail={"code": "EMPTY_CHECK"})
    today = await clock.today_for(session, user.id)
    day = body.date or today
    if day > today:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail={"code": "FUTURE_DATE"})
    row = MobilityCheck(
        user_id=user.id,
        date=day,
        toe_touch_cm=body.toe_touch_cm,
        deep_squat_s=body.deep_squat_s,
        overhead_reach=body.overhead_reach,
    )
    session.add(row)
    await session.commit()
    return _check(row)


@router.delete("/me/mobility/checks/{check_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_check(check_id: int, user: CurrentUser, session: Session) -> None:
    row = await session.get(MobilityCheck, check_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="check not found")
    await session.delete(row)
    await session.commit()


# --- "Add mobility to this week" -------------------------------------------------------------


async def _plan(session: AsyncSession, user: CurrentUser, plan_id: int) -> Plan:
    plan = await session.get(Plan, plan_id)
    if plan is None or plan.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="plan not found")
    return plan


async def _previous_mobility(session: AsyncSession, user_id, week_start: dt.date) -> list:
    """Last week's mobility items (progression), from the user's plan of the week before."""
    prev = await session.scalar(
        select(Plan)
        .where(
            Plan.user_id == user_id,
            Plan.week_start == week_start - timedelta(days=7),
            Plan.status.in_(("active", "done", "ended")),
        )
        .order_by(Plan.id.desc())
        .limit(1)
    )
    if prev is None:
        return []
    return mobility.mobility_items(store.to_draft(prev, await store.plan_rows(session, prev)))


# --- "Mobility only" (TASK-022) ------------------------------------------------------------

MOBILITY_ONLY = "mobility_only"  # the planner name of a week with only mobility sessions


class MobilityOnlyBody(BaseModel):
    """The Plan sheet's "Mobility only": mobility sessions on the chosen days of one week."""

    model_config = ConfigDict(extra="forbid")

    week_start: dt.date
    days: list[Weekday] = Field(min_length=1, max_length=7)
    settings: MobilitySettings | None = None  # length and areas; default: the profile's


class MobilityOnlyPreview(BaseModel):
    planned: bool  # the week already has an active plan (its strength sessions never change)
    plan_id: int | None
    adds: list[dt.date]  # the new mobility sessions' days
    replaces: int  # the week's mobility sessions not logged yet (from today on): replaced
    kept: int  # logged (or past) mobility sessions: never changed
    skipped: list[dt.date]  # chosen days that are training days, kept sessions or past


@dataclass
class _Week:
    plan: Plan | None
    rows: list
    draft: PlanDraft | None
    keep: list[PlanSessionRow]
    replace: list[PlanSessionRow]
    adds: list[dt.date]
    skipped: list[dt.date]
    first: dt.date


async def _logged_session_ids(session: AsyncSession, plan_id: int) -> set[int]:
    return set(
        await session.scalars(
            select(SessionLog.plan_session_id).where(
                SessionLog.plan_id == plan_id, SessionLog.plan_session_id.is_not(None)
            )
        )
    )


async def _week(session: AsyncSession, user: CurrentUser, body: MobilityOnlyBody) -> _Week:
    if body.week_start.weekday() != 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail={"code": "NOT_MONDAY"})
    today = await clock.today_for(session, user.id)
    if body.week_start + timedelta(days=6) < today:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "WEEK_OVER"})
    first = max(today, body.week_start)
    chosen = sorted(body.week_start + timedelta(days=WEEKDAYS.index(d)) for d in set(body.days))
    plan = await session.scalar(
        select(Plan).where(
            Plan.user_id == user.id, Plan.week_start == body.week_start, Plan.status == "active"
        )
    )
    if plan is None:
        adds = [d for d in chosen if d >= first]
        return _Week(None, [], None, [], [], adds, [d for d in chosen if d < first], first)
    rows = await store.plan_rows(session, plan)
    draft = store.to_draft(plan, rows)
    logged = await _logged_session_ids(session, plan.id)
    mob = [r for r, _ in rows if r.length_min is not None]
    keep = [r for r in mob if r.id in logged or r.date < first]  # logged or past: never changed
    replace = [r for r in mob if r not in keep]
    taken = {s.date for s in draft.sessions} | {r.date for r in keep}
    adds = [d for d in chosen if d >= first and d not in taken]
    return _Week(plan, rows, draft, keep, replace, adds, [d for d in chosen if d not in adds],
                 first)  # fmt: skip


def _settings(body: MobilityOnlyBody, profile: Profile) -> MobilitySettings:
    base = body.settings or settings_of(profile)
    return base.model_copy(update={"enabled": True, "rest_days": list(body.days)})


@router.post("/plans/mobility-only/preview", response_model=MobilityOnlyPreview)
async def mobility_only_preview(
    body: MobilityOnlyBody, user: CurrentUser, session: Session
) -> MobilityOnlyPreview:
    """What "Plan mobility" would do (the sheet's summary line): nothing is changed."""
    w = await _week(session, user, body)
    return MobilityOnlyPreview(planned=w.plan is not None,
                               plan_id=w.plan.id if w.plan else None, adds=w.adds,
                               replaces=len(w.replace), kept=len(w.keep),
                               skipped=w.skipped)  # fmt: skip


async def _inputs(
    session: AsyncSession, user_id, profile: Profile, week_start: dt.date
) -> PlanInputs:
    """A mobility-only week's inputs: what the mobility selector filters on (equipment, level,
    likes / dislikes, joint limits with consent, climbing days for the grip rule)."""
    setup_id, caps = await setup_capabilities_of(session, user_id)
    limitations = {}
    if profile.health_consent_at is not None:
        limitations = {
            r.joint: r.severity
            for r in await session.scalars(
                select(UserLimitation).where(UserLimitation.user_id == user_id)
            )
        }
    prefs = {
        r.exercise_id: r.pref
        for r in await session.scalars(
            select(UserExercisePref).where(UserExercisePref.user_id == user_id)
        )
    }
    window = (week_start - timedelta(days=1), week_start + timedelta(days=7))
    log = await training_log(session, user_id, week_start, window)
    return PlanInputs(
        goal_mode=profile.goal_mode,
        level=profile.level,
        sessions_per_week=0,
        max_session_min=profile.max_session_min,
        finisher=profile.finisher,
        days=[],
        layout_week=0,
        days_since_last_session=None,
        limitations=dict(sorted(limitations.items())),
        prefs=dict(sorted(prefs.items())),
        climbing_days=sorted(c for c in log.climbing_days if window[0] <= c <= window[1]),
        setup_id=setup_id,
        capabilities=caps,
    )


async def add_rest_day_sessions(
    session: AsyncSession,
    plan: Plan,
    rows: list,
    draft: PlanDraft,
    settings: MobilitySettings,
    first: dt.date,
    skip: set[dt.date],
) -> int:
    """Rest-day mobility sessions on the plan's free chosen days from `first` on (never on a
    training day or a day in `skip`); only new rows: the rest of the plan is not touched."""
    rules, cat = get_rules(), get_catalogue()
    sel = mobility.selector_for(
        draft, rules, cat, settings,
        prev_items=await _previous_mobility(session, plan.user_id, plan.week_start),
    )  # fmt: skip
    for it in mobility.mobility_items(draft):  # the week's own mobility counts for variety
        ex = cat.get(it.exercise_id)
        if ex is not None:
            sel.week_used[sel.family(ex)] += 1
    training, sport, matches = mobility.week_days(draft)
    new = mobility.rest_day_sessions(sel, plan.week_start, training | skip, sport, matches,
                                     first_day=first)  # fmt: skip
    start = max([mobility.FIRST_ORDER - 1, *(r.order for r, _ in rows)]) + 1
    for k, s in enumerate(new):
        row = PlanSessionRow(plan_id=plan.id, order=start + k, date=s.date, weekday=s.weekday,
                             template=s.template, estimated_min=s.estimated_min, removed=[],
                             length_min=s.length_min)  # fmt: skip
        session.add(row)
        await session.flush()
        for it in s.items:
            session.add(PlanItemRow(session_id=row.id, **store.item_columns(it)))
    return len(new)


@router.post("/plans/mobility-only", status_code=status.HTTP_201_CREATED)
async def mobility_only(body: MobilityOnlyBody, user: CurrentUser, session: Session):
    """TASK-022 "Mobility only" (one week). An empty week: a plan with only mobility sessions on
    the chosen days. A planned week: mobility sessions on its free chosen days; its strength
    sessions never change, logged (or past) mobility sessions are kept, the others replaced.
    The profile's settings are not changed (mobility in strength plans stays as chosen)."""
    from app.api.plans import _read as plan_read  # the plans module imports a lot

    w = await _week(session, user, body)
    if not w.adds:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail={"code": "NO_FREE_DAYS"})
    profile = await _profile(session, user)
    settings = _settings(body, profile)
    rules, cat = get_rules(), get_catalogue()
    if w.plan is None:
        inputs = await _inputs(session, user.id, profile, body.week_start)
        empty = PlanDraft(week_start=body.week_start, planner=MOBILITY_ONLY,
                          rules_version=rules.version, rules_hash=rules.content_hash,
                          catalogue_hash=cat.content_hash, inputs=inputs,
                          sessions=[])  # fmt: skip
        sel = mobility.selector_for(
            empty, rules, cat, settings,
            prev_items=await _previous_mobility(session, user.id, body.week_start),
        )  # fmt: skip
        new = mobility.rest_day_sessions(sel, body.week_start, set(), set(), set(),
                                         first_day=w.first)  # fmt: skip
        draft = empty.model_copy(update={"mobility_sessions": new})
        plan = await store.save_draft(session, user.id, draft,
                                      meta={"planner": MOBILITY_ONLY, "mobility_only": True,
                                            "mobility": {"settings": settings.model_dump(
                                                mode="json")}})  # fmt: skip
        plan.status = "active"
        plan.activated_at = datetime.now(UTC)
        await session.commit()
        return await plan_read(session, plan)
    items = {r.id: its for r, its in w.rows}
    for r in w.replace:  # unlogged, from today on: the rows and their items
        for it in items.get(r.id, []):
            await session.delete(it)
        await session.delete(r)
    await session.flush()
    plan = w.plan
    rows = await store.plan_rows(session, plan)
    draft = store.to_draft(plan, rows)
    await add_rest_day_sessions(session, plan, rows, draft, settings, w.first,
                                {r.date for r in w.keep})  # fmt: skip
    await session.commit()
    return await plan_read(session, plan)


async def take_over_mobility(session: AsyncSession, old: Plan, new: Plan) -> int:
    """TASK-022: a strength plan replaces a mobility-only week; the week's unlogged mobility
    sessions from today on move to the new plan's free days (logged ones stay with the old
    plan, which is then ended). Returns how many moved."""
    today = await clock.today_for(session, new.user_id)
    logged = await _logged_session_ids(session, old.id)
    new_rows = await store.plan_rows(session, new)
    busy = {r.date for r, _ in new_rows}
    order = max([mobility.FIRST_ORDER - 1, *(r.order for r, _ in new_rows)])
    moved = 0
    for r, _ in sorted(await store.plan_rows(session, old), key=lambda x: x[0].date):
        if r.length_min is None or r.id in logged or r.date < today or r.date in busy:
            continue
        order += 1
        r.plan_id, r.order = new.id, order
        busy.add(r.date)
        moved += 1
    return moved


# --- swapping a mobility item ----------------------------------------------------------------


class SwapRefusedError(Exception):
    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(message)


async def swap_mobility_item(
    session: AsyncSession,
    plan: Plan,
    rows: list,
    srow: PlanSessionRow,
    irow: PlanItemRow,
    exercise_id: str,
) -> None:
    """Replace a mobility item's exercise (the same slot in the week's sessions of the same
    template too), with the same kind (hold or dynamic) and dose. The next block weeks keep
    the choice (`user_swap`). The rest of the plan is unchanged."""
    rules, cat = get_rules(), get_catalogue()
    old, new = cat.get(irow.exercise_id), cat.get(exercise_id)
    if new is None:
        raise SwapRefusedError("UNKNOWN_EXERCISE", f"unknown exercise {exercise_id!r}")
    if old is None or new.mobility is None or old.mobility is None:
        raise SwapRefusedError("SWAP_NOT_ALLOWED", "not a mobility exercise")
    if new.mobility.kind != old.mobility.kind:
        raise SwapRefusedError("SWAP_NOT_ALLOWED", f"pick another {old.mobility.kind} item")
    draft = store.to_draft(plan, rows)
    from app.validator.checks import context_for

    ctx = context_for(draft, rules, cat)
    why = exclusion(new, "mobility", ctx, None)
    if why is not None:
        raise SwapRefusedError("SWAP_NOT_ALLOWED", f"{exercise_id} fails the filter {why!r}")
    if exercise_id == irow.exercise_id:
        return
    swap = Reason(code="user_swap").model_dump(mode="json")
    for s, items in rows:
        if s.template != srow.template:
            continue
        changed = False
        for it in items:
            if it.slot_id != irow.slot_id or it.block != "mobility":
                continue
            it.exercise_id = exercise_id
            it.reasons = [r for r in (it.reasons or []) if r.get("code") != "user_swap"] + [swap]
            it.explanation = None
            it.explanation_model = None
            it.explanation_prompt_version = None
            it.explanation_at = None
            changed = True
        if changed:
            await session.flush()
            plan_items = [store.row_item(i) for i in items]
            if store.is_mobility_session(s):
                seconds = sum(item_seconds(i, cat.get(i.exercise_id), rules) for i in plan_items)
            else:
                seconds = session_seconds(plan_items, cat, rules,
                                          (plan.inputs or {}).get("max_session_min"))  # fmt: skip
                seconds *= (plan.inputs or {}).get("time_factor") or 1.0  # TASK-026
            s.estimated_min = round(seconds / 60, 1)
