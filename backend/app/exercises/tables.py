"""Catalogue tables (architecture §6). Filled from `catalogue/` by the startup sync.

Exercises are never deleted: an exercise removed from the YAML is marked `active = false`,
because plans will reference exercise ids.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

JsonType = JSON().with_variant(JSONB(), "postgresql")
EX_FK = "exercises.id"


class Equipment(Base):
    __tablename__ = "equipment"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    label: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class ExerciseRow(Base):
    __tablename__ = "exercises"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # stable slug
    pattern: Mapped[str] = mapped_column(String(32), index=True)
    difficulty: Mapped[int] = mapped_column(Integer)
    unilateral: Mapped[bool] = mapped_column(Boolean)
    measure: Mapped[str] = mapped_column(String(16))
    sec_per_rep: Mapped[int | None] = mapped_column(Integer)
    load: Mapped[str] = mapped_column(String(32))
    support_min: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))  # draft | curated
    source_dataset: Mapped[str] = mapped_column(String(64))
    source_id: Mapped[str | None] = mapped_column(String(128))
    source_license: Mapped[str] = mapped_column(String(64))
    source_url: Mapped[str | None] = mapped_column(Text)
    review_notes: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    record_hash: Mapped[str] = mapped_column(String(64))  # hash of the YAML record
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ExerciseTranslation(Base):
    __tablename__ = "exercise_translations"

    exercise_id: Mapped[str] = mapped_column(
        ForeignKey(EX_FK, ondelete="CASCADE"), primary_key=True
    )
    locale: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    instructions: Mapped[list[str]] = mapped_column(JsonType)
    cues: Mapped[Any | None] = mapped_column(JsonType)


class ExerciseMuscle(Base):
    __tablename__ = "exercise_muscles"

    exercise_id: Mapped[str] = mapped_column(
        ForeignKey(EX_FK, ondelete="CASCADE"), primary_key=True
    )
    muscle: Mapped[str] = mapped_column(String(32), primary_key=True)
    role: Mapped[str] = mapped_column(String(16))  # primary | secondary


class ExerciseEquipment(Base):
    """Requirement groups: every group must be satisfied; items in one group are "any of"."""

    __tablename__ = "exercise_equipment"

    exercise_id: Mapped[str] = mapped_column(
        ForeignKey(EX_FK, ondelete="CASCADE"), primary_key=True
    )
    group_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipment_id: Mapped[str] = mapped_column(ForeignKey("equipment.id"), primary_key=True)


class ExerciseJointStress(Base):
    __tablename__ = "exercise_joint_stress"

    exercise_id: Mapped[str] = mapped_column(
        ForeignKey(EX_FK, ondelete="CASCADE"), primary_key=True
    )
    joint: Mapped[str] = mapped_column(String(32), primary_key=True)
    level: Mapped[int] = mapped_column(Integer)


class ExerciseSubstitute(Base):
    __tablename__ = "exercise_substitutes"

    exercise_id: Mapped[str] = mapped_column(
        ForeignKey(EX_FK, ondelete="CASCADE"), primary_key=True
    )
    substitute_id: Mapped[str] = mapped_column(
        ForeignKey(EX_FK, ondelete="CASCADE"), primary_key=True
    )


class ExerciseProgression(Base):
    """One ladder link: `easier_id` -> `harder_id` (rules §8.2)."""

    __tablename__ = "exercise_progressions"

    easier_id: Mapped[str] = mapped_column(ForeignKey(EX_FK, ondelete="CASCADE"), primary_key=True)
    harder_id: Mapped[str] = mapped_column(ForeignKey(EX_FK, ondelete="CASCADE"), primary_key=True)


class ExerciseMedia(Base):
    __tablename__ = "exercise_media"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exercise_id: Mapped[str] = mapped_column(ForeignKey(EX_FK, ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(16))
    url: Mapped[str] = mapped_column(Text)
    locale: Mapped[str | None] = mapped_column(String(8))


class CatalogueState(Base):
    """Single row (id = 1): version and hash of the last synced catalogue."""

    __tablename__ = "catalogue_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[str] = mapped_column(String(32))
    content_hash: Mapped[str] = mapped_column(String(64))
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
