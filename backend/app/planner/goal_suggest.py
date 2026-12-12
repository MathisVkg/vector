"""The goal suggestion (prompt `goal_suggest/2`, TASK-014 D / TASK-015 D; replaces
`planner_strategy`).

The person describes their goal; the model picks a goal id from the list and copies the numbers
and days the text gives, each value with a quote beside it. Deterministic checks decide what
reaches the form (TASK-013 suggestion 1b):

- every quote must be an exact quote of the text (`quote_ok`);
- a number must appear in its quote, as digits or a word ("3", "three", "twice" = 2);
- every day must appear in its quote ("tue", "Tuesday"; "weekend" = Saturday and Sunday);
- one quote may support at most 2 fields (the goal id not counted);
- a value outside the rules' ranges is dropped;
- the goal id needs a quote of the text (TASK-015: else it is dropped, with the sport days
  that came with it), and a climbing or running goal needs its sport named in the text;
- an extra focus the chosen goal already has is dropped (TASK-015);
- a session count whose quote is about another sport ("football twice a week") is dropped
  (TASK-015).

A value that fails is dropped and its form field stays unchanged. Without a model the
suggestion is `unavailable`; planning never needs it.
"""

import json
import logging
import re
import uuid
from functools import lru_cache
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, create_model

from app.config import get_settings
from app.llm_gateway import client
from app.llm_gateway.prompts import load_prompt
from app.planner.base import InvalidRequest, check_days
from app.planner.strategy import EVIDENCE_MAX, Note, length_limits, normalize, note, quote_ok
from app.plans.schema import WEEKDAYS
from app.rules.models import RuleSet

logger = logging.getLogger(__name__)

FEATURE = "goal_suggest"
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
MobilityArea = Literal["hamstrings", "lower_back", "hips", "thoracic_shoulders"]
FIELDS = ("other_sport_days", "sessions_per_week", "max_session_min", "training_days",
          "extra_focus")  # fmt: skip
MAX_FIELDS_PER_QUOTE = 2

NUMBER_WORDS = {
    "one": 1, "once": 1, "two": 2, "twice": 2, "three": 3, "thrice": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20,
    "thirty": 30, "forty": 40, "forty-five": 45, "fifty": 50, "sixty": 60,
}  # fmt: skip
NUMBER_PHRASES = {"half an hour": 30, "half hour": 30, "an hour": 60, "one hour": 60}
DAY_WORDS = {
    "mon": ("mon", "monday", "mondays"),
    "tue": ("tue", "tues", "tuesday", "tuesdays"),
    "wed": ("wed", "weds", "wednesday", "wednesdays"),
    "thu": ("thu", "thur", "thurs", "thursday", "thursdays"),
    "fri": ("fri", "friday", "fridays"),
    "sat": ("sat", "saturday", "saturdays"),
    "sun": ("sun", "sunday", "sundays"),
}
WEEKEND = ("weekend", "weekends")
# TASK-015: the goal quote may be a whole sentence (the person's own words)
GOAL_QUOTE_MAX = 200
# TASK-015: a sport goal needs its sport in the text ("Marathon preparation" is not climbing)
SPORT_GOAL_WORDS = {
    "preparing_for_climbing": ("climb", "boulder"),
    "alongside_climbing": ("climb", "boulder"),
    "alongside_running": ("run", "jog", "marathon", "race", "km", "trail", "5k", "10k"),
    # TASK-019 (0.5.0): the new sport goals
    "alongside_team_sports": (
        "football", "soccer", "basketball", "handball", "hockey", "rugby", "volleyball",
        "futsal", "team", "match", "league", "club",
    ),
    "alongside_racket_sports": (
        "tennis", "padel", "badminton", "squash", "racket", "racquet", "pickleball",
        "ping",
    ),
    "preparing_for_skiing": ("ski", "snowboard", "slope", "piste"),
}  # fmt: skip


def sport_named(goal_id: str, text: str) -> bool:
    """True for a goal without a sport, or when a word of the text starts with its sport."""
    stems = SPORT_GOAL_WORDS.get(goal_id)
    if not stems:
        return True
    parts = [x for w in _words(text) for x in w.split("-")]  # "half-marathon"
    return any(w.startswith(stems) for w in parts)


