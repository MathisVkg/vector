"""Plan storage: PlanDraft <-> rows, and the history a planner needs (previous plans)."""

import re
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm_gateway.prompts import load_prompt
from app.planner.base import PreviousPlan, previous_from_draft
from app.plans.schema import (
    PlanDraft,
    PlanInputs,
    PlanItem,
    PlanSession,
    PlanWarning,
    VolumeLine,
    WeekModifier,
)
from app.plans.tables import USED_STATUSES, Plan, PlanBlock, PlanItemRow, PlanSessionRow
from app.profiles.tables import EquipmentSetup
from app.tracking.tables import SessionLog, SetLog

ITEM_FIELDS = tuple(PlanItem.model_fields)
_MOBILITY_TEMPLATE = re.compile(r"^M[0-9]$")


def is_mobility_session(row) -> bool:
    """0.6.0 (TASK-021): a rest-day mobility session (template M1 / M2)."""
    return bool(_MOBILITY_TEMPLATE.match(row.template or ""))


async def save_draft(
    session: AsyncSession,
    user_id: uuid.UUID,
    draft: PlanDraft,
    *,
    block_id: int | None = None,
    week_index: int | None = None,
    meta: dict | None = None,
    session_info: dict[int, dict] | None = None,
    notes: dict[tuple[int, str], str] | None = None,
    notes_model: str | None = None,
) -> Plan:
    """Store a validated draft (the caller commits). LLMPlanner weeks (TASK-011) also carry the
    block, the planner meta, session titles / focus and the model's notes, which become the
    items' "Why this one" text."""
    plan = Plan(
        user_id=user_id,
        week_start=draft.week_start,
        status="draft",
        planner=draft.planner,
        rules_version=draft.rules_version,
        rules_hash=draft.rules_hash,
        catalogue_hash=draft.catalogue_hash,
        setup_id=draft.inputs.setup_id,
        inputs=draft.inputs.model_dump(mode="json"),
        modifier=draft.modifier.model_dump(mode="json") if draft.modifier else None,
        volume={k: v.model_dump(mode="json") for k, v in draft.volume.items()},
        warnings=[w.model_dump(mode="json") for w in draft.warnings],
        block_id=block_id,
        week_index=week_index,
        planner_meta=meta,
    )
    session.add(plan)
    await session.flush()
    for s in (*draft.sessions, *draft.mobility_sessions):  # 0.6.0: rest-day mobility too
        row = PlanSessionRow(
            plan_id=plan.id,
            order=s.order,
            date=s.date,
            weekday=s.weekday,
            template=s.template,
            estimated_min=s.estimated_min,
            removed=[r.model_dump(mode="json") for r in s.removed],
            title=(session_info or {}).get(s.order, {}).get("title"),
            focus=(session_info or {}).get(s.order, {}).get("focus"),
            length_min=s.length_min,
        )
        session.add(row)
        await session.flush()
        for it in s.items:
            note = (notes or {}).get((s.order, it.slot_id))
            extra = {}
            if note:
                extra = {
                    "explanation": note,
                    "explanation_model": notes_model,
                    "explanation_prompt_version": load_prompt("explain_item").version,
                    "explanation_at": datetime.now(UTC),
                }
            session.add(PlanItemRow(session_id=row.id, **item_columns(it), **extra))
    await session.flush()
    return plan


def item_columns(item: PlanItem) -> dict:
    data = item.model_dump(mode="json")
    return {k: data.get(k) for k in ITEM_FIELDS}  # 0.5.0: `tempo` is left out when None


async def plan_rows(
    session: AsyncSession, plan: Plan
) -> list[tuple[PlanSessionRow, list[PlanItemRow]]]:
    sessions = (
        await session.scalars(
            select(PlanSessionRow)
            .where(PlanSessionRow.plan_id == plan.id)
            .order_by(PlanSessionRow.order)
        )
    ).all()
    items = (
        await session.scalars(
            select(PlanItemRow)
            .where(PlanItemRow.session_id.in_([s.id for s in sessions]))
            .order_by(PlanItemRow.session_id, PlanItemRow.order, PlanItemRow.id)
        )
    ).all()
    return [(s, [i for i in items if i.session_id == s.id]) for s in sessions]


