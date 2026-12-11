"""Training: session logging, sets, history and activity days (TASK-010).

- One session `in_progress` per user; only plan sessions dated today or earlier can be started.
- Sets are idempotent on a client-generated `client_id`: a retried request never logs twice.
- Loads must be achievable for the exercise's load type with the plan's setup (the validator's
  `achievable_loads`), or null for bodyweight.
- Pain flags are health data: refused without health consent.
"""

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.db import get_async_session
from app.exercises import get_catalogue
from app.plans.schema import Capabilities
from app.plans.tables import Plan, PlanItemRow, PlanSessionRow
from app.profiles.tables import Profile
from app.profiles.users import CurrentUser, current_user
from app.tracking.history import last_completed_date
from app.tracking.tables import SPORTS, ActivityLog, PainFlag, SessionLog, SetLog
from app.validator.rules_math import LOADED, achievable_loads

router = APIRouter(tags=["training"], dependencies=[Depends(current_user)])
Session = Annotated[AsyncSession, Depends(get_async_session)]

Rir = Annotated[int, Field(ge=0, le=3)]  # 3 = "3+"
Reps = Annotated[int, Field(ge=1, le=100)]
Seconds = Annotated[int, Field(ge=1, le=600)]
Load = Annotated[float, Field(ge=0, le=500)]


def _error(code: int, detail: object) -> HTTPException:
    return HTTPException(code, detail=detail)


# --- schemas ----------------------------------------------------------------------------------


class StartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_session_id: int


class SetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_id: str = Field(min_length=1, max_length=64)
    plan_item_id: int
    reps: Reps | None = None
    seconds: Seconds | None = None
    load_kg: Load | None = None
    rir: Rir | None = None

    @model_validator(mode="after")
    def _one_measure(self) -> "SetBody":
        if (self.reps is None) == (self.seconds is None):
            raise ValueError("give either reps or seconds")
        return self


class SetPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reps: Reps | None = None
    seconds: Seconds | None = None
    load_kg: Load | None = None
    rir: Rir | None = None


class FinishBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effort: int | None = Field(default=None, ge=1, le=10)
    note: str | None = Field(default=None, max_length=500)
    pain: list[str] = Field(default=[], max_length=30)
    # TASK-021: the optional one-tap feeling after a mobility session
    feeling: Literal["looser", "same", "tighter"] | None = None


class SetRead(BaseModel):
    id: int
    client_id: str
    plan_item_id: int | None
    exercise_id: str
    name: str
    set_index: int
    reps: int | None
    seconds: int | None
    load_kg: float | None
    rir: int | None
    logged_at: datetime
    warning: Literal["extra_set"] | None = None


class SessionRead(BaseModel):
    id: int
    plan_id: int | None
    plan_session_id: int | None
    template: str | None
    date: date
    status: str
    started_at: datetime
    finished_at: datetime | None
    effort: int | None
    note: str | None
    sets: list[SetRead]
    pain: list[str]  # pain-flagged exercise ids (only with consent)
    sets_prescribed: int
    kind: Literal["training", "mobility"] = "training"  # TASK-021
    feeling: str | None = None


class SessionSummary(BaseModel):
    id: int
    plan_id: int | None
    plan_session_id: int | None
    template: str | None
    date: date
    status: str
    started_at: datetime
    finished_at: datetime | None
    duration_min: int | None
    effort: int | None
    sets_done: int
    sets_prescribed: int
    kind: Literal["training", "mobility"] = "training"  # TASK-021
    feeling: str | None = None


class ExerciseSessionRead(BaseModel):
    session_log_id: int
    date: date
    sets: list[SetRead]
    best: SetRead | None
    estimate: float | None  # best set's estimated 1RM (kg, Epley) or best reps / seconds


class ExerciseHistoryRead(BaseModel):
    exercise_id: str
    sessions: list[ExerciseSessionRead]  # newest first, at most 10
    best: SetRead | None
    trend: Literal["up", "flat", "down"] | None


class HistorySummary(BaseModel):
    last_completed_date: date | None
    last_loads: dict[str, float]  # exercise id -> last load used (prefill)


class ActivityBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    sport: Literal["climbing", "running", "cycling", "other"]
    intensity: int = Field(ge=1, le=3)
    minutes: int | None = Field(default=None, ge=1, le=1440)


