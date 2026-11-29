"""exercise catalogue

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "catalogue_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("version", sa.String(length=32), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "equipment",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "exercises",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("pattern", sa.String(length=32), nullable=False),
        sa.Column("difficulty", sa.Integer(), nullable=False),
        sa.Column("unilateral", sa.Boolean(), nullable=False),
        sa.Column("measure", sa.String(length=16), nullable=False),
        sa.Column("sec_per_rep", sa.Integer(), nullable=True),
        sa.Column("load", sa.String(length=32), nullable=False),
        sa.Column("support_min", sa.String(length=16), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("source_dataset", sa.String(length=64), nullable=False),
        sa.Column("source_id", sa.String(length=128), nullable=True),
        sa.Column("source_license", sa.String(length=64), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("record_hash", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_exercises_pattern"), "exercises", ["pattern"], unique=False)
    op.create_table(
        "exercise_equipment",
        sa.Column("exercise_id", sa.String(length=64), nullable=False),
        sa.Column("group_index", sa.Integer(), nullable=False),
        sa.Column("equipment_id", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["equipment_id"],
            ["equipment.id"],
        ),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercises.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("exercise_id", "group_index", "equipment_id"),
    )
    op.create_table(
        "exercise_joint_stress",
        sa.Column("exercise_id", sa.String(length=64), nullable=False),
        sa.Column("joint", sa.String(length=32), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercises.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("exercise_id", "joint"),
    )
    op.create_table(
        "exercise_media",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("exercise_id", sa.String(length=64), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("locale", sa.String(length=8), nullable=True),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercises.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_exercise_media_exercise_id"), "exercise_media", ["exercise_id"], unique=False
    )
    op.create_table(
        "exercise_muscles",
        sa.Column("exercise_id", sa.String(length=64), nullable=False),
        sa.Column("muscle", sa.String(length=32), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercises.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("exercise_id", "muscle"),
    )
    op.create_table(
        "exercise_progressions",
        sa.Column("easier_id", sa.String(length=64), nullable=False),
        sa.Column("harder_id", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["easier_id"], ["exercises.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["harder_id"], ["exercises.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("easier_id", "harder_id"),
    )
    op.create_table(
        "exercise_substitutes",
        sa.Column("exercise_id", sa.String(length=64), nullable=False),
        sa.Column("substitute_id", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercises.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["substitute_id"], ["exercises.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("exercise_id", "substitute_id"),
    )
    op.create_table(
        "exercise_translations",
        sa.Column("exercise_id", sa.String(length=64), nullable=False),
        sa.Column("locale", sa.String(length=8), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "instructions",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "cues",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercises.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("exercise_id", "locale"),
    )


def downgrade() -> None:
    op.drop_table("exercise_translations")
    op.drop_table("exercise_substitutes")
    op.drop_table("exercise_progressions")
    op.drop_table("exercise_muscles")
    op.drop_index(op.f("ix_exercise_media_exercise_id"), table_name="exercise_media")
    op.drop_table("exercise_media")
    op.drop_table("exercise_joint_stress")
    op.drop_table("exercise_equipment")
    op.drop_index(op.f("ix_exercises_pattern"), table_name="exercises")
    op.drop_table("exercises")
    op.drop_table("equipment")
    op.drop_table("catalogue_state")