def row_item(row: PlanItemRow) -> PlanItem:
    return PlanItem.model_validate({k: getattr(row, k) for k in ITEM_FIELDS})


def plan_session(s: PlanSessionRow, items: list[PlanItemRow]) -> PlanSession:
    return PlanSession(
        order=s.order,
        date=s.date,
        weekday=s.weekday,
        template=s.template,
        estimated_min=s.estimated_min,
        items=[row_item(i) for i in items],
        removed=s.removed,
        length_min=s.length_min,
    )


def to_draft(plan: Plan, rows: list[tuple[PlanSessionRow, list[PlanItemRow]]]) -> PlanDraft:
    return PlanDraft(
        week_start=plan.week_start,
        planner=plan.planner,
        rules_version=plan.rules_version,
        rules_hash=plan.rules_hash,
        catalogue_hash=plan.catalogue_hash,
        inputs=PlanInputs.model_validate(plan.inputs),
        modifier=WeekModifier.model_validate(plan.modifier) if plan.modifier else None,
        sessions=[plan_session(s, items) for s, items in rows if not is_mobility_session(s)],
        mobility_sessions=[plan_session(s, i) for s, i in rows if is_mobility_session(s)],
        volume={k: VolumeLine.model_validate(v) for k, v in plan.volume.items()},
        warnings=[PlanWarning.model_validate(w) for w in plan.warnings],
    )


async def previous_plans(
    session: AsyncSession, user_id: uuid.UUID, before: date, limit: int = 8
) -> tuple[PreviousPlan, ...]:
    """Used (active / done / ended) plans of earlier weeks, newest first: the planner's history
    (from the logs when the week has completed sessions, else from the plan)."""
    plans = (
        await session.scalars(
            select(Plan)
            .where(
                Plan.user_id == user_id,
                Plan.status.in_(USED_STATUSES),  # TASK-017: done / ended weeks count too
                Plan.week_start < before,
                Plan.planner != "mobility_only",  # TASK-022: no strength history in it
            )
            .order_by(Plan.week_start.desc())
            .limit(limit)
        )
    ).all()
    out = []
    for plan in plans:
        prev = replace(
            previous_from_draft(to_draft(plan, await plan_rows(session, plan))),
            block_id=plan.block_id,  # TASK-026: a new block builds on the last one
            week_index=plan.week_index,
            setup_id=plan.setup_id,
        )
        # With completed logs, the week's history is what was actually trained (TASK-010).
        logged = (
            await session.execute(
                select(SessionLog.date, SetLog.exercise_id)
                .join(SetLog, SetLog.session_log_id == SessionLog.id)
                .where(
                    SessionLog.plan_id == plan.id,
                    SessionLog.status == "completed",
                    SessionLog.kind == "training",  # TASK-021: not rest-day mobility
                )
            )
        ).all()
        if logged:
            prev = replace(
                prev,
                exercises=frozenset(e for _, e in logged),
                last_session_date=max(d for d, _ in logged),
            )
        out.append(prev)
    return tuple(out)


# --- TASK-026: the setup of plans and blocks --------------------------------------------------


async def used_setup_ids(session: AsyncSession, setup_ids: list[int]) -> set[int]:
    """The setups a plan or a block was planned with (they can be archived, not deleted)."""
    used: set[int] = set()
    for column in (Plan.setup_id, PlanBlock.setup_id):
        used |= set(await session.scalars(select(column).where(column.in_(setup_ids)).distinct()))
    return used


async def setup_name(session: AsyncSession, setup_id: int | None) -> str | None:
    """The name shown in a plan's or block's subtitle (None: planned without a setup)."""
    if setup_id is None:
        return None
    return await session.scalar(select(EquipmentSetup.name).where(EquipmentSetup.id == setup_id))
