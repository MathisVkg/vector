"""Plan tables (architecture §6): plans, plan_sessions, plan_items.

A plan stores everything it was generated from (`inputs`, rules version + hash, catalogue
hash), so it can be re-validated and explained later. Plans are deleted with their user.
"""

import uuid
from datetime import date, datetime
from typing import Any

from fastapi_users_db_sqlalchemy.generics import GUID, TIMESTAMPAware, now_utc
from sqlalchemy import Date, Float, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.exercises.tables import JsonType

PLAN_STATUSES = ("draft", "active", "archived")


class Plan(Base):
    __tablename__ = "plans"
    __table_args__ = (
        # One active plan per user and week (activating another archives the old one).
        Index(
            "ix_plans_one_active_per_week",
            "user_id",
            "week_start",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    week_start: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(16))  # draft | active | archived
    planner: Mapped[str] = mapped_column(String(32))
    rules_version: Mapped[str] = mapped_column(String(32))
    rules_hash: Mapped[str] = mapped_column(String(64))
    catalogue_hash: Mapped[str] = mapped_column(String(64))
    setup_id: Mapped[int | None] = mapped_column(
        ForeignKey("equipment_setups.id", ondelete="SET NULL")
    )
    inputs: Mapped[dict[str, Any]] = mapped_column(JsonType)  # PlanInputs snapshot
    modifier: Mapped[dict[str, Any] | None] = mapped_column(JsonType)  # §9 week modifier
    volume: Mapped[dict[str, Any]] = mapped_column(JsonType)
    warnings: Mapped[list[Any]] = mapped_column(JsonType)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPAware(timezone=True), default=now_utc)
    activated_at: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True))


class PlanSessionRow(Base):
    __tablename__ = "plan_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plans.id", ondelete="CASCADE"), index=True)
    order: Mapped[int] = mapped_column(Integer)
    date: Mapped[date] = mapped_column(Date)
    weekday: Mapped[str] = mapped_column(String(3))
    template: Mapped[str] = mapped_column(String(16))  # A / B
    estimated_min: Mapped[float] = mapped_column(Float)
    removed: Mapped[list[Any]] = mapped_column(JsonType)  # slots without an item, and why


class PlanItemRow(Base):
    __tablename__ = "plan_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("plan_sessions.id", ondelete="CASCADE"), index=True
    )
    order: Mapped[int] = mapped_column(Integer)
    block: Mapped[str] = mapped_column(String(16))  # main | accessory | finisher
    slot_id: Mapped[str] = mapped_column(String(16))
    slot_pattern: Mapped[str] = mapped_column(String(32))
    pattern: Mapped[str] = mapped_column(String(32))
    role: Mapped[str] = mapped_column(String(16))
    dosing_profile: Mapped[str | None] = mapped_column(String(32))
    exercise_id: Mapped[str] = mapped_column(ForeignKey("exercises.id"))
    sets: Mapped[int] = mapped_column(Integer)
    reps_min: Mapped[int | None] = mapped_column(Integer)
    reps_max: Mapped[int | None] = mapped_column(Integer)
    seconds_min: Mapped[int | None] = mapped_column(Integer)
    seconds_max: Mapped[int | None] = mapped_column(Integer)
    rir_min: Mapped[int | None] = mapped_column(Integer)
    rir_max: Mapped[int | None] = mapped_column(Integer)
    rest_sec: Mapped[int] = mapped_column(Integer)
    load_kg: Mapped[float | None] = mapped_column(Float)  # null until set logs exist
    load_hint: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    reasons: Mapped[list[Any]] = mapped_column(JsonType)
    candidates: Mapped[list[Any]] = mapped_column(JsonType)  # top 3 ids with scores
    progression: Mapped[dict[str, Any] | None] = mapped_column(JsonType, default=None)  # §8
    # Accepted LLM "Why this one" text (TASK-009); cleared when the exercise is swapped.
    explanation: Mapped[str | None] = mapped_column(Text, default=None)
    explanation_model: Mapped[str | None] = mapped_column(String(200), default=None)
    explanation_prompt_version: Mapped[str | None] = mapped_column(String(64), default=None)
    explanation_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMPAware(timezone=True), default=None
    )