# TASK-015: a count quoted about another sport is not the strength sessions
SPORT_WORDS = {
    "climb", "climbs", "climbing", "boulder", "bouldering", "run", "runs", "running", "jog",
    "jogging", "race", "races", "marathon", "football", "soccer", "basketball", "tennis",
    "padel", "squash", "swim", "swimming", "cycle", "cycling", "bike", "biking", "ride", "ski",
    "skiing", "hockey", "rugby", "volleyball", "handball", "match", "matches", "games",
}  # fmt: skip
STRENGTH_WORDS = {
    "session", "sessions", "gym", "strength", "train", "training", "workout", "workouts",
    "lift", "lifting", "weights", "here", "app", "exercise", "exercises",
}  # fmt: skip


def _all_required(schema: dict[str, Any]) -> None:
    schema["required"] = list(schema.get("properties", {}))


@lru_cache
def answer_model(goal_ids: tuple[str, ...], presets: tuple[str, ...]) -> type[BaseModel]:
    """The strict answer schema: the goal id and the extra focus are enums of the rules.

    TASK-018: the quotes and day lists carry `maxLength` / `maxItems` in the JSON schema only
    (the server's grammar stops a runaway string; on a CPU, 700 tokens of reasoning inside a
    quote took 2 minutes). The limits are those of the checks, so no accepted answer changes;
    Pydantic doesn't enforce them, and a longer quote is still dropped by `check_answer`.
    Every property is also listed as `required` in the schema (values may still be null / []):
    with optional fields, Ollama's grammar let the model skip them, and it never wrote the
    session length or the extra focus. Pydantic keeps its defaults, so parsing is unchanged."""
    # the limit sits on the string itself (inside `anyOf`), where grammar converters read it
    short = Annotated[str, WithJsonSchema({"type": "string", "maxLength": EVIDENCE_MAX})]
    quote = (short | None, Field(default=None, description="Exact words from the text."))
    days = (list[Weekday], Field(default=[], json_schema_extra={"maxItems": 7}))
    return create_model(
        "GoalSuggestion",
        __config__=ConfigDict(json_schema_extra=_all_required),
        goal_id=(Literal[goal_ids], ...),  # type: ignore[valid-type]
        goal_quote=(
            str,
            Field(
                description="Exact words from the text.",
                json_schema_extra={"maxLength": GOAL_QUOTE_MAX},
            ),
        ),  # fmt: skip
        other_sport_days=days,
        other_sport_days_quote=quote,
        sessions_per_week=(int | None, None),
        sessions_per_week_quote=quote,
        max_session_min=(int | None, None),
        max_session_min_quote=quote,
        training_days=days,
        training_days_quote=quote,
        extra_focus=(Literal[presets] | None, None),  # type: ignore[valid-type]
        extra_focus_quote=quote,
        # TASK-021 (goal_suggest/4): mobility, only for flexibility / stiffness words
        mobility=(bool, Field(default=False)),
        mobility_quote=quote,
        mobility_areas=(list[MobilityArea], Field(default=[], json_schema_extra={"maxItems": 4})),
        mobility_areas_quote=quote,
    )


def model_for(rules: RuleSet) -> type[BaseModel]:
    focus = sorted(n for n, p in rules.emphasis.presets.items() if not p.internal)  # 0.4.1
    return answer_model(tuple(g.id for g in rules.goals.goals), tuple(focus))


# --- the value checks -------------------------------------------------------------------------


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+(?:-[a-z]+)?|\d+", normalize(text))


def numbers_in(quote: str) -> set[int]:
    """The numbers a quote states: digits, number words, "twice", "an hour"."""
    q = normalize(quote).replace("-", " ")  # "half-hour" = "half hour"
    out: set[int] = set()
    for phrase, n in sorted(NUMBER_PHRASES.items(), key=lambda t: -len(t[0])):
        if phrase in q:  # longest first: "half an hour" is not also "an hour"
            out.add(n)
            q = q.replace(phrase, " ")
    out |= {int(n) for n in re.findall(r"\d+", q)}
    out |= {NUMBER_WORDS[w] for w in _words(q) if w in NUMBER_WORDS}
    return out


def sentence_of(quote: str, text: str) -> str | None:
    """0.5.1: the sentence of `text` (split at . ! ? ; and line ends) that contains the quote;
    None when the quote spans sentences or isn't there. At most GOAL_QUOTE_MAX characters."""
    q = normalize(quote).strip(" .,!?;:")
    for part in re.split(r"[.!?;\n]+", text):
        if q and q in normalize(part) and len(part.strip()) <= GOAL_QUOTE_MAX:
            return part.strip()
    return None


