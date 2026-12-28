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

# TASK-017: a past week is `done` (every planned session logged) or `ended`; a plan replaced
# by another of its week goes back to `draft`, or `ended` when it has logs. `archived` is kept
# for plans replaced before TASK-017.
PLAN_STATUSES = ("draft", "active", "done", "ended", "archived")
# statuses whose weeks count as trained weeks (§8 history, §9 breaks, blocks)
USED_STATUSES = ("active", "done", "ended")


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
    status: Mapped[str] = mapped_column(String(16))  # PLAN_STATUSES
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
    # TASK-011: the week of a 4-week block (LLMPlanner), and how the plan was made
    block_id: Mapped[int | None] = mapped_column(
        ForeignKey("plan_blocks.id", ondelete="CASCADE"), index=True, default=None
    )
    week_index: Mapped[int | None] = mapped_column(Integer, default=None)  # 1..4
    planner_meta: Mapped[dict[str, Any] | None] = mapped_column(JsonType, default=None)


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
    title: Mapped[str | None] = mapped_column(String(40), default=None)  # LLMPlanner sessions
    focus: Mapped[str | None] = mapped_column(String(80), default=None)
    # 0.6.0 (TASK-021): a rest-day mobility session's chosen length (10 / 15 min)
    length_min: Mapped[int | None] = mapped_column(Integer, default=None)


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
    # 0.5.0 (TASK-019): the dosing's tempo note {eccentric, pause}; null on older plans
    tempo: Mapped[dict[str, Any] | None] = mapped_column(JsonType, default=None)
    # Accepted LLM "Why this one" text (TASK-009); cleared when the exercise is swapped.
    explanation: Mapped[str | None] = mapped_column(Text, default=None)
    explanation_model: Mapped[str | None] = mapped_column(String(200), default=None)
    explanation_prompt_version: Mapped[str | None] = mapped_column(String(64), default=None)
    explanation_at: Mapped[datetime | None] = mapped_column(
        TIMESTAMPAware(timezone=True), default=None
    )


# --- TASK-011: blocks, planner jobs, compare ratings ---------------------------------------

BLOCK_STATUSES = ("active", "completed", "archived")
JOB_KINDS = ("block_start", "block_next_week", "compare")
JOB_STATUSES = ("queued", "running", "done", "failed", "stopped")


class PlanBlock(Base):
    """A 4-week block designed by the LLMPlanner: the goal, the outline, and its week plans."""

    __tablename__ = "plan_blocks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    goal: Mapped[str] = mapped_column(String(1000))
    start_week: Mapped[date] = mapped_column(Date)
    weeks: Mapped[int] = mapped_column(Integer, default=4)
    outline: Mapped[dict[str, Any]] = mapped_column(JsonType)
    options: Mapped[dict[str, Any]] = mapped_column(JsonType)  # sessions, minutes, mode, days
    planner: Mapped[str] = mapped_column(String(16), default="llm")
    model: Mapped[str] = mapped_column(String(200))
    prompt_versions: Mapped[dict[str, Any]] = mapped_column(JsonType)
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPAware(timezone=True), default=now_utc)
    # strategist blocks (TASK-012): the confirmed PlanStrategy; edits apply to later weeks
    strategy: Mapped[dict[str, Any] | None] = mapped_column(JsonType, default=None)
    # TASK-014: the block's goal (None: an old block, continued as General fitness)
    goal_id: Mapped[str | None] = mapped_column(String(40), default=None)
    # TASK-026: the setup the block is planned for (its next weeks keep it)
    setup_id: Mapped[int | None] = mapped_column(
        ForeignKey("equipment_setups.id", ondelete="SET NULL"), default=None
    )


class PlannerJob(Base):
    """A slow planner run (minutes) with visible steps; runs in-process (one per user)."""

    __tablename__ = "planner_jobs"
    __table_args__ = (
        Index(
            "ix_planner_jobs_one_running",
            "user_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
            sqlite_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    request: Mapped[dict[str, Any]] = mapped_column(JsonType)
    steps: Mapped[list[Any]] = mapped_column(JsonType)  # [{key, status, detail, at}]
    result: Mapped[dict[str, Any] | None] = mapped_column(JsonType, default=None)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPAware(timezone=True), default=now_utc)
    started_at: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True))


class PlannerRating(Base):
    """The owner's rating of a compare run (TASK-011 / 012) or of a goal tester week (TASK-014)."""

    __tablename__ = "planner_ratings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("planner_jobs.id", ondelete="SET NULL"), index=True
    )
    rule_plan_id: Mapped[int | None] = mapped_column(Integer)  # plans may be deleted later
    llm_plan_id: Mapped[int | None] = mapped_column(Integer)
    preferred: Mapped[str] = mapped_column(String(16))  # rule | strategist | llm | none
    rule_rating: Mapped[int | None] = mapped_column(Integer)
    llm_rating: Mapped[int | None] = mapped_column(Integer)
    strategist_plan_id: Mapped[int | None] = mapped_column(Integer)  # TASK-012
    strategist_rating: Mapped[int | None] = mapped_column(Integer)
    strategy: Mapped[dict[str, Any] | None] = mapped_column(JsonType, default=None)
    # TASK-014: the goal tester's rating, one per goal (preferred = "goal_test")
    goal_id: Mapped[str | None] = mapped_column(String(40), default=None)
    plan_id: Mapped[int | None] = mapped_column(Integer, default=None)
    rating: Mapped[int | None] = mapped_column(Integer, default=None)
    note: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPAware(timezone=True), default=now_utc)
