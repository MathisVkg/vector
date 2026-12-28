"""Blocks, planner jobs, the goal list, the goal tester and its ratings (TASK-011 / 012;
TASK-014: one Plan flow).

A block is started from the Plan sheet (goal + form) as a job (202); the client polls
`GET /jobs/{id}` for the steps and the result, and may stop or retry it. The model is not
required: without it the block's outline is the template. The review card, its pending-strategy
endpoints and compare mode were removed in TASK-014.
"""

from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.db import get_async_session
from app.exercises import get_catalogue
from app.planner.base import InvalidRequest
from app.planner.mobility import MobilitySettings
from app.plans import jobs, store
from app.plans.schema import WEEKDAYS
from app.plans.service import resolve_strategy
from app.plans.tables import USED_STATUSES, Plan, PlanBlock, PlannerJob, PlannerRating
from app.profiles.tables import EquipmentSetup, Profile, User
from app.profiles.users import CurrentUser, current_user, default_profile
from app.rules import get_rules

router = APIRouter(tags=["blocks"], dependencies=[Depends(current_user)])
Session = Annotated[AsyncSession, Depends(get_async_session)]

Id = Annotated[str, Field(min_length=1, max_length=64)]


class GoalFields(BaseModel):
    """The Plan sheet's goal fields (TASK-014)."""

    model_config = ConfigDict(extra="forbid")

    goal_id: str | None = Field(default=None, max_length=40)
    other_sport_days: list[str] = Field(default=[], max_length=7)
    extra_focus: str | None = Field(default=None, max_length=40)
    prefer: list[Id] = Field(default=[], max_length=10)
    avoid: list[Id] = Field(default=[], max_length=20)
    # TASK-021: the mobility settings (the Plan sheet's Advanced section); None = the profile's
    mobility: MobilitySettings | None = None


class PlanOptions(GoalFields):
    week_start: date | None = None
    sessions_per_week: int | None = None
    max_session_min: int | None = None
    goal_mode: str | None = None  # old clients; the goal decides the mode
    days: list[str] | None = None
    days_since_last_session: int | Literal["unknown"] | None = None
    test_skip_break: bool = False  # TASK-012: admin test toggle (break rule skipped)
    setup_id: int | None = None  # TASK-026: the setup to plan for (None: the default one)


class BlockBody(PlanOptions):
    goal_text: str | None = Field(default=None, max_length=1000)  # "Describe your goal"


class GoalChange(GoalFields):
    """ "Change goal or focus" on the block page: applies from the next unplanned week."""

    sessions_per_week: int | None = None
    max_session_min: int | None = None
    days: list[str] | None = None


class GoalTestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goals: list[str] = Field(min_length=1, max_length=12)
    week_start: date | None = None
    sessions_per_week: int | None = None
    max_session_min: int | None = None
    days: list[str] | None = None
    other_sport_days: list[str] = Field(default=[], max_length=7)
    level: Literal["beginner", "intermediate", "advanced"] | None = None
    mobility: bool = False  # TASK-021: the goal tester's mobility toggle (default settings)


class JobRead(BaseModel):
    id: int
    kind: str
    status: str
    request: dict[str, Any]
    steps: list[dict[str, Any]]
    result: dict[str, Any] | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class BlockWeek(BaseModel):
    week_index: int
    plan_id: int
    status: str
    week_start: date
    planner_meta: dict[str, Any] | None
    modifier: dict[str, Any] | None = None  # §9 week modifier (break / deload / goal ramp)


class BlockRead(BaseModel):
    id: int
    goal: str
    goal_id: str | None = None  # TASK-014; None: an old block (continues as General fitness)
    start_week: date
    weeks: int
    outline: dict[str, Any]
    options: dict[str, Any]
    model: str
    planner: str = "llm"
    strategy: dict[str, Any] | None = None
    status: str
    created_at: datetime
    plans: list[BlockWeek]
    logged_sessions: int = 0
    logged_sets: int = 0
    kept_weeks: int = 0  # TASK-015: active or logged weeks a delete keeps (as single weeks)
    # TASK-026: the setup the block is planned for
    setup_id: int | None = None
    setup_name: str | None = None


