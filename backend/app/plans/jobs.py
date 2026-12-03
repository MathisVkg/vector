"""Planner jobs (TASK-011): slow model calls run in the background with visible steps.

Jobs run in-process as asyncio tasks (they share the gateway's one-at-a-time model slot). One
queued / running job per user; the last 50 jobs per user are kept. A job keeps running when
the client leaves; the steps and the result are stored on the job row.

Kinds:
- strategy         the goal → a plan strategy for the review card (TASK-012)
- block_start      a 4-week strategist block: outline + week 1 (a draft plan); the RulePlanner
                   builds every week from the confirmed strategy
- block_next_week  the next week of a block, from the outline and the block's strategy
- compare          up to two drafts for the same week: rules, strategist

The assistant planner (`llm`) was removed in TASK-013. Its old blocks stay readable; their next
weeks are built by the strategist with `default_strategy(form)` from the block's options.
"""

import asyncio
import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_async_sessionmaker
from app.exercises import get_catalogue
from app.llm_gateway.prompts import load_prompt
from app.planner.base import InvalidRequest, PlanRejected, WeekFocus
from app.planner.outline_call import WeekResult, ask_outline, meta_json, planner_model
from app.planner.strategy import FormValues, PlanStrategy, apply_choices, default_strategy
from app.planner.strategy_call import ask_strategy, checks_for
from app.plans import store
from app.plans.service import (
    GenerateOptions,
    PlanInvalid,
    build_context,
    form_values,
    generate,
    generate_relaxed,
    strategy_request,
    with_strategy,
)
from app.plans.tables import Plan, PlanBlock, PlanItemRow, PlannerJob, PlanSessionRow
from app.profiles.tables import Profile, User
from app.profiles.users import default_profile
from app.rules import get_rules
from app.tracking.tables import SessionLog, SetLog

logger = logging.getLogger(__name__)

KEEP_JOBS = 50
LEGACY_NOTE = "This block was planned by the assistant; its next weeks are built from your options."
_tasks: set[asyncio.Task] = set()  # strong references while running


class JobBusy(Exception):
    def __init__(self, job_id: int):
        self.job_id = job_id
        super().__init__(f"job {job_id} is running")


# --- creating and listing ------------------------------------------------------------------


async def create_job(
    session: AsyncSession, user_id: uuid.UUID, kind: str, request: dict[str, Any]
) -> PlannerJob:
    busy = await session.scalar(
        select(PlannerJob.id).where(
            PlannerJob.user_id == user_id, PlannerJob.status.in_(("queued", "running"))
        )
    )
    if busy is not None:
        raise JobBusy(busy)
    job = PlannerJob(user_id=user_id, kind=kind, status="queued", request=request, steps=[])
    session.add(job)
    await session.flush()
    # keep the newest KEEP_JOBS per user
    cutoff = await session.scalar(
        select(PlannerJob.id)
        .where(PlannerJob.user_id == user_id)
        .order_by(PlannerJob.id.desc())
        .offset(KEEP_JOBS)
        .limit(1)
    )
    if cutoff is not None:
        await session.execute(
            delete(PlannerJob).where(PlannerJob.user_id == user_id, PlannerJob.id <= cutoff)
        )
    await session.commit()
    return job


