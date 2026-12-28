"""Planner jobs (TASK-011; TASK-014: one Plan flow): slower planner runs in the background with
visible steps.

Jobs run in-process as asyncio tasks (they share the gateway's one-at-a-time model slot). One
queued / running job per user; the last 50 jobs per user are kept. A job keeps running when
the client leaves; the steps and the result are stored on the job row.

Kinds (TASK-014):
- block_start      a 4-week block for a goal: the outline (the model's texts, else the
                   template) and week 1; every week is built by the RulePlanner from the goal
                   profile + the form
- block_next_week  the next week of a block, from the block's goal and options
- goal_test        admin: one test week per goal for the same frame (the goal tester)

A job can be stopped (`stop_job`): the task is cancelled (an in-flight model request is
aborted) and the steps check the status between steps. The block / plans are saved in one
transaction at the end, which checks the job was not stopped: a stopped job keeps nothing.

Old blocks without a goal (TASK-012 / 013 strategist and assistant blocks) continue as
General fitness with their stored presets and a `no_goal_block` note.
"""

import asyncio
import logging
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock
from app.db import get_async_sessionmaker
from app.exercises import get_catalogue
from app.llm_gateway import client as llm_client
from app.llm_gateway.prompts import load_prompt
from app.planner.base import InvalidRequest, PlanRejected
from app.planner.outline_call import (
    OutlineResult,
    ask_outline,
    block_weeks,
    meta_json,
    planner_model,
    template_outline,
)
from app.planner.strategy import PlanStrategy, clamp, note
from app.plans import store
from app.plans.service import (
    GenerateOptions,
    PlanInvalid,
    WeekFocus,
    build_context,
    goal_options,
    goal_week_focus,
    plan_for_goal,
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
KINDS = ("block_start", "block_next_week", "goal_test")
_running: dict[int, asyncio.Task] = {}  # job id -> task (strong references while running)


class JobBusy(Exception):
    def __init__(self, job_id: int):
        self.job_id = job_id
        super().__init__(f"job {job_id} is running")


class JobStopped(Exception):
    """The user stopped the job (checked between steps and before saving)."""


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
    _running[job_id] = task
    task.add_done_callback(lambda _t: _running.pop(job_id, None))


async def stop_job(session: AsyncSession, job: PlannerJob) -> bool:
    """Stop a queued / running job (the caller checked the owner). False: already finished."""
    if job.status not in ("queued", "running"):
        return False
    job.status = "stopped"
    job.finished_at = datetime.now(UTC)
    await session.commit()
    task = _running.get(job.id)
    if task is not None and not task.done():
        task.cancel()  # aborts an in-flight model request
    return True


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


async def forget_jobs(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    block_id: int | None = None,
    plan_ids: list[int] | tuple[int, ...] = (),
) -> None:
    """Delete the finished jobs whose result is a deleted block or plan (their card goes away,
    TASK-014 F3). The caller commits."""
    rows = (
        await session.scalars(
            select(PlannerJob).where(
                PlannerJob.user_id == user_id,
                PlannerJob.status.not_in(("queued", "running")),
            )
        )
    ).all()
    plans = set(plan_ids)
    for job in rows:
        result = job.result or {}
        ids = {result.get("plan_id"), *(p.get("plan_id") for p in result.get("plans") or [])}
        if (block_id is not None and result.get("block_id") == block_id) or (plans & ids):
            await session.delete(job)


# --- running ------------------------------------------------------------------------------


class Steps:
    """Writes the job's steps as they happen (own short sessions: never holds a lock). Raises
    `JobStopped` when the job was stopped."""

    def __init__(self, job_id: int) -> None:
        self.job_id = job_id

    async def __call__(self, key: str, status: str, detail: str | None) -> None:
        async with get_async_sessionmaker()() as s:
            job = await s.get(PlannerJob, self.job_id)
            if job is None or job.status == "stopped":
                raise JobStopped()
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


async def _check_running(session: AsyncSession, job_id: int) -> None:
    """In the saving transaction: a stopped job keeps nothing."""
    status = await session.scalar(select(PlannerJob.status).where(PlannerJob.id == job_id))
    if status != "running":
        raise JobStopped()


async def _finish(job_id: int, status: str, result: dict | None, error: str | None) -> None:
    async with get_async_sessionmaker()() as s:
        job = await s.get(PlannerJob, job_id)
        if job is None or job.status == "stopped":
            return
        job.status = status
        job.result = result
        job.error = error
        job.finished_at = datetime.now(UTC)
        await s.commit()


async def run_job(job_id: int) -> None:
    async with get_async_sessionmaker()() as s:
        job = await s.get(PlannerJob, job_id)
        if job is None or job.status != "queued":
            return
        job.status = "running"
        job.started_at = datetime.now(UTC)
        kind, request, user_id = job.kind, dict(job.request), job.user_id
        await s.commit()
    steps = Steps(job_id)
    try:
        runner = {"block_start": _block_start, "block_next_week": _block_next_week,
                  "goal_test": _goal_test}[kind]  # fmt: skip
        result = await runner(user_id, request, steps)
        await _finish(job_id, "done", result, None)
    except (JobStopped, asyncio.CancelledError):
        logger.info("Planner job %s stopped", job_id)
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
        goal_id=request.get("goal_id"),
        other_sport_days=tuple(request.get("other_sport_days") or ()),
        extra_focus=request.get("extra_focus") or None,
        prefer=tuple(request.get("prefer") or ()),
        avoid=tuple(request.get("avoid") or ()),
        mobility=request.get("mobility"),  # TASK-021
        setup_id=request.get("setup_id"),  # TASK-026
    )