def days_in(quote: str) -> set[str]:
    """The weekdays a quote names ("weekend" = Saturday and Sunday)."""
    words = set(_words(quote))
    out = {day for day, names in DAY_WORDS.items() if words & set(names)}
    if words & set(WEEKEND):
        out |= {"sat", "sun"}
    return out


class SuggestedField(BaseModel):
    value: Any
    quote: str


class Dropped(BaseModel):
    field: str
    reason: str  # no_quote / quote_not_in_text / value_not_in_quote / quote_reused / range /
    #              not_asked / days / in_goal / other_sport / goal_dropped /
    #              sport_not_in_text (TASK-015)


class SuggestResult(BaseModel):
    source: Literal["model", "unavailable"]
    goal_id: SuggestedField | None = None
    fields: dict[str, SuggestedField] = {}
    dropped: list[Dropped] = []
    # 0.7.1 (TASK-022b): a suggested length clamped to the session count (strategy note keys)
    notes: list[Note] = []
    model: str | None = None
    latency_ms: int = 0
    prompt_version: str | None = None


def check_answer(answer: BaseModel, text: str, rules: RuleSet,
                 form: dict[str, Any] | None = None) -> SuggestResult:  # fmt: skip
    """Apply the deterministic value checks to a model answer."""
    form = form or {}
    a = answer.model_dump()
    out = SuggestResult(source="model")
    goal = rules.goals.get(a.get("goal_id"))
    goal_quote = (a.get("goal_quote") or "").strip()
    if goal is not None and not goal_quote:
        out.dropped.append(Dropped(field="goal_id", reason="no_quote"))
        goal = None
    elif goal is not None and not quote_ok(goal_quote, text, GOAL_QUOTE_MAX):
        # TASK-015: an invented quote; the goal (and its sport days) are not suggested
        out.dropped.append(Dropped(field="goal_id", reason="quote_not_in_text"))
        goal = None
    if goal is not None and not sport_named(goal.id, text):
        # TASK-015: a climbing / running goal for a text that never names the sport
        out.dropped.append(Dropped(field="goal_id", reason="sport_not_in_text"))
        goal = None
    if goal is not None:
        out.goal_id = SuggestedField(value=goal.id, quote=goal_quote)
    elif a.get("other_sport_days"):
        out.dropped.append(Dropped(field="other_sport_days", reason="goal_dropped"))
        a["other_sport_days"] = []
    chosen = (
        goal or rules.goals.get(form.get("goal_id")) or rules.goals.get(rules.goals.default_goal)
    )
    inputs = rules.rule_set.inputs
    uses: dict[str, int] = {}
    for name in FIELDS:
        value, quote = a.get(name), (a.get(f"{name}_quote") or "").strip()
        if value in (None, [], ""):
            continue

        def drop(reason: str, field: str = name) -> None:
            out.dropped.append(Dropped(field=field, reason=reason))

        if not quote:
            drop("no_quote")
            continue
        if not quote_ok(quote, text):
            drop("quote_not_in_text")
            continue
        if name in ("sessions_per_week", "max_session_min"):
            if value not in numbers_in(quote):
                drop("value_not_in_quote")
                continue
            words = set(_words(quote))
            if name == "sessions_per_week" and words & SPORT_WORDS and not words & STRENGTH_WORDS:
                drop("other_sport")  # "football twice a week" is not 2 strength sessions
                continue
            rng = (
                inputs.sessions_per_week if name == "sessions_per_week" else inputs.max_session_min
            )
            if value not in rng:
                drop("range")
                continue
            most = chosen.max_sessions if name == "sessions_per_week" else None
            if most is not None and value > most:
                drop("goal_max_sessions")  # 0.7.0: Back after a break plans up to 3
                continue
        if name in ("other_sport_days", "training_days"):
            if not set(value) <= days_in(quote) and name == "other_sport_days":
                # 0.5.1 (F1): the sentence of the text that holds the quote ("Football on
                # Tuesday and Thursday, matches on Saturday" quoted in part)
                sentence = sentence_of(quote, text)
                if sentence and set(value) <= days_in(sentence):
                    quote = sentence
            if not set(value) <= days_in(quote):
                drop("value_not_in_quote")
                continue
            if set(_words(quote)) & set(WEEKEND):  # "weekend" = Saturday and Sunday
                value = [*value, "sat", "sun"]
            value = sorted(set(value), key=WEEKDAYS.index)
        if name == "other_sport_days" and not chosen.other_sport.ask_days:
            drop("not_asked")
            continue
        if name == "extra_focus" and value in chosen.presets:
            drop("in_goal")  # TASK-015: the goal already has this focus
            continue
        if name == "training_days":
            spw = out.fields["sessions_per_week"].value if "sessions_per_week" in out.fields \
                else form.get("sessions_per_week") or len(value)  # fmt: skip
            try:
                check_days(rules, spw, tuple(value))
            except InvalidRequest:  # wrong count or spacing
                drop("days")
                continue
        key = normalize(quote)
        if uses.get(key, 0) >= MAX_FIELDS_PER_QUOTE:
            drop("quote_reused")
            continue
        uses[key] = uses.get(key, 0) + 1
        out.fields[name] = SuggestedField(value=value, quote=quote)
    _fit_length(rules, chosen, form, out)
    _check_mobility(a, text, out)
    return out


