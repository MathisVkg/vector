"""Text safety for model texts shown to the user (TASK-009 checks; TASK-013: moved here from
the removed LLMPlanner modules).

A text is rejected, never cut (TASK-012, H2): empty, over its limit, a blocked word, the wrong
voice, a digit (except "week N" where allowed), or another exercise's name. A rejected text is
replaced by the caller's fallback.
"""

import re
from dataclasses import dataclass

from app.exercises.models import Catalogue
from app.explain.llm import WRONG_VOICE, _name_patterns, blocked_word

_WEEK_N = re.compile(r"\b(week|session)\s+\d+\b", re.IGNORECASE)

# Text limits (characters) of the block outline (told to the model in the schema descriptions).
LIMITS = {
    "outline_title": 60,
    "outline_summary": 400,
    "session_pattern": 200,
    "week_focus": 80,
    "week_intent": 200,
}


def text_problem(
    text: str,
    catalogue: Catalogue,
    allowed_names: set[str],
    allow_week_digits: bool,
    max_chars: int | None = None,
) -> str | None:
    t = text.strip()
    if not t:
        return "empty"
    if max_chars is not None and len(t) > max_chars:
        return f"too long ({len(t)} > {max_chars} characters)"
    lower = t.lower()
    if word := blocked_word(lower):
        return f"blocked word {word!r}"
    if WRONG_VOICE.search(t):
        return "wrong voice"
    digits = _WEEK_N.sub(" ", t) if allow_week_digits else t
    if re.search(r"\d", digits):
        return "contains a digit"
    rest = t
    for name in sorted(allowed_names, key=len, reverse=True):
        rest = re.sub(re.escape(name), " ", rest, flags=re.IGNORECASE)
    others = tuple(sorted({e.name for e in catalogue.exercises} - allowed_names))
    for name, pattern in _name_patterns(catalogue.content_hash, others):
        if pattern.search(rest):
            return f"names another exercise ({name})"
    return None


@dataclass
class TextResult:
    text: str | None
    replaced: bool


def safe_text(
    text: str | None,
    catalogue: Catalogue,
    allowed_names: set[str],
    fallback: str | None,
    allow_week_digits: bool = False,
    max_chars: int | None = None,
) -> TextResult:
    if not text or not text.strip():
        return TextResult(fallback, False)
    if text_problem(text, catalogue, allowed_names, allow_week_digits, max_chars) is None:
        return TextResult(text.strip(), False)
    return TextResult(fallback, True)