async def _profile(s: AsyncSession, user_id: uuid.UUID) -> Profile:
    user = await s.get(User, user_id)
    return await s.get(Profile, user_id) or default_profile(user)


def transient_profile(profile: Profile, **changes: Any) -> Profile:
    """A copy of the profile that is never saved (the goal tester's level)."""
    values = {c.name: getattr(profile, c.name) for c in Profile.__table__.columns}
    return Profile(**(values | changes))


def _save_week(s: AsyncSession, user_id: uuid.UUID, draft, meta: dict, **kw):
    return store.save_draft(s, user_id, draft, meta=meta_json(meta), **kw)


def legacy_update(old: dict | None):
    """An old block without a goal: General fitness + its stored presets, with a note."""
    presets = list((old or {}).get("emphasis") or [])

    def update_(strategy: PlanStrategy, form, checks) -> PlanStrategy:
        s = strategy.model_copy(update={"emphasis": presets[:2], "extra_focus": None})
        s = clamp(s, form, checks)
        return s.model_copy(update={"notes": [*s.notes, note("no_goal_block")]})

    return update_


def focus_view(outline: dict, n: int, focus: WeekFocus | None, meta: dict) -> dict | None:
    """What the plan page says about the week's focus (TASK-013, F): the outline's focus text,
    the preset and how many items got a set; None without a focus preset."""
    if focus is None or focus.preset is None:
        return None
    weeks = outline.get("weeks") or []
    week = weeks[n - 1] if 0 < n <= len(weeks) else {}
    text = week.get("focus") or None  # an old block's model title
    code = " week_focus"  # 0.4.1: the high week's sets (block_high_week) are not the focus's
    changed = [c for c in meta.get("week_focus") or [] if c.startswith("+") and c.endswith(code)]
    view = {"week": n, "focus": text, "title_keys": week.get("title_keys"),
            "preset": focus.preset, "sets_added": len(changed)}  # fmt: skip
    if not changed:  # TASK-020 F1: say why nothing changed
        view["none_reason"] = none_reason(meta.get("week_focus") or [], focus.preset)
    return view


def none_reason(lines: list[str], preset: str | None) -> dict:
    """Why the week's focus added no set: {"key": max_sets | no_time | weekly_max | lighter_week,
    "muscle": … (weekly_max: the muscle that hit its maximum, e.g. upper_back for a pulling
    focus)}. `preset` is kept for the caller's context."""
    for line in lines:
        if line.startswith("no change: a lighter week"):
            return {"key": "lighter_week"}
        if line.startswith("why: "):
            parts = line[5:].split(" ")
            out: dict = {"key": parts[0]}
            if parts[0] == "weekly_max" and len(parts) > 1:
                out["muscle"] = parts[1]
            return out
    return {"key": "max_sets"}


async def _today(user_id: uuid.UUID):
    """TASK-017: today in the user's time zone."""
    async with get_async_sessionmaker()() as s:
        return await clock.today_for(s, user_id)