def launch(job_id: int) -> None:
    task = asyncio.create_task(run_job(job_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def fail_interrupted() -> None:
    """At startup: jobs left queued / running by a restart can't finish."""
    try:
        async with get_async_sessionmaker()() as s:
            await s.execute(
                update(PlannerJob)
                .where(PlannerJob.status.in_(("queued", "running")))
                .values(
                    status="failed",
                    error="Interrupted by a restart.",
                    finished_at=datetime.now(UTC),
                )  # fmt: skip
            )
            await s.commit()
    except Exception:  # migrations not applied yet: nothing to do
        logger.exception("Could not mark interrupted planner jobs")


# --- running ------------------------------------------------------------------------------


class Steps:
    """Writes the job's steps as they happen (own short sessions: never holds a lock)."""

    def __init__(self, job_id: int) -> None:
        self.job_id = job_id

    async def __call__(self, key: str, status: str, detail: str | None) -> None:
        async with get_async_sessionmaker()() as s:
            job = await s.get(PlannerJob, self.job_id)
            if job is None:
                return
            steps = [dict(x) for x in job.steps or []]
            entry = {"key": key, "status": status, "detail": detail,
                     "at": datetime.now(UTC).isoformat()}  # fmt: skip
            for i, x in enumerate(steps):
                if x["key"] == key:
                    steps[i] = entry
                    break
            else:
                steps.append(entry)
            job.steps = steps
            await s.commit()


async def _finish(job_id: int, status: str, result: dict | None, error: str | None) -> None:
    async with get_async_sessionmaker()() as s:
        job = await s.get(PlannerJob, job_id)
        if job is None:
            return
        job.status = status
        job.result = result
        job.error = error
        job.finished_at = datetime.now(UTC)
        await s.commit()


async def run_job(job_id: int) -> None:
    async with get_async_sessionmaker()() as s:
        job = await s.get(PlannerJob, job_id)
        if job is None:
            return
        job.status = "running"
        job.started_at = datetime.now(UTC)
        kind, request, user_id = job.kind, dict(job.request), job.user_id
        await s.commit()
    steps = Steps(job_id)
    try:
        runner = {"block_start": _block_start, "block_next_week": _block_next_week,
                  "compare": _compare, "strategy": _strategy}[kind]  # fmt: skip
        result = await runner(user_id, request, steps)
        await steps("done", "done", None)
        await _finish(job_id, "done", result, None)
    except (InvalidRequest, PlanRejected, PlanInvalid, ValueError) as exc:
        await _finish(job_id, "failed", None, _message(exc))
    except Exception as exc:  # never leave a job running
        logger.exception("Planner job %s failed", job_id)
        await _finish(job_id, "failed", None, f"Unexpected error: {type(exc).__name__}")


def _message(exc: Exception) -> str:
    if isinstance(exc, InvalidRequest):
        return f"{exc.field}: {exc.message}"
    if isinstance(exc, PlanRejected):
        return f"No plan fits these options ({exc.code})."
    if isinstance(exc, PlanInvalid):
        return "The plan failed the rules check."
    return str(exc)


def options_from(request: dict[str, Any]) -> GenerateOptions:
    since = request.get("days_since_last_session")
    return GenerateOptions(
        week_start=date.fromisoformat(request["week_start"]) if request.get("week_start") else None,
        sessions_per_week=request.get("sessions_per_week"),
        max_session_min=request.get("max_session_min"),
        goal_mode=request.get("goal_mode"),
        days=tuple(request["days"]) if request.get("days") else None,
        days_since_last_session=None if since in (None, "unknown") else int(since),
        skip_break_rule=bool(request.get("test_skip_break")),
    )


async def _context(user_id: uuid.UUID, request: dict[str, Any]):
    """Build the planner context in a short session (nothing stays open during model calls)."""
    async with get_async_sessionmaker()() as s:
        user = await s.get(User, user_id)
        profile = await s.get(Profile, user_id) or default_profile(user)
        ctx = await build_context(
            s, user_id, profile, options_from(request), get_rules(), get_catalogue(), date.today()
        )
        await s.rollback()
    return ctx


async def _form(user_id: uuid.UUID, request: dict[str, Any]) -> FormValues:
    async with get_async_sessionmaker()() as s:
        user = await s.get(User, user_id)
        profile = await s.get(Profile, user_id) or default_profile(user)
        form = form_values(profile, options_from(request), get_rules())
        await s.rollback()
    return form


async def _strategy_for(
    user_id: uuid.UUID, request: dict[str, Any], steps: "Steps", goal: str
) -> tuple[PlanStrategy, dict[str, Any]]:
    """The confirmed strategy of the request (checked again), or a new one from the goal."""
    form = await _form(user_id, request)
    ctx = await _context(user_id, request)
    if request.get("strategy"):
        strategy = apply_choices(PlanStrategy.model_validate(request["strategy"]), form,
                                 checks_for(ctx))  # fmt: skip
        return strategy, {"confirmed": True}
    if not goal.strip():
        return default_strategy(form), {"default": True}
    await steps("strategy", "running", None)
    strategy, meta = await ask_strategy(ctx, form, goal, user_id)
    await steps("strategy", "done" if not strategy.fallback else "failed",
                "; ".join(strategy.notes[:2]) or None)  # fmt: skip
    return strategy, meta


async def _base_context(user_id: uuid.UUID, request: dict[str, Any], strategy: PlanStrategy):
    """The planner context of the strategy's request (the strategy is not attached)."""
    options = strategy_request(options_from(request), strategy)
    async with get_async_sessionmaker()() as s:
        user = await s.get(User, user_id)
        profile = await s.get(Profile, user_id) or default_profile(user)
        ctx = await build_context(
            s, user_id, profile, options, get_rules(), get_catalogue(), date.today()
        )
        await s.rollback()
    return ctx


def focus_view(outline: dict, n: int, focus: WeekFocus, meta: dict) -> dict | None:
    """What the plan page says about the week's focus (TASK-013, F): the outline's focus text,
    the preset and how many items got a set; None without a focus preset."""
    if focus.preset is None:
        return None
    weeks = outline.get("weeks") or []
    text = (weeks[n - 1].get("focus") if 0 < n <= len(weeks) else None) or None
    changed = [c for c in meta.get("week_focus") or [] if c.startswith("+")]
    return {"week": n, "focus": text, "preset": focus.preset, "sets_added": len(changed)}


def week_focus(outline: dict, n: int, strategy: PlanStrategy) -> WeekFocus:
    weeks = outline.get("weeks") or []
    w = weeks[n - 1] if 0 < n <= len(weeks) else {}
    preset = w.get("emphasis")
    return WeekFocus(
        volume_level=w.get("volume_level", "normal"),
        deload=bool(w.get("deload")),
        preset=preset if preset in strategy.emphasis else None,
    )


async def _strategist_week(
    user_id: uuid.UUID, request: dict[str, Any], strategy: PlanStrategy, focus=None
) -> WeekResult:
    """The week the RulePlanner builds from the strategy; relaxed when it can't (TASK-013)."""
    form = await _form(user_id, request)
    draft, meta, used = await generate_relaxed(
        strategy, form, lambda s: _base_context(user_id, request, s), focus
    )
    meta["strategy"] = used.model_dump(mode="json")
    return WeekResult(draft=draft, meta=meta)


async def _strategy(user_id: uuid.UUID, request: dict, steps: "Steps") -> dict:
    """The review card's strategy (nothing is planned yet)."""
    strategy, meta = await _strategy_for(user_id, {**request, "strategy": None}, steps,
                                         request.get("goal") or "")  # fmt: skip
    form = await _form(user_id, request)
    return {"strategy": strategy.model_dump(mode="json"), "meta": meta,
            "form": {"mode": form.goal_mode, "sessions_per_week": form.sessions_per_week,
                     "max_session_min": form.max_session_min, "days": list(form.days),
                     "finisher": form.finisher}}  # fmt: skip


async def _save_week(
    user_id: uuid.UUID, week: WeekResult, *, block_id: int | None, week_index: int | None
) -> int:
    async with get_async_sessionmaker()() as s:
        plan = await store.save_draft(
            s, user_id, week.draft, block_id=block_id, week_index=week_index,
            meta=meta_json(week.meta), session_info=week.sessions, notes=week.notes,
            notes_model=week.meta.get("model"),
        )  # fmt: skip
        await s.commit()
        return plan.id


def _week_result(week: WeekResult, plan_id: int) -> dict[str, Any]:
    return {"plan_id": plan_id}


async def _block_start(user_id: uuid.UUID, request: dict, steps: Steps) -> dict:
    goal = request["goal"]
    strategy, smeta = await _strategy_for(user_id, request, steps, goal)
    ctx = with_strategy(await _base_context(user_id, request, strategy), strategy)
    outline = await ask_outline(ctx, goal, user_id, steps)
    await steps("rules", "running", None)
    focus = week_focus(outline.outline, 1, strategy)
    week = await _strategist_week(user_id, request, strategy, focus)
    week.meta["week_focus_view"] = focus_view(outline.outline, 1, focus, week.meta)
    await steps("rules", "done", None)
    await steps("save", "running", None)
    options = {
        "week_start": ctx.request.week_start.isoformat(),
        "sessions_per_week": ctx.request.sessions_per_week,
        "max_session_min": ctx.request.max_session_min,
        "goal_mode": ctx.request.goal_mode.value,
        "days": list(ctx.request.days),
    }
    if request.get("test_skip_break"):
        options["test_skip_break"] = True
    async with get_async_sessionmaker()() as s:
        block = PlanBlock(
            user_id=user_id, goal=goal, start_week=ctx.request.week_start, weeks=4,
            outline=outline.outline, options=options, planner="strategist",
            model=planner_model(),
            prompt_versions={"planner_strategy": load_prompt("planner_strategy").version,
                             "planner_outline": load_prompt("planner_outline").version},
            status="active", strategy=strategy.model_dump(mode="json"),
        )  # fmt: skip
        s.add(block)
        await s.commit()
        block_id = block.id
    week.meta["outline"] = meta_json(outline.meta) | {"from_model": outline.from_model}
    week.meta["strategy_call"] = meta_json(smeta)
    plan_id = await _save_week(user_id, week, block_id=block_id, week_index=1)
    await steps("save", "done", None)
    return {"block_id": block_id, **_week_result(week, plan_id), "strategy_notes": strategy.notes}


async def last_week_summary(session: AsyncSession, plan: Plan) -> dict[str, Any]:
    """What the previous week of a block looked like: planned vs. done, efforts."""
    rows = await store.plan_rows(session, plan)
    cat = get_catalogue()
    logs = (await session.scalars(select(SessionLog).where(SessionLog.plan_id == plan.id))).all()
    done = {
        item_id: n
        for item_id, n in (
            await session.execute(
                select(SetLog.plan_item_id, func.count())
                .join(SessionLog, SessionLog.id == SetLog.session_log_id)
                .where(SessionLog.plan_id == plan.id, SessionLog.status == "completed")
                .group_by(SetLog.plan_item_id)
            )
        ).all()
    }
    sessions = []
    for srow, items in rows:
        status = next((lg.status for lg in logs if lg.plan_session_id == srow.id
                       and lg.status == "completed"), "not logged")  # fmt: skip
        sessions.append({
            "day": srow.weekday,
            "status": status,
            "items": [
                {"id": i.exercise_id, "name": (cat.get(i.exercise_id).name
                                               if cat.get(i.exercise_id) else i.exercise_id),
                 "sets_planned": i.sets, "sets_done": done.get(i.id, 0)}
                for i in items
            ],
        })  # fmt: skip
    return {
        "week_index": plan.week_index,
        "sessions": sessions,
        "efforts": [lg.effort for lg in logs if lg.status == "completed" and lg.effort],
    }


async def _block_next_week(user_id: uuid.UUID, request: dict, steps: Steps) -> dict:
    block_id = int(request["block_id"])
    async with get_async_sessionmaker()() as s:
        block = await s.get(PlanBlock, block_id)
        if block is None or block.user_id != user_id:
            raise ValueError("Block not found.")
        prev = await s.scalar(
            select(Plan).where(Plan.block_id == block.id).order_by(Plan.week_index.desc()).limit(1)
        )
        if prev is None:
            raise ValueError("The previous week has no plan.")
        n = (prev.week_index or 0) + 1
        if n > block.weeks:
            raise ValueError("The block is complete.")
        last_week = await last_week_summary(s, prev)
        options = dict(block.options)
        outline, goal = dict(block.outline), block.goal
        planner_kind, strategy_data = block.planner, block.strategy
        options["week_start"] = (block.start_week + timedelta(weeks=n - 1)).isoformat()
        await s.rollback()
    # the block's (latest) strategy; the RulePlanner builds the week, no model call. Old
    # assistant blocks (TASK-013): the default strategy from the block's options.
    if planner_kind == "strategist" and strategy_data:
        strategy = PlanStrategy.model_validate(strategy_data)
    else:
        strategy = default_strategy(await _form(user_id, options))
        strategy = strategy.model_copy(update={"notes": [LEGACY_NOTE]})
    await steps("rules", "running", None)
    focus = week_focus(outline, n, strategy)
    week = await _strategist_week(user_id, options, strategy, focus)
    week.meta["week_focus_view"] = focus_view(outline, n, focus, week.meta)
    mod = week.draft.modifier
    if (
        mod is not None
        and mod.kind == "return_from_break"
        and not any(s["status"] == "completed" for s in last_week["sessions"])
    ):  # the break rule made this week easier: say why (TASK-013, F)
        week.meta["no_logs_last_week"] = True
    week.meta["last_week"] = last_week
    week.meta["goal"] = goal
    await steps("rules", "done", None)
    await steps("save", "running", None)
    plan_id = await _save_week(user_id, week, block_id=block_id, week_index=n)
    if n == 4:
        async with get_async_sessionmaker()() as s:
            await s.execute(
                update(PlanBlock).where(PlanBlock.id == block_id).values(status="completed")
            )
            await s.commit()
    await steps("save", "done", None)
    return {"block_id": block_id, "week_index": n, **_week_result(week, plan_id)}


COLUMNS = ("rules", "strategist")


async def _compare(user_id: uuid.UUID, request: dict, steps: Steps) -> dict:
    """Up to two columns for the same week: Rules (the default strategy = today's RulePlanner)
    and Strategist (the strategy from the goal)."""
    columns = [c for c in COLUMNS if c in (request.get("columns") or COLUMNS)]
    if not columns:
        raise ValueError("Pick at least one column.")
    ctx = await _context(user_id, request)
    raw_goal = (request.get("goal") or "").strip()
    out: dict[str, Any] = {"columns": columns}
    if "rules" in columns:
        await steps("rules", "running", None)
        rule_draft = generate(ctx)
        async with get_async_sessionmaker()() as s:
            meta = {"planner": "rule", "compare": True}
            rule_plan = await store.save_draft(s, user_id, rule_draft, meta=meta)
            await s.commit()
            out["rule_plan_id"] = rule_plan.id
        await steps("rules", "done", None)
    if "strategist" in columns:
        strategy, smeta = await _strategy_for(user_id, request, steps, raw_goal)
        week = await _strategist_week(user_id, request, strategy)
        week.meta["compare"] = True
        week.meta["strategy_call"] = meta_json(smeta)
        out["strategist_plan_id"] = await _save_week(user_id, week, block_id=None,
                                                     week_index=None)  # fmt: skip
        out["strategy"] = strategy.model_dump(mode="json")
    return out


# --- the pending strategy review (TASK-013, D) ------------------------------------------------

PENDING_HOURS = 24


async def pending_strategy(session: AsyncSession, user_id: uuid.UUID) -> PlannerJob | None:
    """The user's last strategy job, when it finished with a strategy within `PENDING_HOURS`
    and was neither confirmed nor discarded: the Plan sheet shows its review card again."""
    job = await session.scalar(
        select(PlannerJob)
        .where(PlannerJob.user_id == user_id, PlannerJob.kind == "strategy")
        .order_by(PlannerJob.id.desc())
        .limit(1)
    )
    if job is None or job.status != "done" or not (job.result or {}).get("strategy"):
        return None
    if (job.result or {}).get("closed"):
        return None
    finished = job.finished_at
    if finished is not None and finished.tzinfo is None:
        finished = finished.replace(tzinfo=UTC)
    if finished is None or datetime.now(UTC) - finished > timedelta(hours=PENDING_HOURS):
        return None
    return job


async def close_strategy(
    session: AsyncSession, user_id: uuid.UUID, job_id: int, how: str, strategy: dict | None = None
) -> PlannerJob | None:
    """Mark a strategy review `confirmed` or `discarded` (the caller commits). Edits made on
    the card are kept with it (`strategy`) so a reload shows them."""
    job = await session.get(PlannerJob, job_id)
    if job is None or job.user_id != user_id or job.kind != "strategy":
        return None
    result = dict(job.result or {})
    if how == "edited":
        result["strategy"] = strategy
    else:
        result["closed"] = how
    job.result = result
    return job


async def delete_counts(session: AsyncSession, plan_ids: list[int]) -> dict[str, int]:
    if not plan_ids:
        return {"logged_sessions": 0, "logged_sets": 0}
    sessions = await session.scalar(
        select(func.count()).select_from(SessionLog).where(SessionLog.plan_id.in_(plan_ids))
    )
    sets = await session.scalar(
        select(func.count())
        .select_from(SetLog)
        .join(SessionLog, SessionLog.id == SetLog.session_log_id)
        .where(SessionLog.plan_id.in_(plan_ids))
    )
    return {"logged_sessions": sessions or 0, "logged_sets": sets or 0}


__all__ = ["JobBusy", "PlanItemRow", "PlanSessionRow", "create_job", "delete_counts", "launch"]