class GoalRead(BaseModel):
    id: str
    label_key: str
    description_key: str
    group: str
    mode: str
    presets: list[str]
    required_patterns: list[str]
    other_sport: dict[str, Any]
    extra_focus_allowed: bool  # an extra focus fits next to the goal's own presets
    min_session_min: int | None = None  # 0.5.0: shortest session the goal can plan
    max_sessions: int | None = None  # 0.7.0: most sessions a week the goal plans
    # 0.7.1: a longer minimum at this many sessions (keys are session counts)
    min_session_min_by_sessions: dict[int, int] = {}


class GoalsRead(BaseModel):
    default_goal: str
    profile_goal: str
    goals: list[GoalRead]
    presets: list[str]  # the extra focus choices


class RatingBody(BaseModel):
    """The goal tester's rating of one goal's test week (TASK-014)."""

    model_config = ConfigDict(extra="forbid")

    job_id: int | None = None
    goal_id: str = Field(max_length=40)
    plan_id: int | None = None
    rating: int = Field(ge=1, le=5)
    note: str | None = Field(default=None, max_length=1000)


class RatingRead(BaseModel):
    """Old ratings (TASK-011 / 012 compare runs) keep their columns."""

    id: int
    created_at: datetime
    job_id: int | None = None
    preferred: str
    goal_id: str | None = None
    plan_id: int | None = None
    rating: int | None = None
    rule_plan_id: int | None = None
    llm_plan_id: int | None = None
    strategist_plan_id: int | None = None
    rule_rating: int | None = None
    llm_rating: int | None = None
    strategist_rating: int | None = None
    strategy: dict[str, Any] | None = None
    note: str | None = None


def _job(j: PlannerJob) -> JobRead:
    return JobRead.model_validate(j, from_attributes=True)


def require_admin(user: CurrentUser) -> None:
    if not user.is_superuser:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "ADMIN_ONLY"})


def check_goal_fields(body: GoalFields) -> None:
    rules = get_rules()
    if body.goal_id is not None and rules.goals.get(body.goal_id) is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[{"loc": ["body", "goal_id"], "msg": f"unknown goal {body.goal_id!r}"}],
        )
    goal = rules.goals.get(body.goal_id) if body.goal_id is not None else None
    bad_days = [d for d in body.other_sport_days if d not in WEEKDAYS]
    if bad_days or (goal is not None and body.other_sport_days and not goal.other_sport.ask_days):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[{"loc": ["body", "other_sport_days"],
                     "msg": "unknown day" if bad_days else "this goal asks no other-sport days"}],
        )  # fmt: skip
    focus = {n for n, p in rules.emphasis.presets.items() if not p.internal}  # 0.4.1
    if body.extra_focus is not None and body.extra_focus not in focus:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[{"loc": ["body", "extra_focus"], "msg": "unknown preset"}],
        )


async def check_setup(session: AsyncSession, user: User, setup_id: int | None) -> None:
    """TASK-026: a new week or block is planned for one of the user's own, not archived setups."""
    if setup_id is None:
        return
    setup = await session.get(EquipmentSetup, setup_id)
    if setup is None or setup.user_id != user.id or setup.archived_at is not None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[{"loc": ["body", "setup_id"], "msg": "unknown or archived setup"}],
        )


async def _start(session: AsyncSession, user: CurrentUser, kind: str, request: dict) -> JobRead:
    if request.get("test_skip_break") and not user.is_superuser:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "ADMIN_ONLY"})
    try:
        job = await jobs.create_job(session, user.id, kind, request)
    except jobs.JobBusy as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail={"code": "JOB_RUNNING", "job_id": exc.job_id}
        ) from None
    jobs.launch(job.id)
    return _job(job)


