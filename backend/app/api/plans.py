"""Weekly plans: generate (RulePlanner + validator), list, activate, swap, delete."""

import math
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.api import mobility as mobility_api
from app.api.blocks import PlanOptions, check_goal_fields, check_setup
from app.config import get_settings
from app.db import get_async_session
from app.exercises import get_catalogue
from app.explain import llm as explain_llm
from app.explain.templates import sentence
from app.llm_gateway import client as llm_client
from app.llm_gateway.prompts import load_prompt
from app.planner import goal_suggest
from app.planner.base import InvalidRequest, PlanRejected
from app.planner.goal_suggest import SuggestResult
from app.planner.outline_call import meta_json
from app.plans import jobs, store
from app.plans import status as plan_status
from app.plans.schema import PlanDraft, PlanItem, PlanSession, RemovedSlot
from app.plans.service import (
    PlanInvalid,
    SwapRefused,
    plan_for_goal,
    swap,
)
from app.plans.tables import Plan, PlanItemRow, PlanSessionRow
from app.profiles.tables import Profile, User
from app.profiles.users import CurrentUser, current_user, default_profile
from app.rules import get_rules
from app.tracking.tables import SessionLog, SetLog
from app.validator.rules_math import fixed_blocks

router = APIRouter(tags=["plans"], dependencies=[Depends(current_user)])
Session = Annotated[AsyncSession, Depends(get_async_session)]


class GenerateBody(PlanOptions):
    """The Plan sheet, length "one week" (TASK-014): the goal + the form."""


def require_test_admin(user: User, test_skip_break: bool) -> None:
    """The "plan as if trained recently" test toggle is for admins only."""
    if test_skip_break and not user.is_superuser:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "ADMIN_ONLY"})


