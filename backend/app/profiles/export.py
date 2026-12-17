"""TASK-023: "Download my data" – everything the user owns, as JSON and a CSV of the sets.

`build_export` collects only rows of this user (by `user_id`, and their children through their
parent: setup items, plan sessions and items, set logs). Keys are the column names, dates are
ISO 8601. Session tokens, password hashes and link hashes are never exported; nor is the LLM
call log (a debugging log, kept 30 days).

`export_zip` packs `vector-export.json` and `sets.csv` (one row per logged set).
"""

import csv
import io
import json
import uuid
import zipfile
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exercises import get_catalogue
from app.plans.tables import (
    Plan,
    PlanBlock,
    PlanItemRow,
    PlannerRating,
    PlanSessionRow,
)
from app.profiles.accounts import token_state
from app.profiles.tables import (
    AccountToken,
    EquipmentSetup,
    Profile,
    SetupItem,
    User,
    UserExercisePref,
    UserExerciseRest,
    UserLimitation,
)
from app.system import app_version
from app.tracking.tables import ActivityLog, MobilityCheck, PainFlag, SessionLog, SetLog

FORMAT_VERSION = 1
CSV_COLUMNS = [
    "date",
    "session",
    "kind",
    "exercise_id",
    "exercise",
    "set",
    "reps",
    "seconds",
    "load_kg",
    "rir",
    "notes",
]


def _value(v: Any) -> Any:
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


def row(obj: Any, skip: tuple[str, ...] = ("user_id",)) -> dict[str, Any]:
    """A table row as a dict: column name → value (dates ISO, ids as strings)."""
    return {c.key: _value(getattr(obj, c.key)) for c in obj.__table__.columns if c.key not in skip}


async def _all(session: AsyncSession, stmt) -> list[Any]:  # type: ignore[no-untyped-def]
    return list((await session.scalars(stmt)).all())


async def build_export(session: AsyncSession, user: User) -> dict[str, Any]:
    uid = user.id
    profile = await session.get(Profile, uid)
    setups = await _all(
        session,
        select(EquipmentSetup).where(EquipmentSetup.user_id == uid).order_by(EquipmentSetup.id),
    )
    setup_items = await _all(
        session,
        select(SetupItem)
        .where(SetupItem.setup_id.in_([s.id for s in setups]))
        .order_by(SetupItem.id),
    )
    plans = await _all(session, select(Plan).where(Plan.user_id == uid).order_by(Plan.id))
    plan_sessions = await _all(
        session,
        select(PlanSessionRow)
        .where(PlanSessionRow.plan_id.in_([p.id for p in plans]))
        .order_by(PlanSessionRow.id),
    )
    plan_items = await _all(
        session,
        select(PlanItemRow)
        .where(PlanItemRow.session_id.in_([s.id for s in plan_sessions]))
        .order_by(PlanItemRow.id),
    )
    logs = await _all(
        session,
        select(SessionLog)
        .where(SessionLog.user_id == uid)
        .order_by(SessionLog.date, SessionLog.id),
    )
    sets = await _all(
        session,
        select(SetLog)
        .where(SetLog.session_log_id.in_([s.id for s in logs]))
        .order_by(SetLog.session_log_id, SetLog.plan_item_id, SetLog.set_index, SetLog.id),
    )
    pains = await _all(
        session, select(PainFlag).where(PainFlag.user_id == uid).order_by(PainFlag.id)
    )

    def by(rows: list[Any], key: str) -> dict[Any, list[dict[str, Any]]]:
        out: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            out[getattr(r, key)].append(row(r))
        return out

    items_of_setup = by(setup_items, "setup_id")
    items_of_session = by(plan_items, "session_id")
    sessions_of_plan: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for s in plan_sessions:
        sessions_of_plan[s.plan_id].append({**row(s), "items": items_of_session.get(s.id, [])})
    sets_of_log = by(sets, "session_log_id")
    pains_of_log = by([p for p in pains if p.session_log_id is not None], "session_log_id")

    def logged(kind: str) -> list[dict[str, Any]]:
        return [
            {**row(s), "sets": sets_of_log.get(s.id, []), "pain_flags": pains_of_log.get(s.id, [])}
            for s in logs
            if s.kind == kind
        ]

    async def owned(model: Any, *order: Any) -> list[dict[str, Any]]:
        rows = await _all(session, select(model).where(model.user_id == uid).order_by(*order))
        return [row(r) for r in rows]

    now = datetime.now(UTC)
    invites = await _all(
        session,
        select(AccountToken)
        .where(AccountToken.kind == "invite", AccountToken.created_by == uid)
        .order_by(AccountToken.id),
    )
    return {
        "format": "vector-export",
        "format_version": FORMAT_VERSION,
        "exported_at": now.isoformat(),
        "app_version": app_version(),
        "account": {
            "id": str(uid),
            "email": user.email,
            "is_admin": user.is_superuser,
            "created_at": _value(user.created_at),
            "last_login_at": _value(user.last_login_at),
        },
        "profile": row(profile) if profile else None,
        "limitations": await owned(UserLimitation, UserLimitation.id),
        "exercise_preferences": await owned(UserExercisePref, UserExercisePref.exercise_id),
        "exercise_rest": await owned(UserExerciseRest, UserExerciseRest.exercise_id),
        "setups": [{**row(s), "items": items_of_setup.get(s.id, [])} for s in setups],
        "blocks": await owned(PlanBlock, PlanBlock.id),
        "plans": [{**row(p), "sessions": sessions_of_plan.get(p.id, [])} for p in plans],
        "training_sessions": logged("training"),
        "mobility_sessions": logged("mobility"),
        "pain_flags_without_session": [row(p) for p in pains if p.session_log_id is None],
        "mobility_checks": await owned(MobilityCheck, MobilityCheck.date, MobilityCheck.id),
        "activities": await owned(ActivityLog, ActivityLog.date, ActivityLog.id),
        "planner_ratings": await owned(PlannerRating, PlannerRating.id),
        "invites_created": [
            {
                "email": i.email,
                "note": i.note,
                "created_at": _value(i.created_at),
                "state": token_state(i, now),
            }
            for i in invites
        ],
    }


def sets_csv(data: dict[str, Any]) -> str:
    """One row per logged set (training and mobility), oldest first."""
    catalogue = get_catalogue()
    titles: dict[int, str] = {}
    for plan in data["plans"]:
        for s in plan["sessions"]:
            titles[s["id"]] = s.get("title") or f"Session {s['template']}"
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    logs = sorted(
        data["training_sessions"] + data["mobility_sessions"], key=lambda x: (x["date"], x["id"])
    )
    for log in logs:
        if log["kind"] == "mobility":
            name = "Mobility"
        else:
            name = titles.get(log["plan_session_id"] or -1, "Session")
        for st in log["sets"]:
            ex = catalogue.get(st["exercise_id"])
            writer.writerow(
                [
                    log["date"],
                    name,
                    log["kind"],
                    st["exercise_id"],
                    ex.name if ex else "",
                    st["set_index"],
                    st["reps"],
                    st["seconds"],
                    st["load_kg"],
                    st["rir"],
                    log["note"] or "",
                ]
            )
    return out.getvalue()


def export_zip(data: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("vector-export.json", json.dumps(data, indent=2, ensure_ascii=False))
        z.writestr("sets.csv", sets_csv(data))
    return buf.getvalue()
