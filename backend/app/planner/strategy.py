"""Plan strategy (strategist mode, TASK-012; rules §17).

The model reads the user's goal once and answers a `StrategyAnswer` (strict JSON schema with
enums). `resolve` turns it into a `PlanStrategy`: values are clamped to the rules, unknown or
ineligible exercise ids are dropped (with a note for the job log), a null field takes the form
value, and every field records where it came from (`text`, `form` or `default`). The RulePlanner
then builds every week from the strategy; the model never plans a week.

`default_strategy(form)` is the strategy of a plan without a goal text: planning with it gives
exactly today's RulePlanner week (the "Rules" column of compare mode).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from app.planner.base import InvalidRequest, check_days, default_days
from app.plans.schema import WEEKDAYS, Weekday
from app.rules.models import GoalMode, RuleSet
from app.validator.emphasis import active_presets, dropped_presets

StrategyMode = Literal["general_fitness", "strength", "climbing_complement"]
Activity = Literal["none", "climbing", "running", "cycling", "team_sport", "other"]
FinisherChoice = Literal["auto", "always", "never"]
Source = Literal["text", "form", "default"]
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
DEFAULT_SUMMARY = "Planned from your options."
FALLBACK_NOTE = "Planned from your options only: the assistant's answer could not be used."


def _first(n: int):
    """Clamp a list to its first `n` entries (lists are clamped, texts are never cut)."""

    def cut(value: object) -> object:
        return value[:n] if isinstance(value, list) else value

    return BeforeValidator(cut)


def _days(value: object) -> object:
    if isinstance(value, list):
        return [v.strip().lower()[:3] if isinstance(v, str) else v for v in value]
    return value


# --- what the model answers -----------------------------------------------------------------


class ActivityAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Activity
    days: Annotated[list[Weekday] | None, BeforeValidator(_days)] = None


class StrategyAnswer(BaseModel):
    """planner_strategy/1: null = "the text says nothing about it" (the form value is used)."""

    model_config = ConfigDict(extra="forbid")

    mode: StrategyMode
    sessions_per_week: int | None = None
    max_session_min: int | None = None
    days: Annotated[list[Weekday] | None, BeforeValidator(_days)] = None
    external_activity: ActivityAnswer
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


class PlanStrategy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: StrategyMode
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
    sources: dict[str, Source] = {}
    conflicts: list[Conflict] = []
    notes: list[str] = []  # dropped ids, clamped values (job log and review card)
    fallback: bool = False  # the model's answer could not be used

    def goal_mode(self) -> GoalMode:
        """Rules goal mode. `strength` is not a rules mode yet: it plans as general_fitness."""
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
        sources={f: ("form" if f in FORM_FIELDS else "default") for f in FIELDS},
        notes=[note] if note else [],
        fallback=note is not None,
    )


# --- resolving ------------------------------------------------------------------------------


@dataclass
class Checks:
    """What `resolve` needs from the app: the rules, which exercise ids exist and are eligible
    for this user, which patterns have an eligible exercise, and the summary text check."""

    rules: RuleSet
    known: Callable[[str], bool]
    eligible: Callable[[str], bool]
    pattern_ok: Callable[[str], bool]
    text_problem: Callable[[str], str | None] = lambda _t: None
    notes: list[str] = field(default_factory=list)


def resolve(answer: StrategyAnswer, form: FormValues, checks: Checks) -> PlanStrategy:
    """The model's answer → a clamped strategy with sources and conflicts."""
    raw: dict[str, Any] = {
        "mode": answer.mode,
        "sessions_per_week": answer.sessions_per_week,
        "max_session_min": answer.max_session_min,
        "days": answer.days,
        "finisher": answer.finisher,
    }
    sources: dict[str, Source] = {}
    values: dict[str, Any] = {}
    conflicts: list[Conflict] = []
    for name in FORM_FIELDS:
        text = raw[name]
        if text is None or (name == "days" and not text):
            values[name] = form.value(name)
            sources[name] = "form"
            continue
        values[name] = text
        sources[name] = "text"
        if text != form.value(name):
            conflicts.append(Conflict(field=name, text=text, form=form.value(name)))
    act = answer.external_activity
    values["external_activity"] = ExternalActivity(type=act.type, days=list(act.days or []))
    sources["external_activity"] = "text" if act.type != "none" else "default"
    for name in ("emphasis", "required_patterns", "prefer_exercises", "avoid_exercises"):
        values[name] = list(getattr(answer, name))
        sources[name] = "text" if values[name] else "default"
    values["summary"] = answer.summary.strip()
    sources["summary"] = "text"
    strategy = PlanStrategy(**values, sources=sources, conflicts=conflicts)
    return clamp(strategy, form, checks)


def apply_choices(strategy: PlanStrategy, form: FormValues, checks: Checks) -> PlanStrategy:
    """The review card: a conflict switched to `form` takes the form value. Re-clamped, so a
    strategy sent back by the client is always checked again."""
    data = strategy.model_dump()
    for c in strategy.conflicts:
        data[c.field] = c.form if c.use == "form" else c.text
        data["sources"][c.field] = "form" if c.use == "form" else "text"
    return clamp(PlanStrategy(**data), form, checks)


