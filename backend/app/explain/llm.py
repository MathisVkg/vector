"""Reason codes -> LLM rewrite -> text checks -> template fallback (architecture §3, §5).

The model only rephrases facts it is given: the exercise, the item's dose, its reason codes
with their approved sentences, the goal mode and level, and the setup facts that apply. The
text is accepted only if it passes every check; otherwise the card shows the template text.
"""

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from pydantic import BaseModel

from app.config import get_settings
from app.exercises.models import Catalogue, Exercise
from app.explain.templates import sentence
from app.plans.schema import PlanItem
from app.rules.models import RuleSet

FEATURE = "explain_item"
MAX_CHARS = 320
MAX_SENTENCES = 3
BLOCKLIST = (
    "injur", "diagnos", "cure", "heal", "pain-free", "guarantee", "doctor", "medical", "rehab",
    "treat",
    # TASK-012 (H3): the app's internal words never reach the user
    "volume cap", "validator", "repair", "schema",
)  # fmt: skip
# "heal" is a stem (heals, healing) but not "health": "shoulder health" is a plan focus (TASK-012)
_ALLOWED_AFTER = {"heal": "th"}


def blocked_word(lower: str) -> str | None:
    """The first BLOCKLIST entry in the lower-cased text, or None."""
    for word in BLOCKLIST:
        start = lower.find(word)
        while start != -1:
            after = _ALLOWED_AFTER.get(word)
            end = start + len(word)
            if not after or lower[end : end + len(after)] != after:
                return word
            start = lower.find(word, end)
    return None


WRONG_VOICE = re.compile(r"\b(you|i)\s+(chose|picked|selected)\b", re.IGNORECASE)
PROTECTED_JOINT = "Chosen to be easy on a joint you protect."


class Explanation(BaseModel):
    text: str


@dataclass(frozen=True)
class ExplainResult:
    text: str
    source: str  # llm | template
    model: str | None = None


def template_text(item: PlanItem, rules: RuleSet) -> str:
    """What the card shows without the model: the approved reason sentences."""
    return " ".join(sentence(rules, r.code, r.params) for r in item.reasons)


# --- facts ------------------------------------------------------------------------------------


def _range(lo: int | None, hi: int | None) -> str | None:
    if lo is None or hi is None:
        return None
    return str(lo) if lo == hi else f"{lo}-{hi}"


def dose_text(item: PlanItem) -> str:
    parts = [f"{item.sets} sets"]
    if reps := _range(item.reps_min, item.reps_max):
        parts.append(f"{reps} reps")
    if secs := _range(item.seconds_min, item.seconds_max):
        parts.append(f"{secs} seconds")
    if rir := _range(item.rir_min, item.rir_max):
        parts.append(f"{rir} reps in reserve")
    parts.append(f"{item.rest_sec} s rest")
    return ", ".join(parts)


def setup_facts(item: PlanItem, ex: Exercise) -> list[str]:
    """Only the capability facts that apply to this exercise's load type."""
    facts = []
    hint = item.load_hint
    if hint and hint.loads_kg:
        lo, hi = min(hint.loads_kg), max(hint.loads_kg)
        kinds = {
            "dumbbell_pair": "a pair of dumbbells",
            "dumbbell_single": "a single dumbbell",
            "kettlebell": "a kettlebell",
            "barbell": "a barbell",
        }
        kind = kinds.get(hint.load_type, hint.load_type.replace("_", " "))
        facts.append(f"{kind} from {lo:g} to {hi:g} kg in the current setup")
    elif ex.load == "bodyweight":
        facts.append("bodyweight only, no load needed")
    if ex.support:
        facts.append(f"needs a support of {ex.support.value} stability or better")
    return facts


def reason_facts(item: PlanItem, rules: RuleSet, allow_health: bool) -> list[dict[str, str]]:
    out = []
    for r in item.reasons:
        if r.code == "joint_friendly" and not allow_health:
            # Health data: the joint is not sent unless LLM_ALLOW_HEALTH_DATA=true.
            out.append({"code": r.code, "sentence": PROTECTED_JOINT})
        else:
            out.append({"code": r.code, "sentence": sentence(rules, r.code, r.params)})
    return out


def build_facts(
    item: PlanItem, ex: Exercise, rules: RuleSet, goal_mode: str, level: str
) -> dict[str, Any]:
    """Everything the model may use. Nothing else (no profile, email, name or limitations)."""
    return {
        "exercise": ex.name,
        "pattern": ex.pattern.replace("_", " "),
        "primary_muscles": [m.replace("_", " ") for m in ex.muscles.primary],
        "secondary_muscles": [m.replace("_", " ") for m in ex.muscles.secondary],
        "difficulty": f"{ex.difficulty} of 5",
        "load_type": ex.load.replace("_", " "),
        "one_side_at_a_time": ex.unilateral,
        "dose": dose_text(item),
        "role": item.role,
        "reasons": reason_facts(item, rules, get_settings().LLM_ALLOW_HEALTH_DATA),
        "goal_mode": goal_mode.replace("_", " "),
        "level": level,
        "setup": setup_facts(item, ex),
    }


# --- checks -----------------------------------------------------------------------------------


@lru_cache(maxsize=4)
def _name_patterns(catalogue_hash: str, names: tuple[str, ...]) -> list[tuple[str, re.Pattern]]:
    return [(n, re.compile(rf"(?<!\w){re.escape(n)}(?!\w)", re.IGNORECASE)) for n in names]


def check_text(text: str, item_name: str, catalogue: Catalogue) -> str | None:
    """None if the text may be shown, else why it is rejected."""
    stripped = text.strip()
    if not stripped:
        return "empty"
    if len(stripped) > MAX_CHARS:
        return f"too long ({len(stripped)} characters)"
    if len(re.findall(r"[.!?]+(?:\s|$)", stripped)) > MAX_SENTENCES:
        return "more than three sentences"
    if re.search(r"\d", stripped):
        return "contains a digit"
    lower = stripped.lower()
    if word := blocked_word(lower):
        return f"blocked word {word!r}"
    # The app chose the exercise: not the user, not the model.
    if m := WRONG_VOICE.search(stripped):
        return f"wrong voice {m.group(0)!r}"
    # Exercise names: the item's own name is allowed; no other catalogue name may appear.
    rest = re.sub(re.escape(item_name), " ", stripped, flags=re.IGNORECASE)
    names = tuple(sorted({e.name for e in catalogue.exercises} - {item_name}))
    for name, pattern in _name_patterns(catalogue.content_hash, names):
        if pattern.search(rest):
            return f"names another exercise ({name})"
    return None


def facts_message(facts: dict[str, Any]) -> str:
    return "Facts (JSON):\n" + json.dumps(facts, ensure_ascii=False, indent=1)
