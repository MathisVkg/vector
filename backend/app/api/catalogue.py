"""Read-only exercise catalogue API (served from the loaded YAML catalogue)."""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_engine
from app.exercises import Catalogue, CatalogueError, Exercise, get_catalogue
from app.exercises.models import Coverage, Load, Status, Vocab
from app.exercises.tables import ExerciseRow, ExerciseTranslation
from app.rules.models import Stability

logger = logging.getLogger(__name__)
router = APIRouter(tags=["catalogue"])


def loaded_catalogue() -> Catalogue:
    try:
        return get_catalogue()
    except CatalogueError as exc:
        raise HTTPException(status_code=503, detail="catalogue not loaded") from exc


CatalogueDep = Annotated[Catalogue, Depends(loaded_catalogue)]


class CatalogueInfo(BaseModel):
    version: str
    content_hash: str
    exercise_count: int
    db_sync: Literal["synced", "unchanged", "error", "skipped"]
    coverage: Coverage
    deactivated: list["DeactivatedExercise"] | None  # None = database not readable
    vocab: Vocab  # muscles, joints, equipment (id -> label), stability


class DeactivatedExercise(BaseModel):
    id: str
    name: str


class ExerciseSummary(BaseModel):
    id: str
    name: str
    pattern: str
    difficulty: int
    load: Load
    status: Status
    primary_muscles: tuple[str, ...]
    equipment: tuple[tuple[str, ...], ...]  # every group required, any item inside a group
    support: Stability | None
    has_review_check: bool  # review_notes contains "Check:"
    easier: str | None  # ladder links, so the client can draw a ladder from the list alone
    harder: str | None

    @classmethod
    def of(cls, e: Exercise) -> "ExerciseSummary":
        return cls(
            id=e.id,
            name=e.name,
            pattern=e.pattern,
            difficulty=e.difficulty,
            load=e.load,
            status=e.status,
            primary_muscles=e.muscles.primary,
            equipment=e.equipment,
            support=e.support,
            has_review_check="Check:" in (e.review_notes or ""),
            easier=e.easier,
            harder=e.harder,
        )


@router.get("/catalogue", response_model=CatalogueInfo)
def catalogue_info(request: Request, cat: CatalogueDep) -> CatalogueInfo:
    return CatalogueInfo(
        version=cat.version,
        content_hash=cat.content_hash,
        exercise_count=len(cat.exercises),
        db_sync=getattr(request.app.state, "catalogue_sync", "skipped"),
        coverage=cat.coverage,
        deactivated=deactivated_exercises(),
        vocab=cat.vocab,
    )


def deactivated_exercises() -> list[DeactivatedExercise] | None:
    """Exercises removed from the YAML but kept (inactive) in the database. None if the database
    can't be read (the catalogue itself is served from the YAML)."""
    try:
        with Session(get_engine()) as session:
            rows = session.execute(
                select(ExerciseRow.id, ExerciseTranslation.name)
                .outerjoin(
                    ExerciseTranslation,
                    (ExerciseTranslation.exercise_id == ExerciseRow.id)
                    & (ExerciseTranslation.locale == "en"),
                )
                .where(ExerciseRow.active.is_(False))
                .order_by(ExerciseRow.id)
            ).all()
    except SQLAlchemyError:
        logger.warning("Could not read deactivated exercises", exc_info=True)
        return None
    return [DeactivatedExercise(id=i, name=name or i) for i, name in rows]


@router.get("/exercises", response_model=list[ExerciseSummary])
def list_exercises(
    cat: CatalogueDep,
    pattern: str | None = None,
    status: Status | None = None,
    equipment: Annotated[
        list[str] | None,
        Query(
            description="Available equipment (repeatable). Only exercises whose every "
            "requirement group is covered are returned; no-equipment exercises always match."
        ),
    ] = None,
    support: Annotated[
        Stability | None,
        Query(description="Best available support stability (used with equipment=support)."),
    ] = None,
) -> list[ExerciseSummary]:
    if pattern is not None and pattern not in {e.pattern for e in cat.exercises}:
        raise HTTPException(status_code=422, detail=f"unknown pattern {pattern!r}")
    if equipment and (unknown := set(equipment) - set(cat.vocab.equipment)):
        raise HTTPException(status_code=422, detail=f"unknown equipment {sorted(unknown)}")
    available = set(equipment) if equipment is not None else None
    return [
        ExerciseSummary.of(e)
        for e in cat.exercises
        if (pattern is None or e.pattern == pattern)
        and (status is None or e.status == status)
        and (available is None or e.doable_with(available, support))
    ]


@router.get("/exercises/{exercise_id}", response_model=Exercise)
def get_exercise(exercise_id: str, cat: CatalogueDep) -> Exercise:
    ex = cat.get(exercise_id)
    if ex is None:
        raise HTTPException(status_code=404, detail="exercise not found")
    return ex
