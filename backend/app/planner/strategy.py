"""Plan strategy (strategist mode, TASK-012 / 013; rules §17).

The model reads the user's goal once and answers a `ModelAnswer` (planner_strategy/3: every
field it fills is `{"quote": ..., "value": ...}`, the quote an exact phrase of the goal, at most
60 characters), converted to a `StrategyAnswer` (values plus `evidence`). The quote sits next to
its value so a model can't file it under another field (live eval, TASK-013). `resolve` turns
the answer into a `PlanStrategy`:

- a field whose quote is missing or not in the goal (case and whitespace ignored) is dropped:
  the form value is used, with a note;
- every field records its source: `text` (a valid quote and a value other than the form's),
  `options` (the form's value, also when the text says the same), `adjusted` (changed to fit the
  rules; the original is kept in `adjustments`), `edited` (the user changed it on the review card)
  or `default` (nothing set);
- values are clamped to the rules, the compatibility rules drop presets / required patterns that
  can't work (emphasis.yaml `compatibility`), unknown or ineligible exercise ids are dropped,
  training days never fall on other-sport days.

The RulePlanner then builds every week from the strategy; the model never plans a week.
`default_strategy(form)` is the strategy of a plan without a goal text: planning with it gives
exactly today's RulePlanner week (the "Rules" column of compare mode).
"""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import combinations
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from app.planner.base import InvalidRequest, check_days, default_days
from app.plans.schema import WEEKDAYS, Weekday
from app.rules.models import GoalMode, RuleSet
from app.validator.emphasis import active_presets, dropped_presets

StrategyMode = Literal["general_fitness", "climbing_complement"]
Activity = Literal["none", "climbing", "running", "cycling", "team_sport", "other"]
FinisherChoice = Literal["auto", "always", "never"]
Source = Literal["text", "options", "adjusted", "edited", "default"]
# emphasis.yaml preset names (a test checks they match the rules)
PresetName = Literal[
    "pull_priority",
    "push_priority",
    "single_leg_priority",
    "posterior_chain",
    "running_support",
    "shoulder_health",
    "core_priority",
    "conditioning",
]
PatternName = Literal[
    "squat", "hinge", "lunge", "h_push", "v_push", "h_pull", "v_pull", "core_ext", "core_rot",
    "shoulder", "calves",
]  # fmt: skip

SUMMARY_MAX = 200
EVIDENCE_MAX = 60  # planner_strategy/3: a short phrase; 40 cut real quotes in the live eval
MAX_IDS = 3
MAX_REQUIRED = 3
FIELDS = (
    "mode",
    "sessions_per_week",
    "max_session_min",
    "days",
    "external_activity",
    "emphasis",
    "required_patterns",
    "prefer_exercises",
    "avoid_exercises",
    "finisher",
    "summary",
)
FORM_FIELDS = ("mode", "sessions_per_week", "max_session_min", "days", "finisher")
LIST_FIELDS = ("emphasis", "required_patterns", "prefer_exercises", "avoid_exercises")
EVIDENCE_FIELDS = tuple(f for f in FIELDS if f != "summary")
DEFAULT_SUMMARY = "Planned from your options."
FALLBACK_NOTE = "Planned from your options only: the assistant's answer could not be used."

# Plain names for the notes (the review card shows the notes as they are).
FIELD_NAME = {
    "mode": "Goal mode",
    "sessions_per_week": "Sessions per week",
    "max_session_min": "Session length",
    "days": "Training days",
    "external_activity": "Other sport",
    "emphasis": "Focus",
    "required_patterns": "Required movements",
    "prefer_exercises": "Preferred exercises",
    "avoid_exercises": "Avoided exercises",
    "finisher": "Finisher",
}
PRESET_NAME = {
    "pull_priority": "Pulling priority",
    "push_priority": "Pushing priority",
    "single_leg_priority": "Single-leg priority",
    "posterior_chain": "Hips and hamstrings",
    "running_support": "Running support",
    "shoulder_health": "Shoulder health",
    "core_priority": "Core priority",
    "conditioning": "Conditioning",
}
PATTERN_NAME = {
    "squat": "Squat", "hinge": "Hinge", "lunge": "Lunge", "h_push": "Horizontal push",
    "v_push": "Vertical push", "h_pull": "Horizontal pull", "v_pull": "Vertical pull",
    "core_ext": "Core (anti-extension)", "core_rot": "Core (anti-rotation)",
    "shoulder": "Shoulder care", "calves": "Calves",
}  # fmt: skip
MODE_NAME = {"general_fitness": "general fitness", "climbing_complement": "climbing complement"}