class ActivityRead(BaseModel):
    id: int
    date: date
    sport: str
    intensity: int
    minutes: int | None


assert set(SPORTS) == {"climbing", "running", "cycling", "other"}


# --- helpers ----------------------------------------------------------------------------------


def _name(exercise_id: str) -> str:
    ex = get_catalogue().get(exercise_id)
    return ex.name if ex else exercise_id


def _set_read(row: SetLog, prescribed: int | None = None) -> SetRead:
    return SetRead(
        id=row.id,
        client_id=row.client_id,
        plan_item_id=row.plan_item_id,
        exercise_id=row.exercise_id,
        name=_name(row.exercise_id),
        set_index=row.set_index,
        reps=row.reps,
        seconds=row.seconds,
        load_kg=row.load_kg,
        rir=row.rir,
        logged_at=row.logged_at,
        warning="extra_set" if prescribed is not None and row.set_index > prescribed else None,
    )


async def _owned_log(session: AsyncSession, user: CurrentUser, log_id: int) -> SessionLog:
    log = await session.get(SessionLog, log_id)
    if log is None or log.user_id != user.id:
        raise _error(status.HTTP_404_NOT_FOUND, "session not found")
    return log


async def _owned_set(
    session: AsyncSession, user: CurrentUser, set_id: int
) -> tuple[SetLog, SessionLog]:
    row = await session.get(SetLog, set_id)
    if row is None:
        raise _error(status.HTTP_404_NOT_FOUND, "set not found")
    log = await session.get(SessionLog, row.session_log_id)
    if log is None or log.user_id != user.id:
        raise _error(status.HTTP_404_NOT_FOUND, "set not found")
    return row, log


async def _consent(session: AsyncSession, user: CurrentUser) -> bool:
    profile = await session.get(Profile, user.id)
    return profile is not None and profile.health_consent_at is not None


async def _items(session: AsyncSession, plan_session_id: int | None) -> list[PlanItemRow]:
    if plan_session_id is None:
        return []
    return list(
        (
            await session.scalars(
                select(PlanItemRow)
                .where(PlanItemRow.session_id == plan_session_id)
                .order_by(PlanItemRow.order, PlanItemRow.id)
            )
        ).all()
    )


async def _capabilities(session: AsyncSession, log: SessionLog) -> Capabilities:
    plan = await session.get(Plan, log.plan_id) if log.plan_id else None
    if plan is None:
        return Capabilities(equipment=[], support=None)
    return Capabilities.model_validate(plan.inputs.get("capabilities", {"equipment": []}))


def _check_values(
    item: PlanItemRow, caps: Capabilities, reps: int | None, seconds: int | None, load: float | None
) -> None:
    """Measure, ranges and load (§8.1 achievable loads, like the validator's `check_loads`)."""
    ex = get_catalogue().get(item.exercise_id)
    by_seconds = item.role == "finisher" or (ex is not None and ex.measure == "seconds")
    if by_seconds and seconds is None:
        raise _error(422, {"code": "SECONDS_REQUIRED", "message": "this exercise is timed"})
    if not by_seconds and reps is None:
        raise _error(422, {"code": "REPS_REQUIRED", "message": "this exercise counts reps"})
    if load is None:
        return
    load_type = ex.load if ex else "bodyweight"
    loads = achievable_loads(caps, load_type) if load_type in LOADED else None
    if not loads:
        raise _error(422, {"code": "LOAD_NOT_ALLOWED", "message": f"no load for {load_type}"})
    if not any(abs(load - x) < 1e-6 for x in loads):
        raise _error(
            422,
            {
                "code": "LOAD_NOT_ACHIEVABLE",
                "message": f"{load:g} kg is not achievable with this setup",
                "loads": loads,
            },
        )


async def _renumber(session: AsyncSession, log_id: int, item_id: int | None) -> None:
    rows = (
        await session.scalars(
            select(SetLog)
            .where(SetLog.session_log_id == log_id, SetLog.plan_item_id == item_id)
            .order_by(SetLog.set_index, SetLog.id)
        )
    ).all()
    for i, row in enumerate(rows, start=1):
        if row.set_index != i:
            row.set_index = i
            await session.flush()