class SuggestBody(BaseModel):
    """The Plan sheet's "Describe your goal" + Suggest (TASK-014 D)."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=3, max_length=1000)
    form: dict[str, Any] = {}  # the sheet's current values (goal_id, sessions, minutes, days)


class ExplainRead(BaseModel):
    text: str
    source: Literal["llm", "template"]
    model: str | None = None


class SwapBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise_id: str = Field(min_length=1, max_length=64)


# --- read model ---------------------------------------------------------------------------


class ReasonRead(BaseModel):
    code: str
    params: dict[str, str]
    sentence: str


class CandidateRead(BaseModel):
    exercise_id: str
    name: str
    score: float
    parts: dict[str, float]


class ItemRead(PlanItem):
    model_config = ConfigDict(extra="ignore")

    id: int
    name: str
    unilateral: bool
    measure: str
    reasons_text: list[ReasonRead]
    candidates_named: list[CandidateRead]


class BlockRead(BaseModel):
    name: Literal["warmup", "cooldown"]
    duration_sec: int


class SessionRead(BaseModel):
    id: int
    order: int
    date: date
    weekday: str
    template: str
    estimated_min: float
    fixed_blocks: list[BlockRead]
    items: list[ItemRead]
    removed: list[RemovedSlot]
    # TASK-010: the session's log, if any (completed wins over in progress; abandoned is ignored)
    log_id: int | None = None
    log_status: Literal["in_progress", "completed"] | None = None
    # TASK-011: LLMPlanner sessions have a title and a focus
    title: str | None = None
    focus: str | None = None
    # TASK-021: `mobility` = a rest-day mobility session (M1 / M2) with its chosen length
    kind: Literal["training", "mobility"] = "training"
    length_min: int | None = None


class PlanRead(BaseModel):
    id: int
    status: str
    # TASK-022: set by activation when this plan replaced a mobility-only week (a notice)
    replaced_mobility_only: bool = False
    # TASK-017: what the app shows (draft | planned | active | done | ended | archived)
    state: str = "draft"
    # TASK-017: a set of the week before was edited or deleted after this plan was made
    logs_changed: bool = False
    week_start: date
    planner: str
    rules_version: str
    created_at: datetime
    activated_at: datetime | None
    setup_id: int | None
    setup_name: str | None = None  # TASK-026: the subtitle's setup
    inputs: dict[str, Any]
    modifier: dict[str, Any] | None
    volume: dict[str, Any]
    warnings: list[dict[str, Any]]
    sessions: list[SessionRead]
    block_id: int | None = None  # TASK-011: the week of an LLMPlanner block
    week_index: int | None = None
    # TASK-024: the rules version of the block's first week (None: not in a block)
    block_rules_version: str | None = None
    planner_meta: dict[str, Any] | None = None
    logged_sessions: int = 0  # session logs that deleting the plan would delete
    logged_sets: int = 0


class PlanListItem(BaseModel):
    id: int
    status: str
    state: str = "draft"  # TASK-017: see PlanRead.state
    week_start: date
    planner: str
    created_at: datetime
    goal_mode: str
    goal_id: str | None = None  # TASK-015: the header shows the goal; None for old plans
    sessions: int
    block_id: int | None = None
    week_index: int | None = None
    logged_sessions: int = 0
    logged_sets: int = 0
    # TASK-016 (the Plan page's "This week" card): planned sessions with a completed log, and
    # the week's last planned training day
    completed_sessions: int = 0
    last_day: date | None = None


def _fixed_blocks(max_session_min: int | None = None) -> list[BlockRead]:
    """Warm-up and cool-down; a short session (0.4.0) has the short warm-up."""
    blocks = fixed_blocks(get_rules(), max_session_min)
    return [BlockRead(name=name, duration_sec=sec) for name, sec in blocks.items()]


async def _read(session: AsyncSession, plan: Plan) -> PlanRead:
    rules, cat = get_rules(), get_catalogue()
    rows = await store.plan_rows(session, plan)
    blocks = _fixed_blocks((plan.inputs or {}).get("max_session_min"))
    logs: dict[int, tuple[int, str]] = {}
    for log_id, ps_id, log_status in await session.execute(
        select(SessionLog.id, SessionLog.plan_session_id, SessionLog.status)
        .where(
            SessionLog.plan_session_id.in_([s.id for s, _ in rows]),
            SessionLog.status.in_(("in_progress", "completed")),
        )
        .order_by(SessionLog.id)
    ):
        if logs.get(ps_id, (0, ""))[1] != "completed":
            logs[ps_id] = (log_id, log_status)
    sessions = []
    for s, items in rows:
        mobility_day = store.is_mobility_session(s)
        read_items = []
        for row in items:
            item = store.row_item(row)
            ex = cat.get(item.exercise_id)
            read_items.append(
                ItemRead(
                    **item.model_dump(),
                    id=row.id,
                    name=ex.name if ex else item.exercise_id,
                    unilateral=ex.unilateral if ex else False,
                    measure=ex.measure if ex else "reps",
                    reasons_text=[
                        ReasonRead(
                            code=r.code, params=r.params, sentence=sentence(rules, r.code, r.params)
                        )
                        for r in item.reasons
                    ],  # fmt: skip
                    candidates_named=[
                        CandidateRead(
                            exercise_id=c.exercise_id,
                            name=(
                                cat.get(c.exercise_id).name
                                if cat.get(c.exercise_id)
                                else c.exercise_id
                            ),
                            score=c.score,
                            parts=c.parts,
                        )  # fmt: skip
                        for c in item.candidates
                    ],
                )
            )
        sessions.append(
            SessionRead(
                id=s.id,
                order=s.order,
                date=s.date,
                weekday=s.weekday,
                template=s.template,
                estimated_min=s.estimated_min,
                # TASK-021: a mobility part replaces the cool-down; a rest-day session has none
                fixed_blocks=(
                    []
                    if mobility_day
                    else [
                        b
                        for b in blocks
                        if b.name != "cooldown" or not any(i.block == "mobility" for i in items)
                    ]
                ),
                items=read_items,
                removed=[RemovedSlot.model_validate(r) for r in s.removed],
                log_id=logs.get(s.id, (None, None))[0],
                log_status=logs.get(s.id, (None, None))[1],
                title=s.title,
                focus=s.focus,
                kind="mobility" if mobility_day else "training",
                length_min=s.length_min,
            )
        )
    today = await clock.today_for(session, plan.user_id)
    training = {s.id for s, _ in rows if not store.is_mobility_session(s)}  # TASK-021
    completed = sum(1 for k, (_, st) in logs.items() if st == "completed" and k in training)
    return PlanRead(
        id=plan.id,
        status=plan.status,
        state=plan_status.state(plan.status, plan.week_start, today, len(training), completed),
        logs_changed=await _logs_changed(session, plan),
        week_start=plan.week_start,
        planner=plan.planner,
        rules_version=plan.rules_version,
        created_at=plan.created_at,
        activated_at=plan.activated_at,
        setup_id=plan.setup_id,
        setup_name=await store.setup_name(session, plan.setup_id),
        inputs=plan.inputs,
        modifier=plan.modifier,
        volume=plan.volume,
        warnings=plan.warnings,
        block_id=plan.block_id,
        week_index=plan.week_index,
        block_rules_version=await _block_rules_version(session, plan),
        planner_meta=plan.planner_meta,
        **(await _log_counts(session, [plan.id])).get(plan.id, {}),
        sessions=sessions,
    )


async def _block_rules_version(session: AsyncSession, plan: Plan) -> str | None:
    """TASK-024: the rules version the block's first week was planned with (the plan page says
    so when this week used another one)."""
    if plan.block_id is None:
        return None
    first = await session.scalar(
        select(Plan.rules_version)
        .where(Plan.block_id == plan.block_id, Plan.user_id == plan.user_id)
        .order_by(Plan.week_index.asc().nulls_last(), Plan.week_start, Plan.id)
        .limit(1)
    )
    return first or plan.rules_version


async def _owned(session: AsyncSession, user: User, plan_id: int) -> Plan:
    plan = await session.get(Plan, plan_id)
    if plan is None or plan.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="plan not found")
    return plan


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


# --- routes ---------------------------------------------------------------------------------


@router.post("/plans/generate", status_code=status.HTTP_201_CREATED, response_model=PlanRead)
async def generate_plan(body: GenerateBody, user: CurrentUser, session: Session) -> PlanRead:
    """Plan one week for the goal: the goal profile + the form → the strategy → the week
    (RulePlanner + validator, relaxed when it can't be planned), stored as a draft."""
    require_test_admin(user, body.test_skip_break)
    check_goal_fields(body)
    await check_setup(session, user, body.setup_id)
    profile = await session.get(Profile, user.id)
    if profile is None:
        profile = default_profile(user)
        session.add(profile)
        await session.flush()
    options = jobs.options_from(body.model_dump(mode="json") | {"goal_mode": None})
    try:
        draft, meta, strategy = await plan_for_goal(
            session,
            user.id,
            profile,
            options,
            get_rules(),
            get_catalogue(),
            await clock.today_for(session, user.id),
        )
        meta = meta_json(meta)
    except InvalidRequest as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[{"loc": ["body", exc.field], "msg": exc.message}],
        ) from None
    except PlanRejected as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "PLAN_REJECTED", "reason": exc.code,
                    "message_key": exc.message_key, "params": exc.params},
        ) from None  # fmt: skip
    except PlanInvalid as exc:
        # A planner bug: the plan broke a hard rule. Never stored.
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"code": "PLAN_INVALID", "violations": [str(v) for v in exc.violations]},
        ) from None
    plan = await store.save_draft(session, user.id, draft, meta=meta)
    profile.goal_id = strategy.goal_id  # the Plan sheet's default goal is the last one
    # TASK-022: the sheet's mobility is this plan's only; Profile → Mobility is the default
    await session.commit()
    return await _read(session, plan)