def _first(n: int):
    """Clamp a list to its first `n` entries (lists are clamped, texts are never cut)."""

    def cut(value: object) -> object:
        return value[:n] if isinstance(value, list) else value

    return BeforeValidator(cut)


def _days(value: object) -> object:
    if isinstance(value, list):
        return [v.strip().lower()[:3] if isinstance(v, str) else v for v in value]
    return value


def _old_mode(value: object) -> object:
    """TASK-013: `strength` was dropped from the modes (it planned as general fitness)."""
    return "general_fitness" if value == "strength" else value


def _old_sources(value: object) -> object:
    """TASK-013: the `form` source is now `options`."""
    if isinstance(value, dict):
        return {k: ("options" if v == "form" else v) for k, v in value.items()}
    return value


# --- what the model answers -----------------------------------------------------------------

Quote = Annotated[
    str | None,
    Field(description=f"An exact quote from the goal, at most {EVIDENCE_MAX} characters."),
]


class Evidence(BaseModel):
    """planner_strategy/2: the quote from the goal that supports each filled field."""

    model_config = ConfigDict(extra="forbid")

    mode: Quote = None
    sessions_per_week: Quote = None
    max_session_min: Quote = None
    days: Quote = None
    external_activity: Quote = None
    emphasis: Quote = None
    required_patterns: Quote = None
    prefer_exercises: Quote = None
    avoid_exercises: Quote = None
    finisher: Quote = None


class ActivityAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Activity
    days: Annotated[list[Weekday] | None, BeforeValidator(_days)] = None


class StrategyAnswer(BaseModel):
    """planner_strategy/2: null / empty = "the text says nothing about it" (the form value is
    used). `evidence` comes first: the model quotes before it fills a field."""

    model_config = ConfigDict(extra="forbid")

    evidence: Evidence = Evidence()
    mode: StrategyMode | None = None
    sessions_per_week: int | None = None
    max_session_min: int | None = None
    days: Annotated[list[Weekday] | None, BeforeValidator(_days)] = None
    external_activity: ActivityAnswer | None = None
    emphasis: Annotated[list[PresetName], _first(2), Field(json_schema_extra={"maxItems": 2})] = []
    required_patterns: Annotated[
        list[PatternName], _first(MAX_REQUIRED), Field(json_schema_extra={"maxItems": 3})
    ] = []
    prefer_exercises: Annotated[
        list[str], _first(MAX_IDS), Field(json_schema_extra={"maxItems": 3})
    ] = []
    avoid_exercises: Annotated[
        list[str], _first(MAX_IDS), Field(json_schema_extra={"maxItems": 3})
    ] = []
    finisher: FinisherChoice | None = None
    summary: str = Field(
        default="",
        description=f"One plain sentence, at most {SUMMARY_MAX} characters.",
    )


# --- planner_strategy/3: the quote next to each value ---------------------------------------

Said = Annotated[
    str, Field(description=f"The exact words of the goal, at most {EVIDENCE_MAX} characters.")
]