async def _session_read(session: AsyncSession, user: CurrentUser, log: SessionLog) -> SessionRead:
    items = await _items(session, log.plan_session_id)
    prescribed = {i.id: i.sets for i in items}
    sets = (
        await session.scalars(
            select(SetLog)
            .where(SetLog.session_log_id == log.id)
            .order_by(SetLog.logged_at, SetLog.id)
        )
    ).all()
    pain: list[str] = []
    if await _consent(session, user):
        pain = list(
            (
                await session.scalars(
                    select(PainFlag.exercise_id).where(PainFlag.session_log_id == log.id)
                )
            ).all()
        )
    template = None
    if log.plan_session_id:
        ps = await session.get(PlanSessionRow, log.plan_session_id)
        template = ps.template if ps else None
    return SessionRead(
        id=log.id,
        plan_id=log.plan_id,
        plan_session_id=log.plan_session_id,
        template=template,
        date=log.date,
        status=log.status,
        started_at=log.started_at,
        finished_at=log.finished_at,
        effort=log.effort,
        note=log.note,
        sets=[_set_read(s, prescribed.get(s.plan_item_id)) for s in sets],
        pain=sorted(pain),
        sets_prescribed=sum(prescribed.values()),
        kind=log.kind or "training",  # type: ignore[arg-type]
        feeling=log.feeling,
    )


# --- sessions ---------------------------------------------------------------------------------


@router.post("/sessions/start", status_code=status.HTTP_201_CREATED, response_model=SessionRead)
async def start_session(body: StartBody, user: CurrentUser, session: Session) -> SessionRead:
    """Start logging a session of the active plan, dated today or earlier."""
    ps = await session.get(PlanSessionRow, body.plan_session_id)
    plan = await session.get(Plan, ps.plan_id) if ps else None
    if ps is None or plan is None or plan.user_id != user.id:
        raise _error(status.HTTP_404_NOT_FOUND, "plan session not found")
    if plan.status != "active":
        raise _error(status.HTTP_409_CONFLICT, {"code": "PLAN_NOT_ACTIVE"})
    today = await clock.today_for(session, user.id)  # TASK-017: the user's day
    if ps.date > today:
        raise _error(422, {"code": "SESSION_IN_FUTURE", "date": ps.date.isoformat()})
    current = await session.scalar(
        select(SessionLog).where(SessionLog.user_id == user.id, SessionLog.status == "in_progress")
    )
    if current is not None:
        raise _error(status.HTTP_409_CONFLICT, {"code": "SESSION_IN_PROGRESS", "id": current.id})
    done = await session.scalar(
        select(SessionLog.id).where(
            SessionLog.plan_session_id == ps.id, SessionLog.status == "completed"
        )
    )
    if done is not None:
        raise _error(status.HTTP_409_CONFLICT, {"code": "SESSION_ALREADY_LOGGED", "id": done})
    log = SessionLog(
        user_id=user.id,
        plan_id=plan.id,
        plan_session_id=ps.id,
        date=today,
        started_at=datetime.now(UTC),
        status="in_progress",
        kind="mobility" if ps.length_min is not None else "training",  # TASK-021
    )
    session.add(log)
    await session.commit()
    return await _session_read(session, user, log)


@router.get("/sessions/current", response_model=SessionRead)
async def current_session(user: CurrentUser, session: Session) -> SessionRead:
    log = await session.scalar(
        select(SessionLog).where(SessionLog.user_id == user.id, SessionLog.status == "in_progress")
    )
    if log is None:
        raise _error(status.HTTP_404_NOT_FOUND, "NO_SESSION_IN_PROGRESS")
    return await _session_read(session, user, log)


@router.post("/sessions/{log_id}/finish", response_model=SessionRead)
async def finish_session(
    log_id: int, body: FinishBody, user: CurrentUser, session: Session
) -> SessionRead:
    """Complete the session: overall effort, a note and pain flags (health data, consent)."""
    log = await _owned_log(session, user, log_id)
    if log.status != "in_progress":
        raise _error(status.HTTP_409_CONFLICT, {"code": "SESSION_NOT_IN_PROGRESS"})
    pain = sorted(set(body.pain))
    if pain:
        if not await _consent(session, user):
            raise _error(status.HTTP_403_FORBIDDEN, {"code": "HEALTH_CONSENT_REQUIRED"})
        allowed = {i.exercise_id for i in await _items(session, log.plan_session_id)} | set(
            (
                await session.scalars(
                    select(SetLog.exercise_id).where(SetLog.session_log_id == log.id)
                )
            ).all()
        )
        unknown = [e for e in pain if e not in allowed]
        if unknown:
            raise _error(422, {"code": "PAIN_EXERCISE_NOT_IN_SESSION", "exercises": unknown})
        for exercise_id in pain:
            session.add(
                PainFlag(
                    user_id=user.id, exercise_id=exercise_id, session_log_id=log.id, date=log.date
                )
            )
    log.status = "completed"
    log.finished_at = datetime.now(UTC)
    log.effort = body.effort
    log.note = (body.note or "").strip() or None
    if body.feeling is not None and log.kind == "mobility":  # TASK-021
        log.feeling = body.feeling
    await session.commit()
    return await _session_read(session, user, log)