def clamp(strategy: PlanStrategy, form: FormValues, checks: Checks) -> PlanStrategy:
    rules = checks.rules
    s = strategy.model_copy(deep=True)
    notes = list(s.notes)

    def note(text: str) -> None:
        if text not in notes:
            notes.append(text)

    inputs = rules.rule_set.inputs
    spw = min(max(s.sessions_per_week, inputs.sessions_per_week.min), inputs.sessions_per_week.max)
    if spw != s.sessions_per_week:
        note(f"Sessions per week set to {spw} (the rules allow "
             f"{inputs.sessions_per_week.min}-{inputs.sessions_per_week.max}).")  # fmt: skip
    s.sessions_per_week = spw
    lo, hi = inputs.max_session_min.min, inputs.max_session_min.max
    minutes = min(max(s.max_session_min, lo), hi)
    if minutes != s.max_session_min:
        note(f"Session length set to {minutes} minutes (the rules allow {lo}-{hi}).")
    s.max_session_min = minutes
    # days: must fit the sessions and the spacing rules, else the form's, else the defaults
    asked = list(s.days)
    s.days = _valid_days(rules, spw, s.days, form, note)  # type: ignore[assignment]
    if s.days != asked:  # the asked days did not fit: the form's or the default days are used
        s.sources["days"] = "form" if s.days == list(form.days) else "default"
        s.conflicts = [c for c in s.conflicts if c.field != "days"]
    # mode: climbing complement only when the user climbs now (§17)
    if s.mode == "climbing_complement" and s.external_activity.type != "climbing":
        note("Climbing complement needs regular climbing; planned as general fitness.")
        s.mode = "general_fitness"
    if s.external_activity.type == "none":
        s.external_activity.days = []
    s.external_activity.days = sorted(set(s.external_activity.days), key=WEEKDAYS.index)
    # presets: known, conflicts dropped (first wins), at most max_presets
    known_presets = [p for p in s.emphasis if p in rules.emphasis.presets]
    for p in s.emphasis:
        if p not in rules.emphasis.presets:
            note(f"Unknown focus {p!r} dropped.")
    for p in dropped_presets(rules, known_presets):
        note(f"Focus {p!r} dropped (it conflicts with an earlier one or there are too many).")
    s.emphasis = [n for n, _ in active_presets(rules, known_presets)]
    # required patterns: known and possible with the equipment
    req: list[str] = []
    for p in s.required_patterns:
        if p == "conditioning" or p in req:
            continue
        if not checks.pattern_ok(p):
            note(f"Required pattern {p!r} dropped: no exercise fits your setup.")
            continue
        req.append(p)
    s.required_patterns = req[:MAX_REQUIRED]
    # exercise ids: unknown or ineligible are dropped; avoid wins over prefer
    s.avoid_exercises = _ids(s.avoid_exercises, checks, "avoid", note)
    s.prefer_exercises = [
        i for i in _ids(s.prefer_exercises, checks, "prefer", note) if i not in s.avoid_exercises
    ]
    # summary: one sentence that passes the text checks, else a plain one
    if s.summary and not s.fallback:
        problem = _summary_problem(s.summary, checks)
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


def _valid_days(rules: RuleSet, spw: int, days, form: FormValues, note) -> list[str]:
    for candidate, label in ((days, None), (list(form.days), "your form"), (None, "default")):
        try:
            if candidate is None:
                return list(default_days(rules, spw))
            return list(check_days(rules, spw, tuple(candidate)))
        except InvalidRequest:
            if label is None and days:
                note("The training days did not fit the number of sessions or the rest days; "
                     "other days were used.")  # fmt: skip
            continue
    return list(default_days(rules, spw))


def _ids(ids: list[str], checks: Checks, what: str, note) -> list[str]:
    out: list[str] = []
    for i in ids:
        if i in out:
            continue
        if not checks.known(i):
            note(f"Unknown exercise {i!r} dropped from {what}.")
        elif not checks.eligible(i):
            note(f"Exercise {i!r} dropped from {what}: it does not fit your setup or level.")
        else:
            out.append(i)
    return out[:MAX_IDS]


def _summary_problem(text: str, checks: Checks) -> str | None:
    t = text.strip()
    if len(t) > SUMMARY_MAX:
        return f"too long ({len(t)} characters)"
    sentences = [x for x in t.replace("!", ".").replace("?", ".").split(".") if x.strip()]
    if len(sentences) > 1:
        return "more than one sentence"
    return checks.text_problem(t)


def strategy_options(strategy: PlanStrategy) -> dict[str, Any]:
    """Request options (GenerateOptions fields) planned with."""
    return {
        "goal_mode": strategy.goal_mode().value,
        "sessions_per_week": strategy.sessions_per_week,
        "max_session_min": strategy.max_session_min,
        "days": list(strategy.days),
    }
