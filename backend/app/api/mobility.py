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
from datetime import timedelta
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
from app.plans.schema import Reason
from app.plans.tables import Plan, PlanItemRow, PlanSessionRow
from app.profiles.tables import Profile
from app.profiles.users import CurrentUser, current_user, default_profile
from app.rules import get_rules
from app.tracking.tables import MobilityCheck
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


class AddBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    settings: MobilitySettings | None = None  # default: the profile's (turned on)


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


async def _previous_mobility(session: AsyncSession, plan: Plan) -> list:
    """Last week's mobility items (progression), from the user's plan of the week before."""
    prev = await session.scalar(
        select(Plan)
        .where(
            Plan.user_id == plan.user_id,
            Plan.week_start == plan.week_start - timedelta(days=7),
            Plan.status.in_(("active", "done", "ended")),
        )
        .order_by(Plan.id.desc())
        .limit(1)
    )
    if prev is None:
        return []
    return mobility.mobility_items(store.to_draft(prev, await store.plan_rows(session, prev)))


@router.post("/plans/{plan_id}/mobility")
async def add_mobility_to_week(plan_id: int, body: AddBody, user: CurrentUser, session: Session):
    """Rest-day mobility sessions for this week, from today on, on days without a training
    session or a mobility session. The plan's training sessions and logs are not touched."""
    from app.api.plans import _read as plan_read  # the plans module imports a lot

    plan = await _plan(session, user, plan_id)
    if plan.status not in ("active", "draft"):
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "PLAN_NOT_CURRENT"})
    today = await clock.today_for(session, user.id)
    if plan.week_start + timedelta(days=6) < today:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "WEEK_OVER"})
    profile = await _profile(session, user)
    settings = body.settings or settings_of(profile)
    settings = settings.model_copy(update={"enabled": True})
    if body.settings is not None or not profile.mobility:
        profile.mobility = settings.model_dump(mode="json")  # one set of settings
    rows = await store.plan_rows(session, plan)
    draft = store.to_draft(plan, rows)
    rules, cat = get_rules(), get_catalogue()
    sel = mobility.selector_for(
        draft, rules, cat, settings, prev_items=await _previous_mobility(session, plan)
    )
    for it in mobility.mobility_items(draft):  # the week's own mobility counts for variety
        ex = cat.get(it.exercise_id)
        if ex is not None:
            sel.week_used[sel.family(ex)] += 1
    training, sport, matches = mobility.week_days(draft)
    taken = {s.date for s in draft.mobility_sessions}
    first = max(today, plan.week_start)
    new = mobility.rest_day_sessions(sel, plan.week_start, training | taken, sport, matches,
                                     first_day=first)  # fmt: skip
    start = max((s.order for s, _ in rows), default=0) + 1
    start = max(start, mobility.FIRST_ORDER + len(draft.mobility_sessions))
    for k, s in enumerate(new):
        row = PlanSessionRow(plan_id=plan.id, order=start + k, date=s.date, weekday=s.weekday,
                             template=s.template, estimated_min=s.estimated_min, removed=[],
                             length_min=s.length_min)  # fmt: skip
        session.add(row)
        await session.flush()
        for it in s.items:
            session.add(PlanItemRow(session_id=row.id, **store.item_columns(it)))
    await session.commit()
    return await plan_read(session, plan)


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
            s.estimated_min = round(seconds / 60, 1)