async def _owned_block(session: AsyncSession, user: CurrentUser, block_id: int) -> PlanBlock:
    block = await session.get(PlanBlock, block_id)
    if block is None or block.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="block not found")
    return block


async def _owned_job(session: AsyncSession, user: CurrentUser, job_id: int) -> PlannerJob:
    job = await session.get(PlannerJob, job_id)
    if job is None or job.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="job not found")
    return job


async def _block_read(session: AsyncSession, block: PlanBlock) -> BlockRead:
    plans = (
        await session.scalars(
            select(Plan).where(Plan.block_id == block.id).order_by(Plan.week_index)
        )
    ).all()
    counts = await jobs.delete_counts(session, [p.id for p in plans])
    logged = await jobs.logged_plan_ids(session, [p.id for p in plans])
    kept = sum(1 for p in plans if p.status in USED_STATUSES or p.id in logged)
    return BlockRead(
        id=block.id,
        goal=block.goal,
        goal_id=block.goal_id,
        start_week=block.start_week,
        weeks=block.weeks,
        outline=block.outline,
        options=block.options,
        model=block.model,
        planner=block.planner,
        strategy=block.strategy,
        status=block.status,
        created_at=block.created_at,
        plans=[
            BlockWeek(
                week_index=p.week_index or 0,
                plan_id=p.id,
                status=p.status,
                week_start=p.week_start,
                planner_meta=p.planner_meta,
                modifier=p.modifier,
            )  # fmt: skip
            for p in plans
        ],
        **counts,
        kept_weeks=kept,
        setup_id=block.setup_id,
        setup_name=await store.setup_name(session, block.setup_id),
    )


# --- goals --------------------------------------------------------------------------------


@router.get("/goals", response_model=GoalsRead)
async def list_goals(user: CurrentUser, session: Session) -> GoalsRead:
    """The goal list of the Plan sheet (labels are translation keys)."""
    from app.plans.service import profile_goal

    rules = get_rules()
    profile = await session.get(Profile, user.id) or default_profile(user)
    cap = rules.emphasis.max_presets
    return GoalsRead(
        default_goal=rules.goals.default_goal,
        profile_goal=profile_goal(profile, rules),
        goals=[
            GoalRead(
                id=g.id,
                label_key=g.label_key,
                description_key=g.description_key,
                group=g.group,
                mode=g.mode.value,
                presets=list(g.presets),
                required_patterns=[p.value for p in g.required_patterns],
                other_sport=g.other_sport.model_dump(mode="json"),
                extra_focus_allowed=len(g.presets) < cap,
                min_session_min=g.min_session_min,
                max_sessions=g.max_sessions,
                min_session_min_by_sessions=dict(g.min_session_min_by_sessions),
            )  # fmt: skip
            for g in rules.goals.goals
        ],
        presets=sorted(n for n, p in rules.emphasis.presets.items() if not p.internal),
    )


# --- blocks -------------------------------------------------------------------------------


@router.post("/blocks", status_code=status.HTTP_202_ACCEPTED, response_model=JobRead)
async def start_block(body: BlockBody, user: CurrentUser, session: Session) -> JobRead:
    """A 4-week block for the goal: the outline and week 1 (a job; poll `/jobs/{id}`)."""
    check_goal_fields(body)
    await check_setup(session, user, body.setup_id)
    return await _start(session, user, "block_start", body.model_dump(mode="json"))