def _fit_length(rules: RuleSet, goal, form: dict[str, Any], out: SuggestResult) -> None:
    """0.7.1 (TASK-022b): a suggested length outside what the session count allows (4 x 75 →
    60; get_stronger / build_muscle 4 x 30 → 45) is clamped, with the strategy's note."""
    length = out.fields.get("max_session_min")
    count = out.fields.get("sessions_per_week")
    spw = count.value if count is not None else form.get("sessions_per_week")
    if length is None or not isinstance(spw, int):
        return
    least, top = length_limits(rules, goal, spw)
    value = length.value
    if value > top:
        out.notes.append(note("sessions_max_minutes", value=str(value), max=str(top),
                              sessions=str(spw)))  # fmt: skip
        value = top
    if least is not None and value < least:
        out.notes.append(note("goal_min_minutes", value=str(value), min=str(least),
                              sessions=str(spw)))  # fmt: skip
        value = least
    if value != length.value:
        out.fields["max_session_min"] = SuggestedField(value=value, quote=length.quote)


# --- TASK-021: mobility (spec §19.6) -----------------------------------------------------------
# Only words about flexibility or stiffness turn mobility on. Pain, injury or a diagnosis never
# does: "back pain" alone suggests nothing and nothing about it is kept (no health inference).
MOBILITY_WORDS = (
    "flexib", "flexy", "stiff", "tight", "mobility", "mobile", "posture", "supple", "stretch",
    "limber", "touch my toes", "touch the floor", "touch my feet", "hunch", "slouch",
    "loosen", "range of motion",
)  # fmt: skip
HEALTH_WORDS = (
    "pain", "ache", "aching", "hurt", "injur", "sciatica", "hernia", "disc", "scoliosis",
    "arthritis", "physio", "doctor", "surgery", "operation", "diagnos", "sore", "strain",
    "sprain",
)  # fmt: skip
AREA_WORDS: dict[str, tuple[str, ...]] = {
    "hamstrings": ("hamstring", "toes", "toe touch", "back of my legs", "back of the legs",
                   "touch the floor", "touch my feet"),
    "lower_back": ("lower back", "low back", "back"),
    "hips": ("hip", "groin", "squat"),
    "thoracic_shoulders": ("shoulder", "upper back", "posture", "hunch", "slouch", "chest",
                           "neck", "desk"),
}  # fmt: skip


def mobility_named(quote: str) -> bool:
    q = normalize(quote)
    return any(w in q for w in MOBILITY_WORDS)


def health_only(quote: str) -> bool:
    """A quote about pain / injury without a flexibility or stiffness word."""
    q = normalize(quote)
    return any(w in q for w in HEALTH_WORDS) and not mobility_named(quote)


def areas_in(quote: str) -> set[str]:
    q = normalize(quote)
    return {a for a, words in AREA_WORDS.items() if any(w in q for w in words)}