class ModeSaid(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: Said
    value: Annotated[StrategyMode, BeforeValidator(_old_mode)]


class NumberSaid(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: Said
    value: int


class DaysSaid(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: Said
    value: Annotated[list[Weekday], BeforeValidator(_days)]


class ActivitySaid(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: Said
    type: Activity
    days: Annotated[list[Weekday] | None, BeforeValidator(_days)] = None


class PresetsSaid(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: Said
    value: Annotated[list[PresetName], _first(2), Field(json_schema_extra={"maxItems": 2})]


class PatternsSaid(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: Said
    value: Annotated[
        list[PatternName], _first(MAX_REQUIRED), Field(json_schema_extra={"maxItems": 3})
    ]


class IdsSaid(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: Said
    value: Annotated[list[str], _first(MAX_IDS), Field(json_schema_extra={"maxItems": 3})]


class FinisherSaid(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: Said
    value: FinisherChoice


class ModelAnswer(BaseModel):
    """What the model answers (planner_strategy/3): null = the goal says nothing about it."""

    model_config = ConfigDict(extra="forbid")

    mode: ModeSaid | None = None
    sessions_per_week: NumberSaid | None = None
    max_session_min: NumberSaid | None = None
    days: DaysSaid | None = None
    external_activity: ActivitySaid | None = None
    emphasis: PresetsSaid | None = None
    required_patterns: PatternsSaid | None = None
    prefer_exercises: IdsSaid | None = None
    avoid_exercises: IdsSaid | None = None
    finisher: FinisherSaid | None = None
    summary: str = Field(
        default="",
        description=f"One plain sentence, at most {SUMMARY_MAX} characters.",
    )

    def to_answer(self) -> "StrategyAnswer":
        """The values and their quotes (`evidence`), as `resolve` reads them."""
        values: dict[str, Any] = {"summary": self.summary}
        evidence: dict[str, str] = {}
        for name in EVIDENCE_FIELDS:
            said = getattr(self, name)
            if said is None:
                continue
            evidence[name] = said.quote
            if name == "external_activity":
                values[name] = {"type": said.type, "days": said.days}
            else:
                values[name] = said.value
        return StrategyAnswer.model_validate({**values, "evidence": evidence})


# --- the strategy -----------------------------------------------------------------------------


class ExternalActivity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Activity = "none"
    days: list[Weekday] = []


class Conflict(BaseModel):
    """The text and the form disagree on a field; `use` is the value planned with."""

    model_config = ConfigDict(extra="forbid")

    field: str
    text: Any
    form: Any
    use: Literal["text", "form"] = "text"


class Adjustment(BaseModel):
    """A value changed to fit the rules: the card shows "4 → 3 (the rules allow 2–3)"."""

    model_config = ConfigDict(extra="forbid")

    field: str
    original: Any
    value: Any
    # range: params min / max; days_fit: the days did not fit the sessions or rest days;
    # days_overlap: moved off the other-sport days; mode_needs_climbing; compatibility: params
    # id; preset_conflict; equipment: nothing fits the setup
    reason: Literal[
        "range",
        "days_fit",
        "days_overlap",
        "mode_needs_climbing",
        "compatibility",
        "preset_conflict",
        "equipment",
    ]
    params: dict[str, str] = {}


class PlanStrategy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Annotated[StrategyMode, BeforeValidator(_old_mode)]
    sessions_per_week: int
    max_session_min: int
    days: list[Weekday]
    external_activity: ExternalActivity = ExternalActivity()
    emphasis: list[str] = []
    required_patterns: list[str] = []
    prefer_exercises: list[str] = []
    avoid_exercises: list[str] = []
    finisher: FinisherChoice = "auto"
    summary: str = DEFAULT_SUMMARY
    sources: Annotated[dict[str, Source], BeforeValidator(_old_sources)] = {}
    conflicts: list[Conflict] = []
    adjustments: list[Adjustment] = []
    evidence: dict[str, str] = {}  # the valid quotes, by field
    notes: list[str] = []  # dropped ids and fields, compatibility, relaxation (shown on top)
    fallback: bool = False  # the model's answer could not be used

    def goal_mode(self) -> GoalMode:
        if self.mode == "climbing_complement":
            return GoalMode.climbing_complement
        return GoalMode.general_fitness

    def line(self) -> dict[str, Any]:
        """The block page's strategy line (translated by the client)."""
        return {"emphasis": list(self.emphasis), "required": list(self.required_patterns)}


@dataclass(frozen=True)
class FormValues:
    """What the form shows: request options with the profile defaults applied. `given` lists
    the fields the user set for this request (the others come from the profile)."""

    goal_mode: str
    sessions_per_week: int
    max_session_min: int
    days: tuple[str, ...]
    finisher: str  # profile: auto / always / off
    given: frozenset[str] = frozenset()

    def value(self, name: str) -> Any:
        return {
            "mode": self.goal_mode,
            "sessions_per_week": self.sessions_per_week,
            "max_session_min": self.max_session_min,
            "days": list(self.days),
            "finisher": profile_to_choice(self.finisher),
        }[name]


def profile_to_choice(profile_finisher: str) -> FinisherChoice:
    return {"off": "never", "always": "always"}.get(profile_finisher, "auto")  # type: ignore[return-value]


def choice_to_profile(choice: str) -> str:
    return {"never": "off", "always": "always"}.get(choice, "auto")


def default_strategy(form: FormValues, note: str | None = None) -> PlanStrategy:
    """Today's behaviour: the form only, no emphasis, no preferences."""
    climbing = form.goal_mode == GoalMode.climbing_complement.value
    return PlanStrategy(
        mode=form.goal_mode,  # type: ignore[arg-type]
        sessions_per_week=form.sessions_per_week,
        max_session_min=form.max_session_min,
        days=list(form.days),  # type: ignore[arg-type]
        external_activity=ExternalActivity(type="climbing" if climbing else "none"),
        finisher=profile_to_choice(form.finisher),
        summary=DEFAULT_SUMMARY,
        sources={f: ("options" if f in FORM_FIELDS else "default") for f in FIELDS},
        notes=[note] if note else [],
        fallback=note is not None,
    )


# --- evidence -------------------------------------------------------------------------------

_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "_": " "})
_EDGE = " \t.,;:!?\"'()"


def normalize(text: str) -> str:
    """Case, whitespace, curly quotes, underscores ("climbing_complement" quotes "climbing
    complement") and Unicode forms ignored."""
    t = unicodedata.normalize("NFKC", text).translate(_QUOTES).lower()
    return re.sub(r"\s+", " ", t).strip()


def quote_ok(quote: str | None, goal: str) -> bool:
    """An exact quote from the goal of at most `EVIDENCE_MAX` characters."""
    if not quote:
        return False
    q = normalize(quote).strip(_EDGE)
    return bool(q) and len(q) <= EVIDENCE_MAX and q in normalize(goal)


# --- resolving ------------------------------------------------------------------------------


@dataclass
class Checks:
    """What `resolve` needs from the app: the rules, which exercise ids exist and are eligible
    for this user, their names, which patterns have an eligible exercise, and the summary text
    check (with the names it may use)."""

    rules: RuleSet
    known: Callable[[str], bool]
    eligible: Callable[[str], bool]
    pattern_ok: Callable[[str], bool]
    text_problem: Callable[[str, set[str]], str | None] = lambda _t, _n: None
    name: Callable[[str], str] = lambda i: i
    notes: list[str] = field(default_factory=list)


def resolve(answer: StrategyAnswer, form: FormValues, checks: Checks, goal: str) -> PlanStrategy:
    """The model's answer → a clamped strategy with evidence, sources and conflicts."""
    quotes = {f: q.strip() for f, q in answer.evidence.model_dump().items()
              if quote_ok(q, goal)}  # fmt: skip
    notes: list[str] = []

    def supported(name: str) -> bool:
        if name in quotes:
            return True
        notes.append(f"{FIELD_NAME[name]} not taken from your goal: no matching quote "
                     "supports it; your options are used.")  # fmt: skip
        return False

    raw: dict[str, Any] = {
        "mode": answer.mode,
        "sessions_per_week": answer.sessions_per_week,
        "max_session_min": answer.max_session_min,
        "days": answer.days or None,
        "finisher": answer.finisher,
    }
    sources: dict[str, Source] = {}
    values: dict[str, Any] = {}
    conflicts: list[Conflict] = []
    used: dict[str, str] = {}
    for name in FORM_FIELDS:
        text = raw[name]
        if text is None or not supported(name):
            values[name] = form.value(name)
            sources[name] = "options"
            continue
        used[name] = quotes[name]
        values[name] = text
        if text == form.value(name):
            sources[name] = "options"  # "matches your options"
        else:
            sources[name] = "text"
            conflicts.append(Conflict(field=name, text=text, form=form.value(name)))
    act = answer.external_activity
    if act is not None and act.type != "none" and supported("external_activity"):
        used["external_activity"] = quotes["external_activity"]
        values["external_activity"] = ExternalActivity(type=act.type, days=list(act.days or []))
        sources["external_activity"] = "text"
    else:
        values["external_activity"] = ExternalActivity()
        sources["external_activity"] = "default"
    for name in LIST_FIELDS:
        given = list(getattr(answer, name))
        if given and supported(name):
            used[name] = quotes[name]
            values[name] = given
            sources[name] = "text"
        else:
            values[name] = []
            sources[name] = "default"
    values["summary"] = answer.summary.strip()
    sources["summary"] = "text"
    strategy = PlanStrategy(**values, sources=sources, conflicts=conflicts, evidence=used,
                            notes=notes)  # fmt: skip
    return clamp(strategy, form, checks)


def apply_choices(strategy: PlanStrategy, form: FormValues, checks: Checks) -> PlanStrategy:
    """The review card: a conflict switched to `form` takes the form value; fields the user
    edited keep the user's value. Re-clamped, so a strategy sent back by the client is always
    checked again (an edited value may be adjusted again)."""
    data = strategy.model_dump()
    adjusted = {a.field for a in strategy.adjustments}
    drop: set[str] = set()
    for c in strategy.conflicts:
        if data["sources"].get(c.field) == "edited":
            continue
        if c.use == "form":
            data[c.field] = c.form
            data["sources"][c.field] = "options"
            drop.add(c.field)
        else:
            data[c.field] = c.text
            data["sources"][c.field] = "adjusted" if c.field in adjusted else "text"
    drop |= {f for f, s in data["sources"].items() if s == "edited"}
    data["adjustments"] = [a for a in data["adjustments"] if a["field"] not in drop]
    return clamp(PlanStrategy(**data), form, checks)


def clamp(strategy: PlanStrategy, form: FormValues, checks: Checks) -> PlanStrategy:
    rules = checks.rules
    s = strategy.model_copy(deep=True)
    notes = list(s.notes)

    def note(text: str) -> None:
        if text not in notes:
            notes.append(text)

    def adjust(name: str, original: Any, value: Any, reason: str, **params: str) -> None:
        s.sources[name] = "adjusted"
        s.adjustments = [a for a in s.adjustments if a.field != name] + [
            Adjustment(field=name, original=original, value=value, reason=reason, params=params)
        ]  # type: ignore[arg-type]
        for c in s.conflicts:  # a conflict offers the adjusted value, not the original
            if c.field == name:
                c.text = value

    inputs = rules.rule_set.inputs
    lo, hi = inputs.sessions_per_week.min, inputs.sessions_per_week.max
    spw = min(max(s.sessions_per_week, lo), hi)
    if spw != s.sessions_per_week:
        adjust("sessions_per_week", s.sessions_per_week, spw, "range", min=str(lo), max=str(hi))
    s.sessions_per_week = spw
    lo, hi = inputs.max_session_min.min, inputs.max_session_min.max
    minutes = min(max(s.max_session_min, lo), hi)
    if minutes != s.max_session_min:
        adjust("max_session_min", s.max_session_min, minutes, "range", min=str(lo), max=str(hi))
    s.max_session_min = minutes
    # other sport: days in week order; climbing complement needs climbing (§17)
    act = s.external_activity
    act.days = sorted(set(act.days), key=WEEKDAYS.index) if act.type != "none" else []
    if s.mode == "climbing_complement" and act.type == "none":
        act.type = "climbing"  # the mode says the user climbs; no days known
        s.sources["external_activity"] = "text" if s.sources.get("mode") == "text" else "options"
    if s.mode == "climbing_complement" and act.type != "climbing":
        adjust("mode", s.mode, "general_fitness", "mode_needs_climbing")
        s.mode = "general_fitness"
    # days: not on other-sport days, fitting the sessions and the spacing rules; else the
    # form's (off the sport days), else the defaults
    asked = list(s.days)
    sport = set(act.days)
    days, why = _fit_days(rules, spw, asked, sport, form)
    if days != sorted(asked, key=lambda d: WEEKDAYS.index(d) if d in WEEKDAYS else 9):
        adjust("days", asked, days, why)
    s.days = days  # type: ignore[assignment]
    # compatibility (emphasis.yaml, 0.3.1): parts that can't work in this mode are dropped
    mode = s.goal_mode()
    for c in rules.emphasis.compatibility:
        if not c.applies(mode, s.emphasis):
            continue
        where = MODE_NAME.get(c.mode.value, c.mode.value) if c.mode else "this plan"
        gone = [p for p in s.emphasis if p in c.drop_presets]
        if gone:
            for p in gone:
                note(f"{PRESET_NAME.get(p, p)} removed: it doesn't fit {where}.")
            kept = [p for p in s.emphasis if p not in gone]
            adjust("emphasis", list(s.emphasis), kept, "compatibility", id=c.id)
            s.emphasis = kept
        drop = {p.value for p in c.drop_required}
        gone = [p for p in s.required_patterns if p in drop]
        if gone:
            for p in gone:
                note(f"{PATTERN_NAME.get(p, p)} as a required movement removed: "
                     f"it doesn't fit {where}.")  # fmt: skip
            kept = [p for p in s.required_patterns if p not in drop]
            adjust("required_patterns", list(s.required_patterns), kept, "compatibility", id=c.id)
            s.required_patterns = kept
    # presets: known, conflicts dropped (first wins), at most max_presets
    known_presets = [p for p in s.emphasis if p in rules.emphasis.presets]
    for p in s.emphasis:
        if p not in rules.emphasis.presets:
            note(f"Unknown focus {p!r} dropped.")
    for p in dropped_presets(rules, known_presets):
        note(f"{PRESET_NAME.get(p, p)} dropped: it conflicts with an earlier focus "
             "or there are too many.")  # fmt: skip
    kept = [n for n, _ in active_presets(rules, known_presets)]
    if kept != s.emphasis:
        adjust("emphasis", list(s.emphasis), kept, "preset_conflict")
    s.emphasis = kept
    # required patterns: known and possible with the equipment
    req: list[str] = []
    for p in s.required_patterns:
        if p == "conditioning" or p in req:
            continue
        if not checks.pattern_ok(p):
            note(f"{PATTERN_NAME.get(p, p)} as a required movement dropped: "
                 "no exercise fits your setup.")  # fmt: skip
            continue
        req.append(p)
    req = req[:MAX_REQUIRED]
    if req != s.required_patterns:
        adjust("required_patterns", list(s.required_patterns), req, "equipment")
    s.required_patterns = req
    # exercise ids: unknown or ineligible are dropped; avoid wins over prefer
    for name in ("avoid_exercises", "prefer_exercises"):
        before = list(getattr(s, name))
        ids = _ids(before, checks, name.split("_")[0], note)
        if name == "prefer_exercises":
            ids = [i for i in ids if i not in s.avoid_exercises]
        if ids != before:
            adjust(name, before, ids, "equipment")
        setattr(s, name, ids)
    # summary: one sentence that passes the text checks (it may name the preferred exercises)
    if s.summary and not s.fallback:
        problem = _summary_problem(s.summary, checks, {checks.name(i) for i in s.prefer_exercises})
        if problem:
            note(f"Summary replaced ({problem}).")
            s.summary = ""
    if not s.summary:
        s.summary = DEFAULT_SUMMARY if not s.emphasis else "A plan built around your focus."
        s.sources["summary"] = "default"
    # conflicts that no longer differ after clamping are dropped
    s.conflicts = [c for c in s.conflicts if c.text != c.form]
    s.notes = notes
    return s


def _fit_days(
    rules: RuleSet, spw: int, asked: list[str], sport: set[str], form: FormValues
) -> tuple[list[str], str]:
    """Training days off the other-sport days that fit the layout: the asked days with the
    sport days replaced (form days first), else the form's days, else any valid days."""

    def valid(days) -> list[str] | None:
        try:
            return list(check_days(rules, spw, tuple(days)))
        except InvalidRequest:
            return None

    if not sport & set(asked) and (ok := valid(asked)):
        return ok, "days_fit"
    why = "days_overlap" if sport & set(asked) else "days_fit"
    pool_order = [*form.days, *WEEKDAYS]
    pool = [d for d in dict.fromkeys(pool_order) if d not in sport]
    keep = [d for d in dict.fromkeys(asked) if d not in sport and d in WEEKDAYS][:spw]
    for base in (keep, [d for d in form.days if d not in sport][:spw], []):
        rest = [d for d in pool if d not in base]
        for extra in combinations(rest, max(0, spw - len(base))):
            if ok := valid([*base, *extra]):
                return ok, why
    for days in (list(form.days), list(default_days(rules, spw))):  # sport days can't be avoided
        if ok := valid(days):
            return ok, why
    return list(default_days(rules, spw)), why


def _ids(ids: list[str], checks: Checks, what: str, note) -> list[str]:
    out: list[str] = []
    for i in ids:
        if i in out:
            continue
        if not checks.known(i):
            note(f"Unknown exercise {i!r} dropped from {what}.")
        elif not checks.eligible(i):
            note(f"{checks.name(i)} dropped from {what}: it does not fit your setup or level.")
        else:
            out.append(i)
    return out[:MAX_IDS]


def _summary_problem(text: str, checks: Checks, names: set[str]) -> str | None:
    t = text.strip()
    if len(t) > SUMMARY_MAX:
        return f"too long ({len(t)} characters)"
    sentences = [x for x in t.replace("!", ".").replace("?", ".").split(".") if x.strip()]
    if len(sentences) > 1:
        return "more than one sentence"
    return checks.text_problem(t, names)


def strategy_options(strategy: PlanStrategy) -> dict[str, Any]:
    """Request options (GenerateOptions fields) planned with."""
    return {
        "goal_mode": strategy.goal_mode().value,
        "sessions_per_week": strategy.sessions_per_week,
        "max_session_min": strategy.max_session_min,
        "days": list(strategy.days),
    }


# --- relaxation (TASK-013, B2) ------------------------------------------------------------------


def relaxations(strategy: PlanStrategy, form: FormValues):
    """The strategy, then ever simpler ones when a week can't be planned: (strategy, step)."""
    s = strategy
    for p in reversed(strategy.required_patterns):
        s = s.model_copy(deep=True, update={
            "required_patterns": [x for x in s.required_patterns if x != p],
            "notes": [*s.notes, f"{PATTERN_NAME.get(p, p)} as a required movement dropped: "
                                "this week could not fit it."],
        })  # fmt: skip
        yield s, "required_patterns"
    for p in reversed(strategy.emphasis):
        s = s.model_copy(deep=True, update={
            "emphasis": [x for x in s.emphasis if x != p],
            "notes": [*s.notes, f"{PRESET_NAME.get(p, p)} dropped: this week could not "
                                "be planned with it."],
        })  # fmt: skip
        yield s, f"preset:{p}"
    if strategy.prefer_exercises:
        s = s.model_copy(deep=True, update={
            "prefer_exercises": [],
            "notes": [*s.notes, "Preferred exercises are no longer favoured: this week could "
                                "not be planned with them."],
        })  # fmt: skip
        yield s, "prefer"
    note = "Planned from your options only: this week could not be planned with the strategy."
    base = default_strategy(form)
    yield base.model_copy(update={"notes": [*strategy.notes, note]}), "default"
