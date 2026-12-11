"""Typed models for the exercise catalogue (`catalogue/`)."""

from typing import Annotated, Literal

from pydantic import Field, PrivateAttr, StrictInt

from app.rules.models import Frozen, Stability

Slug = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)]
Load = Literal[
    "bodyweight", "dumbbell_pair", "dumbbell_single", "kettlebell", "barbell", "machine", "none"
]
Measure = Literal["reps", "seconds"]
Status = Literal["draft", "curated"]

# Equipment each load type needs in at least one requirement group.
LOAD_EQUIPMENT: dict[str, str] = {
    "dumbbell_pair": "dumbbell",
    "dumbbell_single": "dumbbell",
    "kettlebell": "kettlebell",
    "barbell": "barbell",
    "machine": "machine",
}


class Vocab(Frozen):
    version: str
    muscles: tuple[Slug, ...] = Field(min_length=1)
    joints: tuple[Slug, ...] = Field(min_length=1)
    equipment: dict[Slug, str] = Field(min_length=1)
    stability: tuple[Stability, ...]
    # Curation 05 (TASK-021): the `mobility` pattern's tags. `ankles` is in the vocabulary for
    # later; no plan uses it by default.
    mobility_areas: tuple[Slug, ...] = ()
    mobility_kinds: tuple[Slug, ...] = ()


class Muscles(Frozen):
    primary: tuple[str, ...] = Field(min_length=1)
    secondary: tuple[str, ...] = ()


class MobilityTag(Frozen):
    """Curation 05: what a mobility exercise works on (one or more areas) and how it is done:
    `dynamic` (controlled reps) or `hold` (static, seconds per side)."""

    areas: tuple[Slug, ...] = Field(min_length=1)
    kind: Literal["dynamic", "hold"]


class Source(Frozen):
    dataset: str = Field(min_length=1)
    source_id: str | None = None
    license: str = Field(min_length=1)
    url: str | None = None


class Exercise(Frozen):
    id: Slug
    name: str = Field(min_length=1)
    pattern: str
    difficulty: StrictInt
    unilateral: bool
    measure: Measure
    sec_per_rep: StrictInt | None = Field(default=None, gt=0)
    load: Load
    equipment: tuple[tuple[str, ...], ...] = ()
    support: Stability | None = None
    muscles: Muscles
    joint_stress: dict[str, StrictInt] = {}
    easier: str | None = None
    harder: str | None = None
    substitutes: tuple[str, ...] = ()
    instructions: tuple[str, ...] = Field(min_length=1)
    # Curation 05: short cues and common mistakes (mobility exercises; optional elsewhere)
    cues: tuple[str, ...] = ()
    mistakes: tuple[str, ...] = ()
    mobility: MobilityTag | None = None
    source: Source
    status: Status
    review_notes: str | None = None

    def doable_with(self, available: set[str], support: Stability | None = None) -> bool:
        """Every requirement group has an available item; support stability is high enough."""
        if not all(any(item in available for item in group) for group in self.equipment):
            return False
        if self.support is not None and support is not None:
            order = list(Stability)
            return order.index(support) >= order.index(self.support)
        return True


class ExerciseFile(Frozen):
    version: str
    pattern: str
    exercises: tuple[Exercise, ...] = Field(min_length=1)


class PatternCoverage(Frozen):
    total: int
    curated: int
    draft: int
    # rules §2: bodyweight, no equipment, every joint stress <= the catalogue requirement
    bodyweight_low_stress: tuple[str, ...]
    bodyweight_low_stress_curated: tuple[str, ...]
    # Which §2 guarantee applies: a curated bodyweight option, or a fallback chain
    # (rules selection.yaml slot_fallbacks). `met` is checked over curated exercises; for a
    # fallback pattern it means the chain ends in a pattern whose bodyweight guarantee is met.
    guarantee: Literal["bodyweight", "fallback"]
    met: bool
    fallback_chain: tuple[str, ...] = ()


class Coverage(Frozen):
    patterns: dict[str, PatternCoverage]
    warnings: tuple[str, ...]


class Catalogue(Frozen):
    """The whole catalogue, checked against the rules. Immutable."""

    version: str
    content_hash: str
    files: tuple[str, ...]
    vocab: Vocab
    exercises: tuple[Exercise, ...]
    coverage: Coverage

    _by_id: dict[str, Exercise] = PrivateAttr(default_factory=dict)

    def model_post_init(self, _context: object) -> None:
        self._by_id = {e.id: e for e in self.exercises}

    def get(self, exercise_id: str) -> Exercise | None:
        return self._by_id.get(exercise_id)
