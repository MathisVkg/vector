"""§10.2 scoring parts (each 0..1) and the weighted score. Pure functions."""

from dataclasses import dataclass

from app.exercises.models import Exercise
from app.plans.schema import Capabilities
from app.rules.models import Level, RuleSet
from app.validator.rules_math import LOADED, achievable_loads

# Time cost: a unilateral exercise takes about twice as long per set.
UNILATERAL_TIME = 0.75
UNILATERAL_TIME_TIGHT = 0.25
TIGHT_BUDGET_MIN = 45  # max_session_min at or below this counts as a tight budget


@dataclass(frozen=True)
class SlotHistory:
    """What the previous plans say about one slot."""

    previous_exercise: str | None  # same slot in the newest previous plan
    streak_weeks: int  # consecutive previous plans with that exercise in this slot
    recent: frozenset[str]  # exercises used in the variety lookback window


def load_fit(ex: Exercise, role: str, level: Level, caps: Capabilities, rules: RuleSet) -> float:
    """§10.2 load fit (heuristic in selection.yaml `load_fit`)."""
    fit = rules.selection.load_fit
    table = next((v for k, v in fit.min_useful_kg.items() if k.value == ex.pattern), None)
    loaded_role = role in {r.value for r in fit.loaded_roles}
    if ex.load in LOADED and loaded_role and table is not None:
        loads = achievable_loads(caps, ex.load) or []
        best = max(loads, default=0.0) * (fit.unilateral_factor if ex.unilateral else 1.0)
        return min(1.0, best / table[level])
    if ex.load == "machine" and loaded_role:
        return 0.5  # no machine inventory is modelled yet
    # Bodyweight, load `none`, and loaded exercises outside the load table (e.g. a light
    # dumbbell shoulder exercise): closeness to the target difficulty.
    group = "main" if role == "main" else "other"
    target = fit.bodyweight_target_difficulty[group][level]
    return max(0.0, 1.0 - abs(ex.difficulty - target) / fit.difficulty_span)


def continuity(ex: Exercise, role: str, history: SlotHistory, block_max_weeks: int) -> float:
    """Main slots: keep the current block's exercise until the block (§8.5) is over."""
    if role != "main" or history.previous_exercise is None:
        return 0.0
    if ex.id == history.previous_exercise and history.streak_weeks < block_max_weeks:
        return 1.0
    return 0.0


def variety(ex: Exercise, role: str, history: SlotHistory) -> float:
    """Accessories: penalise exercises used in the last weeks of plans."""
    if role != "accessory":
        return 1.0
    return 0.0 if ex.id in history.recent else 1.0


def preference(ex: Exercise, prefs: dict[str, str]) -> float:
    return {"like": 1.0, "dislike": 0.0}.get(prefs.get(ex.id, ""), 0.5)


def time_cost(ex: Exercise, max_session_min: int) -> float:
    if not ex.unilateral:
        return 1.0
    return UNILATERAL_TIME_TIGHT if max_session_min <= TIGHT_BUDGET_MIN else UNILATERAL_TIME


def weighted(parts: dict[str, float], rules: RuleSet) -> float:
    weights = rules.selection.scoring.weights.model_dump()
    return round(sum(weights[k] * parts[k] for k in weights), 4)