@router.patch("/blocks/{block_id}/goal", response_model=BlockRead)
async def change_goal(
    block_id: int, body: GoalChange, user: CurrentUser, session: Session
) -> BlockRead:
    """ "Change goal or focus": the block's goal and form fields change from the next unplanned
    week (planned weeks keep what they were built with)."""
    check_goal_fields(body)
    block = await _owned_block(session, user, block_id)
    profile = await session.get(Profile, user.id) or default_profile(user)
    rules = get_rules()
    changes = body.model_dump(mode="json", exclude_unset=True)
    options = {**block.options, **changes}
    options["goal_id"] = options.get("goal_id") or block.goal_id or rules.goals.default_goal
    options.pop("goal_mode", None)
    try:
        strategy = await resolve_strategy(
            session, user.id, profile,
            jobs.options_from({**options, "week_start": None, "setup_id": block.setup_id}),
            rules, get_catalogue(), await clock.today_for(session, user.id),
        )  # fmt: skip
    except InvalidRequest as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[{"loc": ["body", exc.field], "msg": exc.message}],
        ) from None
    options |= {
        "goal_id": strategy.goal_id,
        "goal_mode": strategy.goal_mode().value,
        "sessions_per_week": strategy.sessions_per_week,
        "max_session_min": strategy.max_session_min,
        "days": list(strategy.days),
    }
    block.options = options
    block.goal_id = strategy.goal_id
    block.strategy = strategy.model_dump(mode="json")
    if profile in session:
        profile.goal_id = strategy.goal_id
    await session.commit()
    return await _block_read(session, block)


@router.post("/blocks/{block_id}/next-week", status_code=status.HTTP_202_ACCEPTED,
             response_model=JobRead)  # fmt: skip
async def next_week(block_id: int, user: CurrentUser, session: Session) -> JobRead:
    """The next week of the block (incomplete logs of last week are fine)."""
    block = await _owned_block(session, user, block_id)
    weeks = (await session.scalars(select(Plan.week_index).where(Plan.block_id == block.id))).all()
    if not weeks:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "NO_PREVIOUS_WEEK"})
    if max(w or 0 for w in weeks) >= block.weeks:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "BLOCK_COMPLETE"})
    n = max(w or 0 for w in weeks) + 1
    request = {"block_id": block.id, "week_index": n}
    if block.options.get("test_skip_break"):
        request["test_skip_break"] = True
    return await _start(session, user, "block_next_week", request)


@router.get("/blocks", response_model=list[BlockRead])
async def list_blocks(user: CurrentUser, session: Session) -> list[BlockRead]:
    blocks = (
        await session.scalars(
            select(PlanBlock).where(PlanBlock.user_id == user.id).order_by(PlanBlock.id.desc())
        )
    ).all()
    return [await _block_read(session, b) for b in blocks]


@router.get("/blocks/{block_id}", response_model=BlockRead)
async def get_block(block_id: int, user: CurrentUser, session: Session) -> BlockRead:
    return await _block_read(session, await _owned_block(session, user, block_id))


@router.delete("/blocks/{block_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_block(
    block_id: int, user: CurrentUser, session: Session, confirm: bool = False
) -> None:
    """Delete a block (TASK-015): its draft weeks are deleted; an active or logged week is kept
    as a single week, so the current week and the history survive. With such weeks the delete
    needs `?confirm=true` (409 + counts). The jobs of the deleted weeks go too (their card)."""
    block = await _owned_block(session, user, block_id)
    plans = (await session.scalars(select(Plan).where(Plan.block_id == block.id))).all()
    ids = [p.id for p in plans]
    logged = await jobs.logged_plan_ids(session, ids)
    keep = [p.id for p in plans if p.status in USED_STATUSES or p.id in logged]
    drop = [i for i in ids if i not in keep]
    if keep and not confirm:
        counts = await jobs.delete_counts(session, ids)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail={"code": "BLOCK_HAS_WEEKS", **counts, "kept_weeks": len(keep)},
        )
    await jobs.forget_jobs(session, user.id, block_id=block.id, plan_ids=drop)
    if keep:
        await session.execute(
            update(Plan).where(Plan.id.in_(keep)).values(block_id=None, week_index=None)
        )
    if drop:
        await session.execute(delete(Plan).where(Plan.id.in_(drop)))
    await session.execute(delete(PlanBlock).where(PlanBlock.id == block.id))
    await session.commit()


# --- the goal tester (admin) --------------------------------------------------------------


