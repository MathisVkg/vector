"""Strategist blocks, compare mode, planner jobs and ratings (TASK-011, TASK-012; TASK-013:
the assistant planner `llm` was removed: asking for it is a 422, its old blocks stay readable).

Generation is slow (minutes), so POST endpoints start a job and return it at once (202); the
client polls `GET /jobs/{id}` for the steps and the result. The assistant must be on.
"""

from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_async_session
from app.exercises import get_catalogue
from app.llm_gateway import client as llm_client
from app.planner.base import InvalidRequest
from app.planner.strategy import PlanStrategy, apply_choices
from app.planner.strategy_call import checks_for
from app.plans import jobs
from app.plans.service import build_context, form_values
from app.plans.tables import Plan, PlanBlock, PlannerJob, PlannerRating
from app.profiles.tables import Profile
from app.profiles.users import CurrentUser, current_user, default_profile
from app.rules import get_rules

router = APIRouter(tags=["blocks"], dependencies=[Depends(current_user)])
Session = Annotated[AsyncSession, Depends(get_async_session)]


class PlanOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    week_start: date | None = None
    sessions_per_week: int | None = None
    max_session_min: int | None = None
    goal_mode: str | None = None
    days: list[str] | None = None
    days_since_last_session: int | Literal["unknown"] | None = None
    test_skip_break: bool = False  # TASK-012: admin test toggle (break rule skipped)


REMOVED_PLANNER = (
    "The assistant planner ('llm') was removed; blocks and compare use 'strategist' "
    "(the strategy from your goal, weeks built by the rules)."
)


class BlockBody(PlanOptions):
    goal: str = Field(min_length=3, max_length=1000)
    # the confirmed strategy from the review card; `planner` stays for old clients
    planner: str = "strategist"
    strategy: dict[str, Any] | None = None
    strategy_job_id: int | None = None  # the pending review this confirms (TASK-013)

    @field_validator("planner")
    @classmethod
    def _strategist_only(cls, value: str) -> str:
        if value != "strategist":
            raise ValueError(REMOVED_PLANNER)
        return value


class StrategyBody(PlanOptions):
    goal: str = Field(min_length=3, max_length=1000)


class StrategyEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy: dict[str, Any]


class CompareBody(PlanOptions):
    goal: str | None = Field(default=None, max_length=1000)
    columns: list[str] | None = None  # rules, strategist
    strategy: dict[str, Any] | None = None
    strategy_job_id: int | None = None

    @field_validator("columns")
    @classmethod
    def _known_columns(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and "llm" in value:
            raise ValueError(REMOVED_PLANNER)
        if value is not None and set(value) - set(jobs.COLUMNS):
            raise ValueError(f"columns: pick from {', '.join(jobs.COLUMNS)}")
        return value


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
    modifier: dict[str, Any] | None = None  # §9 week modifier (break / deload)


class BlockRead(BaseModel):
    id: int
    goal: str
    start_week: date
    weeks: int
    outline: dict[str, Any]
    options: dict[str, Any]
    model: str
    planner: str = "llm"
    strategy: dict[str, Any] | None = None  # strategist blocks (TASK-012)
    status: str
    created_at: datetime
    plans: list[BlockWeek]
    logged_sessions: int = 0
    logged_sets: int = 0


class RatingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: int | None = None
    rule_plan_id: int | None = None
    strategist_plan_id: int | None = None
    preferred: Literal["rule", "strategist", "none"]
    rule_rating: int | None = Field(default=None, ge=1, le=5)
    strategist_rating: int | None = Field(default=None, ge=1, le=5)
    strategy: dict[str, Any] | None = None  # the strategy the strategist column used
    note: str | None = Field(default=None, max_length=1000)


class RatingRead(BaseModel):
    """Old ratings (TASK-011 / 012) keep their assistant columns."""

    id: int
    created_at: datetime
    job_id: int | None = None
    rule_plan_id: int | None = None
    llm_plan_id: int | None = None
    strategist_plan_id: int | None = None
    preferred: str
    rule_rating: int | None = None
    llm_rating: int | None = None
    strategist_rating: int | None = None
    strategy: dict[str, Any] | None = None
    note: str | None = None


def _job(j: PlannerJob) -> JobRead:
    return JobRead.model_validate(j, from_attributes=True)


def _require_assistant() -> None:
    if not llm_client.configured():
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "ASSISTANT_OFF"})


async def _start(session: AsyncSession, user: CurrentUser, kind: str, request: dict) -> JobRead:
    if request.get("test_skip_break") and not user.is_superuser:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "ADMIN_ONLY"})
    try:
        if request.get("strategy_job_id") is not None:  # the review is confirmed (TASK-013)
            await jobs.close_strategy(session, user.id, int(request["strategy_job_id"]),
                                      "confirmed")  # fmt: skip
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


async def _block_read(session: AsyncSession, block: PlanBlock) -> BlockRead:
    plans = (
        await session.scalars(
            select(Plan).where(Plan.block_id == block.id).order_by(Plan.week_index)
        )
    ).all()
    counts = await jobs.delete_counts(session, [p.id for p in plans])
    return BlockRead(
        id=block.id,
        goal=block.goal,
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
    )


# --- blocks -------------------------------------------------------------------------------


@router.post("/blocks", status_code=status.HTTP_202_ACCEPTED, response_model=JobRead)
async def start_block(body: BlockBody, user: CurrentUser, session: Session) -> JobRead:
    """A 4-week block from a goal: the outline and week 1 (a job; poll `/jobs/{id}`)."""
    _require_assistant()
    return await _start(session, user, "block_start", body.model_dump(mode="json"))