async def _block_start(user_id: uuid.UUID, request: dict, steps: Steps) -> dict:
    rules, cat, today = get_rules(), get_catalogue(), await _today(user_id)
    await steps("rules", "running", None)
    async with get_async_sessionmaker()() as s:
        profile = await _profile(s, user_id)
        options = goal_options(options_from(request), profile, rules)
        draft, meta, strategy = await plan_for_goal(
            s, user_id, profile, options, rules, cat, today, week_index=1
        )
        if started_info := meta.get("started_week"):  # TASK-016: spaced as the week asked for
            options = replace(options, spacing_sessions=started_info["requested_sessions"])
        ctx = with_strategy(
            await build_context(
                s, user_id, profile, strategy_request(options, strategy), rules, cat, today
            ),  # fmt: skip
            strategy,
        )
        await s.rollback()
    await steps("rules", "done", None)
    goal = rules.goals.get(strategy.goal_id or "")
    text = (request.get("goal_text") or "").strip()
    weeks = block_weeks(goal, strategy.emphasis)  # the goal's block: levels, presets, ramp
    if llm_client.configured():
        outline = await ask_outline(ctx, text or (goal.id if goal else ""), user_id, steps, weeks)
    else:
        outline = OutlineResult(template_outline(weeks), {"fallback_reason": "assistant off"},
                                False)  # fmt: skip
    out = dict(outline.outline)
    meta["week_focus_view"] = focus_view(out, 1, goal_week_focus(rules, strategy, 1), meta)
    await steps("save", "running", None)
    meta["outline"] = meta_json(outline.meta) | {"from_model": outline.from_model}
    # TASK-026: the setup is the block's own column, not an option
    dropped = ("week_start", "days_since_last_session", "setup_id")
    keep = {k: v for k, v in request.items() if k not in dropped}
    # TASK-016: a block started in a started week keeps the full week for weeks 2–4
    started = meta.get("started_week") or {}
    block_options = keep | {
        "goal_id": strategy.goal_id,
        "week_start": draft.week_start.isoformat(),
        "sessions_per_week": started.get("requested_sessions", strategy.sessions_per_week),
        "max_session_min": strategy.max_session_min,
        "goal_mode": strategy.goal_mode().value,
        "days": list(started.get("requested_days", strategy.days)),
    }
    async with get_async_sessionmaker()() as s:
        await _check_running(s, steps.job_id)
        block = PlanBlock(
            user_id=user_id, goal=(text or strategy.goal_id or "")[:1000],
            start_week=draft.week_start, weeks=4, outline=out, options=block_options,
            planner="strategist", model=planner_model() if outline.from_model else "",
            prompt_versions={"planner_outline": load_prompt("planner_outline").version},
            status="active", strategy=strategy.model_dump(mode="json"), goal_id=strategy.goal_id,
            setup_id=draft.inputs.setup_id,
        )  # fmt: skip
        # one active block per user (TASK-015): the earlier one is archived, its weeks stay
        await s.execute(
            update(PlanBlock)
            .where(PlanBlock.user_id == user_id, PlanBlock.status == "active")
            .values(status="archived")
        )
        s.add(block)
        await s.flush()
        plan = await _save_week(s, user_id, draft, meta, block_id=block.id, week_index=1)
        await _remember_goal(s, user_id, strategy.goal_id, request.get("mobility"))
        await s.commit()
        block_id, plan_id = block.id, plan.id
    await steps("save", "done", None)
    return {"block_id": block_id, "plan_id": plan_id}