@router.post("/plans/goal-test", status_code=status.HTTP_202_ACCEPTED, response_model=JobRead)
async def goal_test(body: GoalTestBody, user: CurrentUser, session: Session) -> JobRead:
    """One test week per goal for the same frame (admin; test toggle forced on, never
    activated, hidden in the plan list)."""
    require_admin(user)
    rules = get_rules()
    unknown = [g for g in body.goals if rules.goals.get(g) is None]
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[{"loc": ["body", "goals"], "msg": f"unknown goals {unknown}"}],
        )
    request = body.model_dump(mode="json") | {"test_skip_break": True}
    return await _start(session, user, "goal_test", request)


# --- jobs ---------------------------------------------------------------------------------


@router.get("/jobs", response_model=list[JobRead])
async def list_jobs(
    user: CurrentUser, session: Session, limit: Annotated[int, Query(ge=1, le=50)] = 10
) -> list[JobRead]:
    rows = await session.scalars(
        select(PlannerJob)
        .where(PlannerJob.user_id == user.id, PlannerJob.kind.in_(jobs.KINDS))
        .order_by(PlannerJob.id.desc())
        .limit(limit)
    )
    return [_job(j) for j in rows]


@router.get("/jobs/{job_id}", response_model=JobRead)
async def get_job(job_id: int, user: CurrentUser, session: Session) -> JobRead:
    job = await _owned_job(session, user, job_id)
    await session.refresh(job)
    return _job(job)


@router.post("/jobs/{job_id}/stop", response_model=JobRead)
async def stop_job(job_id: int, user: CurrentUser, session: Session) -> JobRead:
    """Stop a running job: the model request in flight is aborted; nothing is kept."""
    job = await _owned_job(session, user, job_id)
    await jobs.stop_job(session, job)
    await session.refresh(job)
    return _job(job)


@router.post("/jobs/{job_id}/retry", status_code=status.HTTP_202_ACCEPTED, response_model=JobRead)
async def retry_job(job_id: int, user: CurrentUser, session: Session) -> JobRead:
    """Run a failed or stopped job again with the same request (a new job)."""
    job = await _owned_job(session, user, job_id)
    if job.status not in ("failed", "stopped") or job.kind not in jobs.KINDS:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "NOT_RETRYABLE"})
    if job.kind == "goal_test":
        require_admin(user)
    return await _start(session, user, job.kind, dict(job.request))


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def close_job(job_id: int, user: CurrentUser, session: Session) -> None:
    """ "Close" on a finished job's card: the job is forgotten (never a running one)."""
    job = await _owned_job(session, user, job_id)
    if job.status in ("queued", "running"):
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "JOB_RUNNING"})
    await session.delete(job)
    await session.commit()


# --- ratings ------------------------------------------------------------------------------


@router.post("/ratings", status_code=status.HTTP_201_CREATED, response_model=RatingRead)
async def rate(body: RatingBody, user: CurrentUser, session: Session) -> RatingRead:
    """The goal tester's rating of a goal's test week (admin). A new rating of the same
    goal in the same job replaces the old one."""
    require_admin(user)
    if body.job_id is not None:
        await _owned_job(session, user, body.job_id)
        await session.execute(
            delete(PlannerRating).where(
                PlannerRating.user_id == user.id,
                PlannerRating.job_id == body.job_id,
                PlannerRating.goal_id == body.goal_id,
            )
        )
    row = PlannerRating(user_id=user.id, preferred="goal_test", **body.model_dump())
    session.add(row)
    await session.commit()
    return RatingRead.model_validate(row, from_attributes=True)


@router.get("/ratings", response_model=list[RatingRead])
async def list_ratings(
    user: CurrentUser, session: Session, job_id: int | None = None
) -> list[RatingRead]:
    require_admin(user)
    query = select(PlannerRating).where(PlannerRating.user_id == user.id)
    if job_id is not None:
        query = query.where(PlannerRating.job_id == job_id)
    rows = await session.scalars(query.order_by(PlannerRating.id.desc()).limit(200))
    return [RatingRead.model_validate(r, from_attributes=True) for r in rows]