@router.post("/plans/strategy", status_code=status.HTTP_202_ACCEPTED, response_model=JobRead)
async def plan_strategy(body: StrategyBody, user: CurrentUser, session: Session) -> JobRead:
    """The strategy for a goal, for the review card (a job; nothing is planned yet)."""
    _require_assistant()
    return await _start(session, user, "strategy", body.model_dump(mode="json"))


@router.get("/plans/strategy/pending", response_model=JobRead | None)
async def pending_strategy(user: CurrentUser, session: Session) -> JobRead | None:
    """The strategy review waiting for "Confirm" or "Discard" (24 h), or null (TASK-013)."""
    job = await jobs.pending_strategy(session, user.id)
    return _job(job) if job is not None else None


@router.put("/plans/strategy/{job_id}", response_model=JobRead)
async def save_strategy_edits(
    job_id: int, body: StrategyEdit, user: CurrentUser, session: Session
) -> JobRead:
    """Keep the card's edits with the pending review (a reload shows them). Checked again
    on confirm."""
    try:
        strategy = PlanStrategy.model_validate(body.strategy).model_dump(mode="json")
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)[:500]) from None
    job = await jobs.close_strategy(session, user.id, job_id, "edited", strategy)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="job not found")
    await session.commit()
    return _job(job)


@router.post("/plans/strategy/{job_id}/discard", status_code=status.HTTP_204_NO_CONTENT)
async def discard_strategy(job_id: int, user: CurrentUser, session: Session) -> None:
    if await jobs.close_strategy(session, user.id, job_id, "discarded") is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="job not found")
    await session.commit()


@router.patch("/blocks/{block_id}/strategy", response_model=BlockRead)
async def edit_strategy(
    block_id: int, body: StrategyEdit, user: CurrentUser, session: Session
) -> BlockRead:
    """Change a strategist block's strategy: it applies from the next unplanned week (planned
    weeks keep the strategy they were built with). Checked again like a new one."""
    block = await _owned_block(session, user, block_id)
    if block.planner != "strategist":
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "NOT_STRATEGIST"})
    profile = await session.get(Profile, user.id) or default_profile(user)
    rules = get_rules()
    options = jobs.options_from({**block.options, "week_start": None})
    try:
        strategy = PlanStrategy.model_validate(body.strategy)
        base = await build_context(session, user.id, profile, options, rules, get_catalogue(),
                                   date.today())  # fmt: skip
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)[:500]) from None
    except InvalidRequest as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[{"loc": ["body", exc.field], "msg": exc.message}],
        ) from None
    form = form_values(profile, options, rules)
    block.strategy = apply_choices(strategy, form, checks_for(base)).model_dump(mode="json")
    await session.commit()
    return await _block_read(session, block)


@router.post("/blocks/{block_id}/next-week", status_code=status.HTTP_202_ACCEPTED,
             response_model=JobRead)  # fmt: skip
async def next_week(block_id: int, user: CurrentUser, session: Session) -> JobRead:
    """The next week from the outline and last week's logs (incomplete logs are fine)."""
    _require_assistant()
    block = await _owned_block(session, user, block_id)
    weeks = (await session.scalars(select(Plan.week_index).where(Plan.block_id == block.id))).all()
    if not weeks:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "NO_PREVIOUS_WEEK"})
    if max(w or 0 for w in weeks) >= block.weeks:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "BLOCK_COMPLETE"})
    n = max(w or 0 for w in weeks) + 1
    return await _start(session, user, "block_next_week", {"block_id": block.id, "week_index": n})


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
    """Delete a block and its week plans; with logged sessions, `?confirm=true` (409 + counts)."""
    block = await _owned_block(session, user, block_id)
    ids = list((await session.scalars(select(Plan.id).where(Plan.block_id == block.id))).all())
    counts = await jobs.delete_counts(session, ids)
    if counts["logged_sessions"] and not confirm:
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "BLOCK_HAS_LOGS", **counts})
    await session.execute(delete(Plan).where(Plan.block_id == block.id))
    await session.execute(delete(PlanBlock).where(PlanBlock.id == block.id))
    await session.commit()


# --- compare ------------------------------------------------------------------------------


@router.post("/plans/compare", status_code=status.HTTP_202_ACCEPTED, response_model=JobRead)
async def compare(body: CompareBody, user: CurrentUser, session: Session) -> JobRead:
    """Up to two drafts for the same week: rules, strategist (a job)."""
    _require_assistant()
    return await _start(session, user, "compare", body.model_dump(mode="json"))


# --- jobs ---------------------------------------------------------------------------------


@router.get("/jobs", response_model=list[JobRead])
async def list_jobs(
    user: CurrentUser, session: Session, limit: Annotated[int, Query(ge=1, le=50)] = 10
) -> list[JobRead]:
    rows = await session.scalars(
        select(PlannerJob)
        .where(PlannerJob.user_id == user.id)
        .order_by(PlannerJob.id.desc())
        .limit(limit)
    )
    return [_job(j) for j in rows]


@router.get("/jobs/{job_id}", response_model=JobRead)
async def get_job(job_id: int, user: CurrentUser, session: Session) -> JobRead:
    job = await session.get(PlannerJob, job_id)
    if job is None or job.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="job not found")
    await session.refresh(job)
    return _job(job)


# --- ratings ------------------------------------------------------------------------------


@router.post("/ratings", status_code=status.HTTP_201_CREATED, response_model=RatingRead)
async def rate(body: RatingBody, user: CurrentUser, session: Session) -> RatingRead:
    """The owner's rating of a compare run."""
    if body.job_id is not None:
        job = await session.get(PlannerJob, body.job_id)
        if job is None or job.user_id != user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="job not found")
    row = PlannerRating(user_id=user.id, **body.model_dump())
    session.add(row)
    await session.commit()
    return RatingRead.model_validate(row, from_attributes=True)
