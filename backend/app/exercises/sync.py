"""Sync the YAML catalogue into the database (run at startup, after migrations).

Idempotent: nothing happens when `catalogue_state.content_hash` equals the catalogue hash.
Otherwise everything is upserted in one transaction; exercises missing from the YAML are
marked inactive (never deleted).
"""

import hashlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.exercises.models import Catalogue, Exercise
from app.exercises.tables import (
    CatalogueState,
    Equipment,
    ExerciseEquipment,
    ExerciseJointStress,
    ExerciseMuscle,
    ExerciseProgression,
    ExerciseRow,
    ExerciseSubstitute,
    ExerciseTranslation,
)

logger = logging.getLogger(__name__)

STATE_ID = 1
CHILD_TABLES = (ExerciseTranslation, ExerciseMuscle, ExerciseEquipment, ExerciseJointStress)


@dataclass(frozen=True)
class SyncResult:
    changed: bool
    inserted: int = 0
    updated: int = 0
    deactivated: int = 0


def record_hash(ex: Exercise) -> str:
    return hashlib.sha256(ex.model_dump_json().encode()).hexdigest()


def _apply(row: ExerciseRow, ex: Exercise, digest: str, now: datetime) -> None:
    row.pattern = ex.pattern
    row.difficulty = ex.difficulty
    row.unilateral = ex.unilateral
    row.measure = ex.measure
    row.sec_per_rep = ex.sec_per_rep
    row.load = ex.load
    row.support_min = ex.support.value if ex.support else None
    row.status = ex.status
    row.source_dataset = ex.source.dataset
    row.source_id = ex.source.source_id
    row.source_license = ex.source.license
    row.source_url = ex.source.url
    row.review_notes = ex.review_notes
    row.active = True
    row.record_hash = digest
    row.updated_at = now


def _children(ex: Exercise) -> list:
    rows: list = [
        ExerciseTranslation(
            exercise_id=ex.id,
            locale="en",
            name=ex.name,
            instructions=list(ex.instructions),
            # Curation 05: cues and common mistakes (None when the exercise has none)
            cues=(
                {"cues": list(ex.cues), "mistakes": list(ex.mistakes)}
                if ex.cues or ex.mistakes
                else None
            ),
        )
    ]
    rows += [
        ExerciseMuscle(exercise_id=ex.id, muscle=m, role="primary") for m in ex.muscles.primary
    ]
    rows += [
        ExerciseMuscle(exercise_id=ex.id, muscle=m, role="secondary") for m in ex.muscles.secondary
    ]
    rows += [
        ExerciseEquipment(exercise_id=ex.id, group_index=i, equipment_id=item)
        for i, group in enumerate(ex.equipment)
        for item in group
    ]
    rows += [
        ExerciseJointStress(exercise_id=ex.id, joint=j, level=lv)
        for j, lv in ex.joint_stress.items()
        if lv > 0
    ]
    return rows


def sync_catalogue(session: Session, catalogue: Catalogue) -> SyncResult:
    """Upsert the catalogue. The caller owns the transaction (`with session.begin(): ...`)."""
    state = session.get(CatalogueState, STATE_ID)
    if state is not None and state.content_hash == catalogue.content_hash:
        return SyncResult(changed=False)
    now = datetime.now(UTC)

    # equipment vocabulary
    equipment = {e.id: e for e in session.scalars(select(Equipment))}
    for eq_id, label in catalogue.vocab.equipment.items():
        row = equipment.get(eq_id)
        if row is None:
            session.add(Equipment(id=eq_id, label=label, active=True))
        else:
            row.label, row.active = label, True
    for eq_id, row in equipment.items():
        if eq_id not in catalogue.vocab.equipment:
            row.active = False
    session.flush()

    # exercises
    existing = {r.id: r for r in session.scalars(select(ExerciseRow))}
    inserted = updated = 0
    for ex in catalogue.exercises:
        digest = record_hash(ex)
        row = existing.get(ex.id)
        if row is None:
            row = ExerciseRow(id=ex.id)
            _apply(row, ex, digest, now)
            session.add(row)
            inserted += 1
        elif row.record_hash != digest or not row.active:
            _apply(row, ex, digest, now)
            for table in CHILD_TABLES:
                session.execute(delete(table).where(table.exercise_id == ex.id))
            updated += 1
        else:
            continue
        session.flush()
        session.add_all(_children(ex))

    deactivated = 0
    ids = {ex.id for ex in catalogue.exercises}
    for ex_id, row in existing.items():
        if ex_id not in ids and row.active:
            row.active = False
            row.updated_at = now
            deactivated += 1
    session.flush()

    # links between exercises: small, so rewritten on every changed sync
    session.execute(delete(ExerciseSubstitute))
    session.execute(delete(ExerciseProgression))
    session.flush()
    session.add_all(
        ExerciseSubstitute(exercise_id=ex.id, substitute_id=sub)
        for ex in catalogue.exercises
        for sub in ex.substitutes
    )
    session.add_all(
        ExerciseProgression(easier_id=ex.id, harder_id=ex.harder)
        for ex in catalogue.exercises
        if ex.harder
    )

    if state is None:
        state = CatalogueState(id=STATE_ID)
        session.add(state)
    state.version = catalogue.version
    state.content_hash = catalogue.content_hash
    state.synced_at = now
    session.flush()
    return SyncResult(changed=True, inserted=inserted, updated=updated, deactivated=deactivated)