class EstimateRead(BaseModel):
    """TASK-022: what a week of the sheet's choices would take (nothing is stored)."""

    minutes: list[float]  # per training session
    about: int  # their average, rounded
    about_5: int  # TASK-024: the same, to the nearest 5 min (the dimmed length's note)


def round5(minutes: float) -> int:
    """TASK-024: minutes to the nearest 5 (47.4 → 45, 47.5 → 50)."""
    return int(5 * math.floor(minutes / 5 + 0.5))


@router.post("/plans/estimate", response_model=EstimateRead)
async def estimate_plan(body: GenerateBody, user: CurrentUser, session: Session) -> EstimateRead:
    """The Plan sheet's "about N min": the week planned in memory, never stored; the profile
    is not changed. A week that can't be planned answers 422 like /plans/generate."""
    check_goal_fields(body)
    await check_setup(session, user, body.setup_id)
    profile = await session.get(Profile, user.id) or default_profile(user)
    options = jobs.options_from(body.model_dump(mode="json") | {"goal_mode": None})
    try:
        today = await clock.today_for(session, user.id)
        draft, _, _ = await plan_for_goal(
            session, user.id, profile, options, get_rules(), get_catalogue(), today
        )
    except (InvalidRequest, PlanRejected, PlanInvalid):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail={"code": "NO_ESTIMATE"}) from None  # fmt: skip
    finally:
        await session.rollback()  # nothing planned here is kept
    minutes = [s.estimated_min for s in draft.sessions]
    about = sum(minutes) / max(1, len(minutes))
    return EstimateRead(minutes=minutes, about=round(about), about_5=round5(about))


