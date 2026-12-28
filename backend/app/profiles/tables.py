"""User, profile and equipment tables (architecture §6).

Every user-owned row is deleted with its user (`ON DELETE CASCADE`). Invites keep their
history: the creator / user columns are set to NULL when that user is deleted.

TASK-023: invites and password-reset links are one table of single-use tokens
(`account_tokens`), stored as a SHA-256 hash only. An account closed by its user is kept
(disabled) until `purge_after`, then deleted with all its rows (app/profiles/purge.py).
"""

import uuid
from datetime import datetime
from typing import Any

from fastapi_users_db_sqlalchemy import SQLAlchemyBaseUserTableUUID
from fastapi_users_db_sqlalchemy.access_token import SQLAlchemyBaseAccessTokenTable
from fastapi_users_db_sqlalchemy.generics import GUID, TIMESTAMPAware, now_utc
from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from app.db import Base
from app.exercises.tables import JsonType

USER_FK = "users.id"


class User(SQLAlchemyBaseUserTableUUID, Base):
    """FastAPI-Users user: id, email, hashed_password (Argon2), is_active, is_superuser (= admin),
    is_verified."""

    __tablename__ = "users"

    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMPAware(timezone=True), default=now_utc, nullable=False
    )
    # TASK-023: the last successful sign-in (System → Users)
    last_login_at: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True))
    # TASK-023: closed by the user (disabled at once); deleted for good after `purge_after`
    deleted_at: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True))
    purge_after: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True))


class AccessToken(SQLAlchemyBaseAccessTokenTable[uuid.UUID], Base):
    """Login sessions (FastAPI-Users database strategy). `created_at` slides on use."""

    __tablename__ = "access_tokens"

    @declared_attr
    def user_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(
            GUID, ForeignKey(USER_FK, ondelete="CASCADE"), nullable=False, index=True
        )


class AccountToken(Base):
    """TASK-023: a single-use link: an invite (`kind` invite) or a password reset (`reset`).

    Only the SHA-256 of the token is stored; the token itself is shown once, in the link.
    An invite keeps its history when its creator or user is deleted (SET NULL); a reset link
    goes with its user (CASCADE).
    """

    __tablename__ = "account_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(8))  # invite | reset
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str | None] = mapped_column(String(320))  # invite: only this address
    note: Mapped[str | None] = mapped_column(String(80))  # invite: who it is for ("Thomas")
    user_id: Mapped[uuid.UUID | None] = mapped_column(  # reset: whose password
        GUID, ForeignKey(USER_FK, ondelete="CASCADE"), index=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID, ForeignKey(USER_FK, ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPAware(timezone=True), default=now_utc)
    expires_at: Mapped[datetime] = mapped_column(TIMESTAMPAware(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True))
    used_by: Mapped[uuid.UUID | None] = mapped_column(  # invite: the account it created
        GUID, ForeignKey(USER_FK, ondelete="SET NULL")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True))


class Profile(Base):
    __tablename__ = "profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey(USER_FK, ondelete="CASCADE"), primary_key=True
    )
    display_name: Mapped[str] = mapped_column(String(80))
    goal_mode: Mapped[str] = mapped_column(String(32))
    # TASK-014: the default goal of the Plan sheet (the last goal planned); the goal's mode is
    # kept in `goal_mode`
    goal_id: Mapped[str | None] = mapped_column(String(40), default=None)
    level: Mapped[str] = mapped_column(String(16))
    sessions_per_week: Mapped[int] = mapped_column(Integer)
    max_session_min: Mapped[int] = mapped_column(Integer)
    finisher: Mapped[str] = mapped_column(String(8))
    bodyweight_kg: Mapped[float | None] = mapped_column(Float)
    units: Mapped[str] = mapped_column(String(8), default="metric")
    locale: Mapped[str] = mapped_column(String(8), default="en")
    # TASK-017: "Rest times" (planned | shorter | longer; display and timer only) and the
    # user's time zone (None: not set yet, the default Europe/Brussels applies)
    rest_mode: Mapped[str] = mapped_column(String(8), default="planned", server_default="planned")
    timezone: Mapped[str | None] = mapped_column(String(64), default=None)
    # TASK-021: the mobility settings (MobilitySettings JSON); None = off
    mobility: Mapped[dict[str, Any] | None] = mapped_column(JsonType, default=None)
    # Health data (architecture §8): limitations can only be stored while this is set.
    health_consent_at: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True))
    # TASK-023: the first-login steps were done or skipped (existing profiles: true)
    onboarding_done: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    updated_at: Mapped[datetime] = mapped_column(
        TIMESTAMPAware(timezone=True), default=now_utc, onupdate=now_utc
    )


class UserLimitation(Base):
    __tablename__ = "user_limitations"
    __table_args__ = (UniqueConstraint("user_id", "joint"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey(USER_FK, ondelete="CASCADE"), index=True
    )
    joint: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16))  # mild | severe (rules §1)
    note: Mapped[str | None] = mapped_column(String(500))


class UserExercisePref(Base):
    __tablename__ = "user_exercise_prefs"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey(USER_FK, ondelete="CASCADE"), primary_key=True
    )
    exercise_id: Mapped[str] = mapped_column(
        ForeignKey("exercises.id", ondelete="CASCADE"), primary_key=True
    )
    pref: Mapped[str] = mapped_column(String(8))  # like | dislike (no row = no preference)


class UserExerciseRest(Base):
    """TASK-017: the rest the user chose for an exercise (tapping the rest chip on Today).
    Display and timer only: plans and the validator never read it."""

    __tablename__ = "user_exercise_rest"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey(USER_FK, ondelete="CASCADE"), primary_key=True
    )
    exercise_id: Mapped[str] = mapped_column(
        ForeignKey("exercises.id", ondelete="CASCADE"), primary_key=True
    )
    rest_sec: Mapped[int] = mapped_column(Integer)


class EquipmentSetup(Base):
    __tablename__ = "equipment_setups"
    __table_args__ = (
        UniqueConstraint("user_id", "name"),
        # At most one active setup per user (the API keeps it at exactly one).
        Index(
            "ix_equipment_setups_one_active",
            "user_id",
            unique=True,
            postgresql_where=text("is_active"),
            sqlite_where=text("is_active"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID, ForeignKey(USER_FK, ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(60))
    # the default setup: preselected when planning; plans keep the setup they were planned with
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMPAware(timezone=True), default=now_utc)
    # TASK-026: hidden from the pickers, kept for the plans that use it (never the default)
    archived_at: Mapped[datetime | None] = mapped_column(TIMESTAMPAware(timezone=True))


class SetupItem(Base):
    __tablename__ = "setup_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    setup_id: Mapped[int] = mapped_column(
        ForeignKey("equipment_setups.id", ondelete="CASCADE"), index=True
    )
    equipment_id: Mapped[str] = mapped_column(ForeignKey("equipment.id"))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    details: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)  # per type, validated
