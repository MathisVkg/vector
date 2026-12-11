"""Training logs (architecture §6 Tracking): session_logs, set_logs, pain_flags, activity_logs.

Everything is owned by the user and deleted with the account. Session logs are also deleted with
their plan (plan deletion, TASK-010). Pain flags are health data: stored only with consent.
"""

import uuid
from datetime import date, datetime

from fastapi_users_db_sqlalchemy.generics import GUID, TIMESTAMPAware, now_utc
from sqlalchemy import (
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

SESSION_STATUSES = ("in_progress", "completed", "abandoned")
# TASK-021: a rest-day mobility session is logged like a training session but never counts for
# the break rule, deloads, progression or "every planned session logged"
SESSION_KINDS = ("training", "mobility")
FEELINGS = ("looser", "same", "tighter")
OVERHEAD_REACH = ("wall", "almost", "no")
SPORTS = ("climbing", "running", "cycling", "other")


class SessionLog(Base):
    __tablename__ = "session_logs"
    __table_args__ = (
        # One session in progress per user.
        Index(
            "ix_session_logs_one_in_progress",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'in_progress'"),
            sqlite_where=text("status = 'in_progress'"),
        ),
        CheckConstraint("effort IS NULL OR (effort >= 1 AND effort <= 10)", name="effort_1_10"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    plan_id: Mapped[int | None] = mapped_column(
        ForeignKey("plans.id", ondelete="CASCADE"), index=True
    )
    # Nullable so a free session (no plan) is possible later.
    plan_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("plan_sessions.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date, index=True)  # the day it was trained
    started_at: Mapped[datetime] = mapped_column(TIMESTAMPAware(timezone=True), default=now_utc)
    finished_at: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True))
    status: Mapped[str] = mapped_column(String(16))  # in_progress | completed | abandoned
    effort: Mapped[int | None] = mapped_column(Integer)  # overall effort 1–10
    note: Mapped[str | None] = mapped_column(String(500))
    # TASK-017: a set of a finished session was edited or deleted (the plans made from the
    # earlier values show a note)
    changed_at: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True), default=None)
    # TASK-021: training | mobility (a rest-day mobility session), and its optional feeling
    kind: Mapped[str] = mapped_column(String(16), default="training", server_default="training")
    feeling: Mapped[str | None] = mapped_column(String(8), default=None)


class SetLog(Base):
    __tablename__ = "set_logs"
    __table_args__ = (
        UniqueConstraint("session_log_id", "plan_item_id", "set_index", name="uq_set_logs_index"),
        UniqueConstraint("session_log_id", "client_id", name="uq_set_logs_client_id"),
        CheckConstraint("rir IS NULL OR (rir >= 0 AND rir <= 3)", name="rir_0_3"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_log_id: Mapped[int] = mapped_column(
        ForeignKey("session_logs.id", ondelete="CASCADE"), index=True
    )
    plan_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("plan_items.id", ondelete="CASCADE"), index=True
    )
    exercise_id: Mapped[str] = mapped_column(ForeignKey("exercises.id"), index=True)  # as done
    set_index: Mapped[int] = mapped_column(Integer)  # 1-based, per item
    reps: Mapped[int | None] = mapped_column(Integer)
    seconds: Mapped[int | None] = mapped_column(Integer)
    load_kg: Mapped[float | None] = mapped_column(Float)  # null = bodyweight
    rir: Mapped[int | None] = mapped_column(Integer)  # 0, 1, 2, 3 (= "3+")
    client_id: Mapped[str] = mapped_column(String(64))  # idempotency key from the client
    logged_at: Mapped[datetime] = mapped_column(TIMESTAMPAware(timezone=True), default=now_utc)


class PainFlag(Base):
    """Health data (§7): an exercise that hurt. Excluded from plans for 7 days."""

    __tablename__ = "pain_flags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    exercise_id: Mapped[str] = mapped_column(ForeignKey("exercises.id"))
    session_log_id: Mapped[int | None] = mapped_column(
        ForeignKey("session_logs.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date, index=True)
    note: Mapped[str | None] = mapped_column(String(500))


class ActivityLog(Base):
    """Other sports (§7): climbing days feed the session choice and the mode suggestion."""

    __tablename__ = "activity_logs"
    __table_args__ = (CheckConstraint("intensity >= 1 AND intensity <= 3", name="intensity_1_3"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date, index=True)
    sport: Mapped[str] = mapped_column(String(16))  # climbing | running | cycling | other
    intensity: Mapped[int] = mapped_column(Integer)
    minutes: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPAware(timezone=True), default=now_utc)


class MobilityCheck(Base):
    """TASK-021 (§19.5): the optional mobility checks, every 4 weeks. No scores, no comparisons:
    the user's own history only."""

    __tablename__ = "mobility_checks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date, index=True)
    toe_touch_cm: Mapped[float | None] = mapped_column(Float)  # negative = below the floor
    deep_squat_s: Mapped[int | None] = mapped_column(Integer)
    overhead_reach: Mapped[str | None] = mapped_column(String(8))  # wall | almost | no
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPAware(timezone=True), default=now_utc)