@router.get("/plans", response_model=list[PlanListItem])
async def list_plans(
    user: CurrentUser,
    session: Session,
    status_: Annotated[
        Literal["draft", "active", "done", "ended", "archived"] | None, Query(alias="status")
    ] = None,
    week: date | None = None,
) -> list[PlanListItem]:
    today = await clock.today_for(session, user.id)
    if await plan_status.settle(session, user.id, today):  # TASK-017: past weeks done / ended
        await session.commit()
    query = select(Plan).where(Plan.user_id == user.id)
    if status_:
        query = query.where(Plan.status == status_)
    if week:
        query = query.where(Plan.week_start == _monday(week))
    plans = (await session.scalars(query.order_by(Plan.week_start.desc(), Plan.id.desc()))).all()
    plans = [p for p in plans if not jobs.is_goal_test(p)]  # the goal tester's weeks (TASK-014)
    counts: dict[int, int] = {}
    last_day: dict[int, date] = {}
    done: dict[int, int] = {}
    logs = await _log_counts(session, [p.id for p in plans])
    if plans:
        ids = [p.id for p in plans]
        rows = await session.execute(
            select(PlanSessionRow.plan_id, PlanSessionRow.date).where(
                PlanSessionRow.plan_id.in_(ids),
                PlanSessionRow.length_min.is_(None),  # TASK-021: training sessions only
            )
        )
        for pid, day in rows:
            counts[pid] = counts.get(pid, 0) + 1
            last_day[pid] = max(day, last_day.get(pid, day))
        rows = await session.execute(
            select(SessionLog.plan_id, func.count(func.distinct(SessionLog.plan_session_id)))
            .where(
                SessionLog.plan_id.in_(ids),
                SessionLog.status == "completed",
                SessionLog.kind == "training",  # TASK-021
            )
            .group_by(SessionLog.plan_id)
        )
        done = dict(rows.all())
    return [
        PlanListItem(
            id=p.id,
            status=p.status,
            state=plan_status.state(
                p.status, p.week_start, today, counts.get(p.id, 0), done.get(p.id, 0)
            ),
            week_start=p.week_start,
            planner=p.planner,
            created_at=p.created_at,
            goal_mode=p.inputs.get("goal_mode", ""),
            goal_id=(p.inputs.get("strategy") or {}).get("goal_id"),
            sessions=counts.get(p.id, 0),
            block_id=p.block_id,
            week_index=p.week_index,
            completed_sessions=done.get(p.id, 0),
            last_day=last_day.get(p.id),
            **logs.get(p.id, {}),
        )
        for p in plans
    ]


@router.get("/plans/current", response_model=PlanRead)
async def current_plan(user: CurrentUser, session: Session) -> PlanRead:
    """The active plan of the current week (404 if none)."""
    plan = await session.scalar(
        select(Plan).where(
            Plan.user_id == user.id,
            Plan.status == "active",
            Plan.week_start == _monday(await clock.today_for(session, user.id)),
        )
    )
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="NO_CURRENT_PLAN")
    return await _read(session, plan)


@router.get("/plans/{plan_id}", response_model=PlanRead)
async def get_plan(plan_id: int, user: CurrentUser, session: Session) -> PlanRead:
    return await _read(session, await _owned(session, user, plan_id))


