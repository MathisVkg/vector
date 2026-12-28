"""Completed session logs → the planner's `TrainingLog` (§7, §8, §9), and history summaries.

Only `completed` sessions count for progression; abandoned ones are ignored. Pain flags are
health data: they are only read when the user has given health consent.
"""

import uuid
from collections import defaultdict
from datetime import date, timedelta
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.planner.base import ExerciseLog, LoggedSet, TrainingLog
from app.plans.store import row_item
from app.plans.tables import Plan, PlanItemRow, PlanSessionRow
from app.rules.models import TimeCorrection
from app.tracking.tables import ActivityLog, PainFlag, SessionLog, SetLog

HISTORY_SESSIONS = 60  # enough for stalls and blocks; older logs don't change the next week
PAIN_DAYS = 7  # recovery.yaml pain_flag.exclude_days (read from the rules by the caller)


async def training_log(
    session: AsyncSession, user_id: uuid.UUID, before: date, climbing_window: tuple[date, date]
) -> TrainingLog:
    """Completed sessions before `before` (newest first) and the climbing days in the window."""
    logs = (
        await session.scalars(
            select(SessionLog)
            .where(
                SessionLog.user_id == user_id,
                SessionLog.status == "completed",
                SessionLog.kind == "training",  # TASK-021: mobility never counts (§19)
                SessionLog.date < before,
            )
            .order_by(SessionLog.date.desc(), SessionLog.id.desc())
            .limit(HISTORY_SESSIONS)
        )
    ).all()
    by_exercise: dict[str, list[ExerciseLog]] = defaultdict(list)
    if logs:
        sets = (
            await session.scalars(
                select(SetLog)
                .where(SetLog.session_log_id.in_([s.id for s in logs]))
                .order_by(SetLog.session_log_id, SetLog.plan_item_id, SetLog.set_index)
            )
        ).all()
        item_ids = {s.plan_item_id for s in sets if s.plan_item_id is not None}
        items = {
            r.id: r
            for r in (
                await session.scalars(select(PlanItemRow).where(PlanItemRow.id.in_(item_ids)))
            ).all()
        }
        grouped: dict[tuple[int, str], list[SetLog]] = defaultdict(list)
        for s in sets:
            grouped[(s.session_log_id, s.exercise_id)].append(s)
        for log in logs:  # newest first
            for (log_id, exercise_id), rows in grouped.items():
                if log_id != log.id:
                    continue
                item_row = items.get(rows[0].plan_item_id) if rows[0].plan_item_id else None
                prescribed = row_item(item_row) if item_row is not None else None
                if prescribed is not None and prescribed.exercise_id != exercise_id:
                    prescribed = None
                by_exercise[exercise_id].append(
                    ExerciseLog(
                        date=log.date,
                        prescribed=prescribed,
                        sets=tuple(
                            LoggedSet(reps=r.reps, seconds=r.seconds, load_kg=r.load_kg, rir=r.rir)
                            for r in rows
                        ),
                    )
                )
    start, end = climbing_window
    climbing = (
        await session.scalars(
            select(ActivityLog.date).where(
                ActivityLog.user_id == user_id,
                ActivityLog.sport == "climbing",
                ActivityLog.date >= start,
                ActivityLog.date <= end,
            )
        )
    ).all()
    return TrainingLog(
        by_exercise={k: tuple(v) for k, v in by_exercise.items()},
        efforts=tuple((s.date, s.effort) for s in logs),
        last_session_date=logs[0].date if logs else None,
        climbing_days=frozenset(climbing),
    )


async def time_ratio(
    session: AsyncSession, user_id: uuid.UUID, before: date, cfg: TimeCorrection | None
) -> float | None:
    """§4.4 (TASK-026): actual / estimated session time: the median of the last completed training
    sessions before `before` with enough of their sets logged (no deload week), clamped. The
    estimate is the uncorrected one: the stored minutes without the factor their plan was made
    with. None with too few such sessions."""
    if cfg is None:
        return None
    rows = (
        await session.execute(
            select(SessionLog, PlanSessionRow, Plan)
            .join(PlanSessionRow, PlanSessionRow.id == SessionLog.plan_session_id)
            .join(Plan, Plan.id == PlanSessionRow.plan_id)
            .where(
                SessionLog.user_id == user_id,
                SessionLog.status == "completed",
                SessionLog.kind == "training",
                SessionLog.finished_at.is_not(None),
                SessionLog.date < before,
            )
            .order_by(SessionLog.date.desc(), SessionLog.id.desc())
            .limit(HISTORY_SESSIONS)
        )
    ).all()
    if not rows:
        return None
    planned: dict[int, dict[int, int]] = defaultdict(dict)  # plan session -> item -> sets
    for item in await session.scalars(
        select(PlanItemRow).where(PlanItemRow.session_id.in_({s.id for _, s, _ in rows}))
    ):
        planned[item.session_id][item.id] = item.sets
    done = {
        (log_id, item_id): n
        for log_id, item_id, n in (
            await session.execute(
                select(SetLog.session_log_id, SetLog.plan_item_id, func.count())
                .where(SetLog.session_log_id.in_([log.id for log, _, _ in rows]))
                .group_by(SetLog.session_log_id, SetLog.plan_item_id)
            )
        ).all()
    }
    ratios: list[float] = []
    for log, srow, plan in rows:  # newest first
        if (plan.modifier or {}).get("kind") == "deload_week":
            continue
        items = planned.get(srow.id, {})
        total = sum(items.values())
        logged = sum(min(n, done.get((log.id, i), 0)) for i, n in items.items())
        estimate = (srow.estimated_min or 0) / ((plan.inputs or {}).get("time_factor") or 1.0)
        actual = (log.finished_at - log.started_at).total_seconds() / 60
        if not total or logged < cfg.min_sets_logged * total or estimate <= 0 or actual <= 0:
            continue
        ratios.append(actual / estimate)
        if len(ratios) == cfg.sessions:
            break
    if len(ratios) < cfg.min_sessions:
        return None
    low, high = cfg.clamp
    return round(min(high, max(low, median(ratios))), 3)


async def pain_flagged(
    session: AsyncSession, user_id: uuid.UUID, before: date, days: int = PAIN_DAYS
) -> frozenset[str]:
    """Exercises flagged as painful in the `days` days before `before` (§7)."""
    rows = await session.scalars(
        select(PainFlag.exercise_id).where(
            PainFlag.user_id == user_id,
            PainFlag.date >= before - timedelta(days=days),
            PainFlag.date < before,
        )
    )
    return frozenset(rows.all())


async def last_completed_date(session: AsyncSession, user_id: uuid.UUID) -> date | None:
    return await session.scalar(
        select(SessionLog.date)
        .where(
            SessionLog.user_id == user_id,
            SessionLog.status == "completed",
            SessionLog.kind == "training",  # TASK-021: mobility isn't training (break rule)
        )
        .order_by(SessionLog.date.desc())
        .limit(1)
    )