async def _remember_goal(
    s: AsyncSession, user_id: uuid.UUID, goal_id: str | None, mobility: dict | None = None
) -> None:
    """The Plan sheet's default goal is the profile's last goal. TASK-022: the sheet's mobility
    settings are the block's only (`mobility` is ignored); Profile → Mobility is the default."""
    del mobility
    profile = await s.get(Profile, user_id)
    if profile is not None and goal_id:
        profile.goal_id = goal_id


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
        if store.is_mobility_session(srow):
            continue  # TASK-021: rest-day mobility isn't a training session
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
    rules, cat, today = get_rules(), get_catalogue(), await _today(user_id)
    await steps("rules", "running", None)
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
        opts = dict(block.options)
        block_outline = dict(block.outline or {})
        opts["week_start"] = (block.start_week + timedelta(weeks=n - 1)).isoformat()
        opts.pop("days_since_last_session", None)
        opts["setup_id"] = block.setup_id  # TASK-026: the block's setup, not today's default
        update_ = None
        if not block.goal_id:  # an old block (TASK-012 / 013): General fitness + its presets
            opts["goal_id"] = rules.goals.default_goal
            opts.pop("goal_mode", None)
            update_ = legacy_update(block.strategy)
        profile = await _profile(s, user_id)
        draft, meta, strategy = await plan_for_goal(
            s, user_id, profile, options_from(opts), rules, cat, today, week_index=n,
            strategy_update=update_,
        )  # fmt: skip
        await s.rollback()
    mod = draft.modifier
    if (
        mod is not None
        and mod.kind == "return_from_break"
        and not any(x["status"] == "completed" for x in last_week["sessions"])
    ):  # the break rule made this week easier: say why (TASK-013, F)
        meta["no_logs_last_week"] = True
    meta["last_week"] = last_week
    meta["week_focus_view"] = focus_view(
        block_outline, n, goal_week_focus(rules, strategy, n), meta
    )
    await steps("rules", "done", None)
    await steps("save", "running", None)
    async with get_async_sessionmaker()() as s:
        await _check_running(s, steps.job_id)
        plan = await _save_week(s, user_id, draft, meta, block_id=block_id, week_index=n)
        if n >= 4:
            await s.execute(
                update(PlanBlock).where(PlanBlock.id == block_id).values(status="completed")
            )
        await s.commit()
        plan_id = plan.id
    await steps("save", "done", None)
    return {"block_id": block_id, "week_index": n, "plan_id": plan_id}


async def _goal_test(user_id: uuid.UUID, request: dict, steps: Steps) -> dict:
    """Admin: one test week per goal for the same frame (test toggle forced on). The plans are
    marked `goal_test` (hidden in the plan list) and can't be activated."""
    rules, cat, today = get_rules(), get_catalogue(), await _today(user_id)
    goals = [g for g in request.get("goals") or [] if rules.goals.get(g)]
    if not goals:
        raise ValueError("Pick at least one goal.")
    results: list[dict[str, Any]] = []
    drafts = []
    async with get_async_sessionmaker()() as s:
        profile = await _profile(s, user_id)
        if request.get("level"):
            profile = transient_profile(profile, level=request["level"])
        for goal_id in goals:
            await steps(f"goal:{goal_id}", "running", None)
            # TASK-021: the tester's mobility toggle (default settings) wins over the profile
            mobility = {"enabled": bool(request.get("mobility"))}
            opts = options_from({**request, "goal_id": goal_id, "test_skip_break": True,
                                 "goal_mode": None, "mobility": mobility})  # fmt: skip
            try:
                draft, meta, _ = await plan_for_goal(s, user_id, profile, opts, rules, cat, today)
            except (InvalidRequest, PlanRejected, PlanInvalid) as exc:
                results.append({"goal_id": goal_id, "error": _message(exc)})
                await steps(f"goal:{goal_id}", "failed", _message(exc))
                continue
            meta["goal_test"] = {"job_id": steps.job_id, "goal_id": goal_id}
            drafts.append((goal_id, draft, meta))
            await steps(f"goal:{goal_id}", "done", None)
        await s.rollback()
    await steps("save", "running", None)
    async with get_async_sessionmaker()() as s:
        await _check_running(s, steps.job_id)
        saved = []
        for goal_id, draft, meta in drafts:
            plan = await _save_week(s, user_id, draft, meta)
            saved.append((goal_id, plan))
        await s.commit()
        results += [{"goal_id": g, "plan_id": p.id} for g, p in saved]
    await steps("save", "done", None)
    order = {g: i for i, g in enumerate(goals)}
    results.sort(key=lambda r: order[r["goal_id"]])
    return {
        "plans": results,
        "frame": {
            k: request.get(k)
            for k in ("sessions_per_week", "max_session_min", "days", "other_sport_days", "level")
        },
    }


def is_goal_test(plan: Plan) -> bool:
    return bool((plan.planner_meta or {}).get("goal_test"))


async def logged_plan_ids(session: AsyncSession, plan_ids: list[int]) -> set[int]:
    """The plans with at least one session log (their history is kept, TASK-015)."""
    if not plan_ids:
        return set()
    rows = await session.scalars(
        select(SessionLog.plan_id).where(SessionLog.plan_id.in_(plan_ids)).distinct()
    )
    return set(rows.all())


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


__all__ = [
    "KINDS",
    "JobBusy",
    "PlanItemRow",
    "PlanSessionRow",
    "create_job",
    "delete_counts",
    "launch",
    "stop_job",
]