@router.post("/sessions/{log_id}/abandon", response_model=SessionRead)
async def abandon_session(log_id: int, user: CurrentUser, session: Session) -> SessionRead:
    """Stop without completing: the sets are kept but don't count for progression."""
    log = await _owned_log(session, user, log_id)
    if log.status != "in_progress":
        raise _error(status.HTTP_409_CONFLICT, {"code": "SESSION_NOT_IN_PROGRESS"})
    log.status = "abandoned"
    log.finished_at = datetime.now(UTC)
    await session.commit()
    return await _session_read(session, user, log)


# --- sets -------------------------------------------------------------------------------------


@router.post("/sessions/{log_id}/sets", status_code=status.HTTP_201_CREATED, response_model=SetRead)
async def log_set(
    log_id: int, body: SetBody, user: CurrentUser, session: Session, response: Response
) -> SetRead:
    """Log the next set of an item (the server assigns `set_index`). Idempotent: the same
    `client_id` returns the set already logged (200) instead of logging it twice."""
    log = await _owned_log(session, user, log_id)
    existing = await session.scalar(
        select(SetLog).where(SetLog.session_log_id == log.id, SetLog.client_id == body.client_id)
    )
    item = await session.get(PlanItemRow, body.plan_item_id)
    if item is None or item.session_id != log.plan_session_id:
        raise _error(422, {"code": "ITEM_NOT_IN_SESSION"})
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return _set_read(existing, item.sets)
    if log.status != "in_progress":
        raise _error(status.HTTP_409_CONFLICT, {"code": "SESSION_NOT_IN_PROGRESS"})
    _check_values(item, await _capabilities(session, log), body.reps, body.seconds, body.load_kg)
    last = await session.scalar(
        select(func.max(SetLog.set_index)).where(
            SetLog.session_log_id == log.id, SetLog.plan_item_id == item.id
        )
    )
    row = SetLog(
        session_log_id=log.id,
        plan_item_id=item.id,
        exercise_id=item.exercise_id,
        set_index=(last or 0) + 1,
        reps=body.reps,
        seconds=body.seconds,
        load_kg=body.load_kg,
        rir=body.rir,
        client_id=body.client_id,
        logged_at=datetime.now(UTC),
    )
    session.add(row)
    await session.commit()
    return _set_read(row, item.sets)


async def _edit(session: AsyncSession, row: SetLog, log: SessionLog, body: SetPatch) -> SetRead:
    data = body.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(row, key, value)
    item = await session.get(PlanItemRow, row.plan_item_id) if row.plan_item_id else None
    if item is not None:
        if row.reps is not None and row.seconds is not None:
            raise _error(422, {"code": "ONE_MEASURE", "message": "either reps or seconds"})
        _check_values(item, await _capabilities(session, log), row.reps, row.seconds, row.load_kg)
    _changed(log)
    await session.commit()
    return _set_read(row, item.sets if item else None)


async def _delete(session: AsyncSession, row: SetLog, log: SessionLog) -> None:
    item_id = row.plan_item_id
    await session.delete(row)
    await session.flush()
    await _renumber(session, log.id, item_id)
    _changed(log)
    await session.commit()


def _changed(log: SessionLog) -> None:
    """TASK-017: a finished session changed afterwards (plans made earlier show a note)."""
    if log.status != "in_progress":
        log.changed_at = datetime.now(UTC)


@router.patch("/sets/{set_id}", response_model=SetRead)
async def edit_set(set_id: int, body: SetPatch, user: CurrentUser, session: Session) -> SetRead:
    """Fix reps / seconds, load or RIR (also after the session is finished)."""
    row, log = await _owned_set(session, user, set_id)
    return await _edit(session, row, log, body)