@router.post("/plans/{plan_id}/activate", response_model=PlanRead)
async def activate_plan(
    plan_id: int, user: CurrentUser, session: Session, replace: bool = False
) -> PlanRead:
    """Make the plan the active one of its week. TASK-017: when another plan of the week is
    active, 409 `ACTIVE_PLAN_EXISTS` unless `?replace=true` ("Replace this week's active
    plan?"); the old one goes back to draft, or to `ended` when it has logs (kept)."""
    plan = await _owned(session, user, plan_id)
    if (plan.inputs or {}).get("test_skip_break"):
        # TASK-012: a test plan (break rule skipped) is never activated
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "TEST_PLAN"})
    if plan.status != "active":
        other = await session.scalar(
            select(Plan).where(
                Plan.user_id == user.id,
                Plan.week_start == plan.week_start,
                Plan.status == "active",
                Plan.id != plan.id,
            )
        )
        moved_from = None
        if other is not None:
            if other.planner == mobility_api.MOBILITY_ONLY:
                replace = True  # TASK-022: a mobility-only week gives way (its sessions move)
                moved_from = other
            if not replace:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail={"code": "ACTIVE_PLAN_EXISTS", "plan_id": other.id},
                )
            logged = (await _log_counts(session, [other.id])).get(other.id)
            other.status = "ended" if logged and logged["logged_sessions"] else "draft"
            await session.flush()  # the unique "one active per week" index
        plan.status = "active"
        plan.activated_at = datetime.now(UTC)
        if moved_from is not None:
            await mobility_api.take_over_mobility(session, moved_from, plan)
        await session.commit()
        if moved_from is not None:
            read = await _read(session, plan)
            return read.model_copy(update={"replaced_mobility_only": True})
    return await _read(session, plan)


@router.delete("/plans/{plan_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_plan(
    plan_id: int, user: CurrentUser, session: Session, confirm: bool = False
) -> None:
    """Delete a plan of any status, with its sessions, items and explanations. A plan with
    session logs needs `?confirm=true` (409 with the counts otherwise): its session logs, set logs
    and the pain flags of those sessions are deleted too (cascade)."""
    plan = await _owned(session, user, plan_id)
    counts = (await _log_counts(session, [plan.id])).get(plan.id)
    if counts and counts["logged_sessions"] and not confirm:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "PLAN_HAS_LOGS", **counts})
    await jobs.forget_jobs(session, user.id, plan_ids=[plan.id])
    await session.execute(delete(Plan).where(Plan.id == plan.id))
    await session.commit()


async def _logs_changed(session: AsyncSession, plan: Plan) -> bool:
    """TASK-017: a set of the week before this plan's week was edited or deleted after the plan
    was made (progression used the old values; the plan is never changed silently)."""
    changed = await session.scalar(
        select(SessionLog.id)
        .where(
            SessionLog.user_id == plan.user_id,
            SessionLog.date >= plan.week_start - timedelta(days=7),
            SessionLog.date < plan.week_start,
            SessionLog.changed_at > plan.created_at,
        )
        .limit(1)
    )
    return changed is not None


async def _log_counts(session: AsyncSession, plan_ids: list[int]) -> dict[int, dict[str, int]]:
    """Session logs and set logs per plan (what deleting the plan would delete)."""
    if not plan_ids:
        return {}
    rows = await session.execute(
        select(SessionLog.plan_id, func.count(func.distinct(SessionLog.id)), func.count(SetLog.id))
        .outerjoin(SetLog, SetLog.session_log_id == SessionLog.id)
        .where(SessionLog.plan_id.in_(plan_ids))
        .group_by(SessionLog.plan_id)
    )
    return {pid: {"logged_sessions": n, "logged_sets": m} for pid, n, m in rows.all()}


@router.post("/plans/{plan_id}/items/{item_id}/swap", response_model=PlanRead)
async def swap_item(
    plan_id: int, item_id: int, body: SwapBody, user: CurrentUser, session: Session
) -> PlanRead:
    """Swap an exercise for a stored candidate or any exercise passing the slot's filters. The
    same slot in repeated sessions (A / B / A) changes too; the whole plan is re-validated."""
    plan = await _owned(session, user, plan_id)
    if plan.status == "archived":
        raise HTTPException(status.HTTP_409_CONFLICT, detail="ARCHIVED_PLAN")
    rows = await store.plan_rows(session, plan)
    target = next(((s, it) for s, items in rows for it in items if it.id == item_id), None)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="item not found")
    srow, irow = target
    if irow.block == "mobility":  # TASK-021: a mobility item (same kind, same dose)
        try:
            await mobility_api.swap_mobility_item(session, plan, rows, srow, irow,
                                                  body.exercise_id)  # fmt: skip
        except mobility_api.SwapRefusedError as exc:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"code": exc.code, "message": exc.message, "violations": []},
            ) from None
        await session.commit()
        return await _read(session, plan)
    draft = store.to_draft(plan, rows)
    try:
        updated = swap(draft, srow.order, irow.slot_id, body.exercise_id, get_rules(),
                       get_catalogue())  # fmt: skip
    except SwapRefused as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code, "message": exc.message,
                    "violations": [str(v) for v in exc.violations]},
        ) from None  # fmt: skip
    await _store_swap(session, plan, rows, updated)
    await session.commit()
    return await _read(session, plan)


