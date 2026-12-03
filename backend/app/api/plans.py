"""Weekly plans: generate (RulePlanner + validator), list, activate, swap, delete."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_async_session
from app.exercises import get_catalogue
from app.explain import llm as explain_llm
from app.explain.templates import sentence
from app.llm_gateway import client as llm_client
from app.llm_gateway.prompts import load_prompt
from app.planner.base import InvalidRequest, PlanRejected
from app.planner.outline_call import meta_json
from app.planner.strategy import PlanStrategy, apply_choices
from app.planner.strategy_call import checks_for
from app.plans import jobs, store
from app.plans.parse import ParseResult, parse_request
from app.plans.schema import PlanDraft, PlanItem, PlanSession, RemovedSlot
from app.plans.service import (
    GenerateOptions,
    PlanInvalid,
    SwapRefused,
    build_context,
    form_values,
    generate,
    generate_relaxed,
    strategy_request,
    swap,
)
from app.plans.tables import Plan, PlanItemRow, PlanSessionRow
from app.profiles.tables import Profile, User
from app.profiles.users import CurrentUser, current_user, default_profile
from app.rules import get_rules
from app.tracking.tables import SessionLog, SetLog

router = APIRouter(tags=["plans"], dependencies=[Depends(current_user)])
Session = Annotated[AsyncSession, Depends(get_async_session)]


class GenerateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    week_start: date | None = None
    sessions_per_week: int | None = None
    max_session_min: int | None = None
    goal_mode: str | None = None
    days: list[str] | None = None
    days_since_last_session: int | Literal["unknown"] | None = None
    # TASK-012: a confirmed strategy (review card) plans with the strategist; admin test toggle
    strategy: dict[str, Any] | None = None
    strategy_job_id: int | None = None  # TASK-013: the pending review this confirms
    test_skip_break: bool = False


def require_test_admin(user: User, test_skip_break: bool) -> None:
    """The "plan as if trained recently" test toggle is for admins only."""
    if test_skip_break and not user.is_superuser:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail={"code": "ADMIN_ONLY"})


class ParseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=500)
    week_start: date | None = None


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


class PlanRead(BaseModel):
    id: int
    status: str
    week_start: date
    planner: str
    rules_version: str
    created_at: datetime
    activated_at: datetime | None
    setup_id: int | None
    inputs: dict[str, Any]
    modifier: dict[str, Any] | None
    volume: dict[str, Any]
    warnings: list[dict[str, Any]]
    sessions: list[SessionRead]
    block_id: int | None = None  # TASK-011: the week of an LLMPlanner block
    week_index: int | None = None
    planner_meta: dict[str, Any] | None = None
    logged_sessions: int = 0  # session logs that deleting the plan would delete
    logged_sets: int = 0


class PlanListItem(BaseModel):
    id: int
    status: str
    week_start: date
    planner: str
    created_at: datetime
    goal_mode: str
    sessions: int
    block_id: int | None = None
    week_index: int | None = None
    logged_sessions: int = 0
    logged_sets: int = 0


def _fixed_blocks() -> list[BlockRead]:
    rules = get_rules()
    out = []
    for block in rules.session.blocks:
        if block.name.value in ("warmup", "cooldown") and block.duration != "computed":
            out.append(BlockRead(name=block.name.value, duration_sec=block.duration.max))
    return out


async def _read(session: AsyncSession, plan: Plan) -> PlanRead:
    rules, cat = get_rules(), get_catalogue()
    rows = await store.plan_rows(session, plan)
    blocks = _fixed_blocks()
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
                fixed_blocks=blocks,
                items=read_items,
                removed=[RemovedSlot.model_validate(r) for r in s.removed],
                log_id=logs.get(s.id, (None, None))[0],
                log_status=logs.get(s.id, (None, None))[1],
                title=s.title,
                focus=s.focus,
            )
        )
    return PlanRead(
        id=plan.id,
        status=plan.status,
        week_start=plan.week_start,
        planner=plan.planner,
        rules_version=plan.rules_version,
        created_at=plan.created_at,
        activated_at=plan.activated_at,
        setup_id=plan.setup_id,
        inputs=plan.inputs,
        modifier=plan.modifier,
        volume=plan.volume,
        warnings=plan.warnings,
        block_id=plan.block_id,
        week_index=plan.week_index,
        planner_meta=plan.planner_meta,
        **(await _log_counts(session, [plan.id])).get(plan.id, {}),
        sessions=sessions,
    )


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
    """Generate a weekly plan with the RulePlanner (with a confirmed strategy: the strategist),
    validate it and store it as a draft."""
    require_test_admin(user, body.test_skip_break)
    profile = await session.get(Profile, user.id)
    if profile is None:
        profile = default_profile(user)
        session.add(profile)
        await session.flush()
    days_since = body.days_since_last_session
    options = GenerateOptions(
        week_start=body.week_start,
        sessions_per_week=body.sessions_per_week,
        max_session_min=body.max_session_min,
        goal_mode=body.goal_mode,
        days=tuple(body.days) if body.days else None,
        days_since_last_session=None if days_since in (None, "unknown") else int(days_since),
        skip_break_rule=body.test_skip_break,
    )
    meta = None
    try:
        if body.strategy is not None:
            rules = get_rules()
            form = form_values(profile, options, rules)
            base = await build_context(
                session, user.id, profile, options, rules, get_catalogue(), date.today()
            )
            try:
                strategy = PlanStrategy.model_validate(body.strategy)
            except ValidationError as exc:
                raise InvalidRequest("strategy", str(exc)[:300]) from None
            strategy = apply_choices(strategy, form, checks_for(base))

            async def base_context(s: PlanStrategy):
                return await build_context(
                    session, user.id, profile, strategy_request(options, s), rules,
                    get_catalogue(), date.today(),
                )  # fmt: skip

            draft, meta, used = await generate_relaxed(strategy, form, base_context)
            meta["strategy"] = used.model_dump(mode="json")
            meta = meta_json(meta)
        else:
            ctx = await build_context(
                session, user.id, profile, options, get_rules(), get_catalogue(), date.today()
            )
            draft = generate(ctx)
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
    if body.strategy_job_id is not None:
        await jobs.close_strategy(session, user.id, body.strategy_job_id, "confirmed")
    await session.commit()
    return await _read(session, plan)


@router.get("/plans", response_model=list[PlanListItem])
async def list_plans(
    user: CurrentUser,
    session: Session,
    status_: Annotated[Literal["draft", "active", "archived"] | None, Query(alias="status")] = None,
    week: date | None = None,
) -> list[PlanListItem]:
    query = select(Plan).where(Plan.user_id == user.id)
    if status_:
        query = query.where(Plan.status == status_)
    if week:
        query = query.where(Plan.week_start == _monday(week))
    plans = (await session.scalars(query.order_by(Plan.week_start.desc(), Plan.id.desc()))).all()
    counts = {}
    logs = await _log_counts(session, [p.id for p in plans])
    if plans:
        rows = await session.execute(
            select(PlanSessionRow.plan_id).where(PlanSessionRow.plan_id.in_([p.id for p in plans]))
        )
        for (pid,) in rows:
            counts[pid] = counts.get(pid, 0) + 1
    return [
        PlanListItem(
            id=p.id,
            status=p.status,
            week_start=p.week_start,
            planner=p.planner,
            created_at=p.created_at,
            goal_mode=p.inputs.get("goal_mode", ""),
            sessions=counts.get(p.id, 0),
            block_id=p.block_id,
            week_index=p.week_index,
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
            Plan.week_start == _monday(date.today()),
        )
    )
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="NO_CURRENT_PLAN")
    return await _read(session, plan)


@router.get("/plans/{plan_id}", response_model=PlanRead)
async def get_plan(plan_id: int, user: CurrentUser, session: Session) -> PlanRead:
    return await _read(session, await _owned(session, user, plan_id))


@router.post("/plans/{plan_id}/activate", response_model=PlanRead)
async def activate_plan(plan_id: int, user: CurrentUser, session: Session) -> PlanRead:
    """Make the plan the active one of its week; the previous active plan is archived."""
    plan = await _owned(session, user, plan_id)
    if (plan.inputs or {}).get("test_skip_break"):
        # TASK-012: a test plan (break rule skipped) is never activated
        raise HTTPException(status.HTTP_409_CONFLICT, detail={"code": "TEST_PLAN"})
    if plan.status != "active":
        await session.execute(
            update(Plan)
            .where(
                Plan.user_id == user.id,
                Plan.week_start == plan.week_start,
                Plan.status == "active",
                Plan.id != plan.id,
            )
            .values(status="archived")
        )
        plan.status = "active"
        plan.activated_at = datetime.now(UTC)
        await session.commit()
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
    await session.execute(delete(Plan).where(Plan.id == plan.id))
    await session.commit()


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
    await session.flush()


def _clear_explanation(irow: PlanItemRow) -> None:
    irow.explanation = None
    irow.explanation_model = None
    irow.explanation_prompt_version = None
    irow.explanation_at = None


@router.post("/plans/parse-request", response_model=ParseResult)
async def parse_plan_request(body: ParseBody, user: CurrentUser) -> ParseResult:
    """Free text -> generate options + notes (the user confirms before generating). Nothing
    from the text is stored except in the LLM call log. `source: unavailable` when the
    assistant is off, down, slow or gave an invalid answer."""
    return await parse_request(body.text, body.week_start, date.today(), get_rules(), user.id)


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
    )
    if result.value is None:
        return fallback
    irow.explanation = result.value.text.strip()
    irow.explanation_model = result.model
    irow.explanation_prompt_version = prompt.version
    irow.explanation_at = datetime.now(UTC)
    await session.commit()
    return ExplainRead(text=irow.explanation, source="llm", model=result.model)