@router.delete("/sets/{set_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_set(set_id: int, user: CurrentUser, session: Session) -> None:
    """Remove a set; the item's remaining sets are renumbered 1..n."""
    row, log = await _owned_set(session, user, set_id)
    await _delete(session, row, log)


# TASK-017: the same by the set's `client_id`, for the offline queue (the client may not know
# the server id yet). Replaying is safe: an edit sets the same values again, and deleting a set
# that is already gone is a no-op (204).


async def _by_client(
    session: AsyncSession, user: CurrentUser, log_id: int, client_id: str
) -> tuple[SetLog | None, SessionLog]:
    log = await _owned_log(session, user, log_id)
    row = await session.scalar(
        select(SetLog).where(SetLog.session_log_id == log.id, SetLog.client_id == client_id)
    )
    return row, log


@router.patch("/sessions/{log_id}/sets/by-client/{client_id}", response_model=SetRead)
async def edit_set_by_client(
    log_id: int, client_id: str, body: SetPatch, user: CurrentUser, session: Session
) -> SetRead:
    row, log = await _by_client(session, user, log_id, client_id)
    if row is None:
        raise _error(status.HTTP_404_NOT_FOUND, {"code": "SET_NOT_FOUND"})
    return await _edit(session, row, log, body)


@router.delete(
    "/sessions/{log_id}/sets/by-client/{client_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_set_by_client(
    log_id: int, client_id: str, user: CurrentUser, session: Session
) -> None:
    row, log = await _by_client(session, user, log_id, client_id)
    if row is not None:
        await _delete(session, row, log)


# --- history ----------------------------------------------------------------------------------


@router.get("/history/summary", response_model=HistorySummary)
async def history_summary(user: CurrentUser, session: Session) -> HistorySummary:
    """For the forms: the last completed session's date and the last load per exercise."""
    rows = await session.execute(
        select(SetLog.exercise_id, SetLog.load_kg)
        .join(SessionLog, SessionLog.id == SetLog.session_log_id)
        .where(SessionLog.user_id == user.id, SetLog.load_kg.is_not(None))
        .order_by(SetLog.logged_at, SetLog.id)
    )
    loads = {e: kg for e, kg in rows.all()}  # the newest wins
    return HistorySummary(
        last_completed_date=await last_completed_date(session, user.id), last_loads=loads
    )


@router.get("/history/sessions", response_model=list[SessionSummary])
async def history_sessions(
    user: CurrentUser, session: Session, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[SessionSummary]:
    """Past sessions (completed and abandoned), newest first."""
    logs = (
        await session.scalars(
            select(SessionLog)
            .where(SessionLog.user_id == user.id, SessionLog.status != "in_progress")
            .order_by(SessionLog.date.desc(), SessionLog.id.desc())
            .limit(limit)
        )
    ).all()
    if not logs:
        return []
    ids = [log.id for log in logs]
    done = dict(
        (
            await session.execute(
                select(SetLog.session_log_id, func.count())
                .where(SetLog.session_log_id.in_(ids))
                .group_by(SetLog.session_log_id)
            )
        ).all()
    )
    ps_ids = [log.plan_session_id for log in logs if log.plan_session_id]
    templates = dict(
        (
            await session.execute(
                select(PlanSessionRow.id, PlanSessionRow.template).where(
                    PlanSessionRow.id.in_(ps_ids)
                )
            )
        ).all()
    )
    prescribed = dict(
        (
            await session.execute(
                select(PlanItemRow.session_id, func.sum(PlanItemRow.sets))
                .where(PlanItemRow.session_id.in_(ps_ids))
                .group_by(PlanItemRow.session_id)
            )
        ).all()
    )
    out = []
    for log in logs:
        duration = None
        if log.finished_at and log.started_at:
            duration = max(0, round((log.finished_at - log.started_at).total_seconds() / 60))
        out.append(
            SessionSummary(
                id=log.id,
                plan_id=log.plan_id,
                plan_session_id=log.plan_session_id,
                template=templates.get(log.plan_session_id),
                date=log.date,
                status=log.status,
                started_at=log.started_at,
                finished_at=log.finished_at,
                duration_min=duration,
                effort=log.effort,
                sets_done=done.get(log.id, 0),
                sets_prescribed=int(prescribed.get(log.plan_session_id) or 0),
                kind=log.kind or "training",  # type: ignore[arg-type]
                feeling=log.feeling,
            )
        )
    return out


@router.get("/history/sessions/{log_id}", response_model=SessionRead)
async def history_session(log_id: int, user: CurrentUser, session: Session) -> SessionRead:
    return await _session_read(session, user, await _owned_log(session, user, log_id))


def _estimate(s: SetLog) -> float:
    """Epley estimate for loaded sets; otherwise reps (or seconds)."""
    if s.load_kg and s.reps:
        return round(s.load_kg * (1 + s.reps / 30), 1)
    return float(s.reps or s.seconds or 0)


@router.get("/history/exercises/{exercise_id}", response_model=ExerciseHistoryRead)
async def history_exercise(
    exercise_id: str, user: CurrentUser, session: Session
) -> ExerciseHistoryRead:
    """The last 10 completed sessions with this exercise: sets, best set and a trend."""
    rows = (
        await session.execute(
            select(SetLog, SessionLog)
            .join(SessionLog, SessionLog.id == SetLog.session_log_id)
            .where(
                SessionLog.user_id == user.id,
                SessionLog.status == "completed",
                SetLog.exercise_id == exercise_id,
            )
            .order_by(SessionLog.date.desc(), SessionLog.id.desc(), SetLog.set_index)
        )
    ).all()
    grouped: dict[int, list[SetLog]] = defaultdict(list)
    dates: dict[int, date] = {}
    for s, log in rows:
        grouped[log.id].append(s)
        dates[log.id] = log.date
    sessions = []
    for log_id in list(grouped)[:10]:
        sets = grouped[log_id]
        best = max(sets, key=lambda s: (_estimate(s), s.id))
        sessions.append(
            ExerciseSessionRead(
                session_log_id=log_id,
                date=dates[log_id],
                sets=[_set_read(s) for s in sets],
                best=_set_read(best),
                estimate=_estimate(best),
            )
        )
    best_all = max(
        (s for sess in sessions for s in sess.sets),
        key=lambda s: (
            (s.load_kg or 0) * (1 + (s.reps or 0) / 30) + (s.reps or s.seconds or 0) / 1000
        ),
        default=None,
    )
    trend = None
    if len(sessions) >= 2:
        new, old = sessions[0].estimate or 0, sessions[min(2, len(sessions) - 1)].estimate or 0
        trend = "up" if new > old * 1.01 else "down" if new < old * 0.99 else "flat"
    return ExerciseHistoryRead(
        exercise_id=exercise_id, sessions=sessions, best=best_all, trend=trend
    )


# --- activities -------------------------------------------------------------------------------


def _activity(a: ActivityLog) -> ActivityRead:
    return ActivityRead(
        id=a.id, date=a.date, sport=a.sport, intensity=a.intensity, minutes=a.minutes
    )


@router.post("/activities", status_code=status.HTTP_201_CREATED, response_model=ActivityRead)
async def add_activity(body: ActivityBody, user: CurrentUser, session: Session) -> ActivityRead:
    """Another sport on a day (§7); planned days up to two weeks ahead are allowed."""
    if body.date > await clock.today_for(session, user.id) + timedelta(days=14):
        raise _error(422, {"code": "DATE_TOO_FAR", "message": "at most two weeks ahead"})
    row = ActivityLog(user_id=user.id, **body.model_dump())
    session.add(row)
    await session.commit()
    return _activity(row)


@router.get("/activities", response_model=list[ActivityRead])
async def list_activities(
    user: CurrentUser,
    session: Session,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
) -> list[ActivityRead]:
    today = await clock.today_for(session, user.id)
    start = from_ or today - timedelta(days=30)
    end = to or today + timedelta(days=14)
    rows = await session.scalars(
        select(ActivityLog)
        .where(ActivityLog.user_id == user.id, ActivityLog.date >= start, ActivityLog.date <= end)
        .order_by(ActivityLog.date, ActivityLog.id)
    )
    return [_activity(a) for a in rows]


@router.delete("/activities/{activity_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_activity(activity_id: int, user: CurrentUser, session: Session) -> None:
    row = await session.get(ActivityLog, activity_id)
    if row is None or row.user_id != user.id:
        raise _error(status.HTTP_404_NOT_FOUND, "activity not found")
    await session.execute(delete(ActivityLog).where(ActivityLog.id == activity_id))
    await session.commit()