async def _store_swap(session: AsyncSession, plan: Plan, rows, updated: PlanDraft) -> None:
    by_order: dict[int, PlanSession] = {s.order: s for s in updated.sessions}
    for srow, items in rows:
        if store.is_mobility_session(srow):
            continue  # TASK-021: a strength swap never changes the rest-day sessions
        new = by_order[srow.order]
        srow.estimated_min = new.estimated_min
        new_items = {i.slot_id: i for i in new.items}
        for irow in items:
            item = new_items[irow.slot_id]
            if item.exercise_id != irow.exercise_id:
                _clear_explanation(irow)  # the cached text was about the old exercise
            for key, value in store.item_columns(item).items():
                setattr(irow, key, value)
    plan.volume = {k: v.model_dump(mode="json") for k, v in updated.volume.items()}
    # TASK-017: the swap's warnings too (emphasis unmet, "appears twice"); they were dropped
    plan.warnings = [w.model_dump(mode="json") for w in updated.warnings]
    await session.flush()


def _clear_explanation(irow: PlanItemRow) -> None:
    irow.explanation = None
    irow.explanation_model = None
    irow.explanation_prompt_version = None
    irow.explanation_at = None


@router.post("/plans/suggest", response_model=SuggestResult)
async def suggest_goal(body: SuggestBody, user: CurrentUser) -> SuggestResult:
    """The goal and the form fields the text supports, each with its quote; checked values
    only. `source: unavailable` when the assistant is off or failed (planning works without)."""
    return await goal_suggest.suggest(body.text, get_rules(), body.form, user.id)


@router.post("/plans/{plan_id}/items/{item_id}/explain", response_model=ExplainRead)
async def explain_item(
    plan_id: int, item_id: int, user: CurrentUser, session: Session
) -> ExplainRead:
    """'Why this one' for a card: the cached LLM text, a new checked LLM text, or the template
    sentences (`source: template`) when the assistant is off or its text fails a check."""
    plan = await _owned(session, user, plan_id)
    irow = await session.scalar(
        select(PlanItemRow)
        .join(PlanSessionRow, PlanSessionRow.id == PlanItemRow.session_id)
        .where(PlanSessionRow.plan_id == plan.id, PlanItemRow.id == item_id)
    )
    if irow is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="item not found")
    prompt = load_prompt(explain_llm.FEATURE)
    cached = None
    if irow.explanation:
        cached = ExplainRead(text=irow.explanation, source="llm", model=irow.explanation_model)
        if irow.explanation_prompt_version == prompt.version:
            return cached
        # Written with an older prompt: regenerate, but keep the old text until a new one is
        # accepted (it is returned when the assistant is off or its new text fails a check).
    rules, cat = get_rules(), get_catalogue()
    item = store.row_item(irow)
    fallback = cached or ExplainRead(text=explain_llm.template_text(item, rules), source="template")
    ex = cat.get(item.exercise_id)
    if ex is None or not llm_client.configured():
        return fallback
    facts = explain_llm.build_facts(
        item, ex, rules, str(plan.inputs.get("goal_mode", "")), str(plan.inputs.get("level", ""))
    )
    result = await llm_client.call(
        feature=explain_llm.FEATURE,
        prompt=prompt,
        system=prompt.render(),
        user=explain_llm.facts_message(facts),
        schema=explain_llm.Explanation,
        log_input=facts,
        user_id=user.id,
        check=lambda v: explain_llm.check_text(v.text, ex.name, cat),
        timeout=get_settings().LLM_EXPLAIN_TIMEOUT_S,
    )
    if result.value is None:
        return fallback
    irow.explanation = result.value.text.strip()
    irow.explanation_model = result.model
    irow.explanation_prompt_version = prompt.version
    irow.explanation_at = datetime.now(UTC)
    await session.commit()
    return ExplainRead(text=irow.explanation, source="llm", model=result.model)