def _check_mobility(a: dict[str, Any], text: str, out: SuggestResult) -> None:
    on, quote = bool(a.get("mobility")), (a.get("mobility_quote") or "").strip()
    areas, a_quote = list(a.get("mobility_areas") or []), (a.get("mobility_areas_quote") or "")
    a_quote = a_quote.strip()
    if not on:
        if areas:
            out.dropped.append(Dropped(field="mobility_areas", reason="mobility_off"))
        return
    reason = None
    if not quote:
        reason = "no_quote"
    elif not quote_ok(quote, text):
        reason = "quote_not_in_text"
    elif health_only(quote) or not mobility_named(quote):
        reason = "not_mobility"  # "back pain" alone turns nothing on (and isn't kept)
    if reason is not None:
        # a dropped health quote is not echoed back: the field name and reason only
        out.dropped.append(Dropped(field="mobility", reason=reason))
        if areas:
            out.dropped.append(Dropped(field="mobility_areas", reason="mobility_off"))
        return
    out.fields["mobility"] = SuggestedField(value=True, quote=quote)
    if not areas:
        return
    if not a_quote:
        a_quote = quote
    if not quote_ok(a_quote, text) or health_only(a_quote):
        out.dropped.append(Dropped(field="mobility_areas", reason="quote_not_in_text"
                                   if not quote_ok(a_quote, text) else "not_mobility"))  # fmt: skip
        return
    named = areas_in(a_quote) | areas_in(quote)
    kept = [x for x in areas if x in named]
    if not kept:
        out.dropped.append(Dropped(field="mobility_areas", reason="value_not_in_quote"))
        return
    out.fields["mobility_areas"] = SuggestedField(value=kept, quote=a_quote)


# --- the call ---------------------------------------------------------------------------------


def brief(text: str, rules: RuleSet, form: dict[str, Any]) -> dict[str, Any]:
    """What the model gets: the goal list, the limits, the form values and the text (no
    health data). TASK-019: the fixed parts first, so the model server's prompt cache keeps
    them between calls; only the form and the text change."""
    inputs = rules.rule_set.inputs
    return {
        "goals": [
            {
                "id": g.id,
                "group": g.group,
                "for": g.model_hint,
                "asks_sport_days": g.other_sport.type if g.other_sport.ask_days else None,
            }
            for g in rules.goals.goals
        ],  # fmt: skip
        "focus_options": sorted(n for n, p in rules.emphasis.presets.items() if not p.internal),
        "limits": {
            "sessions_per_week": [inputs.sessions_per_week.min, inputs.sessions_per_week.max],
            "max_session_min": [inputs.max_session_min.min, inputs.max_session_min.max],
        },
        "form": {
            k: form.get(k)
            for k in ("goal_id", "sessions_per_week", "max_session_min", "days", "other_sport_days")
        },  # fmt: skip
        "text": text,
    }


WARMUP_TEXT = "general fitness"


async def warm_up() -> None:
    """TASK-019: one goal suggestion in the background after the model server is found (app
    start, server back), so it loads the model before a person asks. Not a user call: logged as
    `goal_suggest_warmup` with no user; never raises."""
    from app.rules import get_rules

    try:
        rules = get_rules()
        prompt = load_prompt(FEATURE)
        if not client.configured():
            return
        facts = brief(WARMUP_TEXT, rules, {})
        res = await client.call(
            feature=FEATURE,
            prompt=prompt,
            system=prompt.render(),
            user=json.dumps(facts, ensure_ascii=False, separators=(",", ":")),
            schema=model_for(rules),
            log_input=facts,
            user_id=None,
            timeout=get_settings().LLM_SUGGEST_TIMEOUT_S,
            warmup=True,
        )
        logger.info("LLM warm-up %s in %d ms", "done" if res.value else "failed", res.latency_ms)
    except Exception:  # a warm-up must never break anything
        logger.exception("LLM warm-up failed")


async def suggest(
    text: str, rules: RuleSet, form: dict[str, Any], user_id: uuid.UUID | None
) -> SuggestResult:
    prompt = load_prompt(FEATURE)
    if not client.configured():
        return SuggestResult(source="unavailable", prompt_version=prompt.version)
    facts = brief(text, rules, form)
    res = await client.call(
        feature=FEATURE,
        prompt=prompt,
        system=prompt.render(),
        user=json.dumps(facts, ensure_ascii=False, separators=(",", ":")),
        schema=model_for(rules),
        log_input=facts,
        user_id=user_id,
        timeout=get_settings().LLM_SUGGEST_TIMEOUT_S,
    )
    if res.value is None:
        return SuggestResult(source="unavailable", model=res.model, latency_ms=res.latency_ms,
                             prompt_version=prompt.version)  # fmt: skip
    out = check_answer(res.value, text, rules, form)
    out.model, out.latency_ms, out.prompt_version = res.model, res.latency_ms, prompt.version
    return out
