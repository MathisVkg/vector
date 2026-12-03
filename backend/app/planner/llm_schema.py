"""What the LLMPlanner's model returns (structured output, TASK-011).

Texts are never cut (TASK-012, H2): a cut text ended mid-word on screen ("…to ensure full mus").
The limit is told to the model in the field description only (a `maxLength` in the schema made
the server's grammar stop the string mid-word); a longer text is rejected by `safe_text` and
the template text is shown instead.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field, model_validator

Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ModelRole = Literal["main", "secondary", "accessory", "shoulder", "core"]


# Text limits (characters). Over-limit texts are rejected in `llm_convert.safe_text`.
LIMITS = {
    "outline_title": 60,
    "outline_summary": 400,
    "session_pattern": 200,
    "week_focus": 80,
    "week_intent": 200,
    "item_note": 160,
    "session_title": 40,
    "session_focus": 80,
    "week_note": 300,
}


def Text(limit: int):  # noqa: N802 - a type factory
    return Annotated[str, Field(description=f"Plain text, at most {limit} characters.")]


def _day(value: object) -> object:
    return value.strip().lower()[:3] if isinstance(value, str) else value


class OutlineWeek(BaseModel):
    focus: Text(LIMITS["week_focus"])
    intent: Text(LIMITS["week_intent"])
    volume_level: Literal["low", "normal", "high"]
    deload: bool = False
    # strategist blocks (TASK-012): one of the block's own presets for this week, or null
    emphasis: str | None = None


class BlockOutline(BaseModel):
    title: Text(LIMITS["outline_title"])
    summary: Text(LIMITS["outline_summary"])
    weeks: list[OutlineWeek] = Field(min_length=4, max_length=4)
    session_pattern: Text(LIMITS["session_pattern"])
    key_exercises: list[str] = Field(default=[], max_length=12)

    @model_validator(mode="after")
    def _one_deload(self) -> "BlockOutline":
        if sum(w.deload for w in self.weeks) > 1:
            raise ValueError("at most one deload week")
        return self


class WeekItem(BaseModel):
    """v3 (TASK-011b): the model chooses; the app doses (reps / seconds, RIR and rest come from
    dosing.yaml for the role, level and mode, like the RulePlanner's picks)."""

    exercise_id: str
    role: ModelRole
    sets: int = Field(ge=1, le=10)
    note: Text(LIMITS["item_note"]) = ""


class WeekFinisher(BaseModel):
    exercise_id: str
    rounds: int = Field(ge=1, le=20)  # 30 s work / 30 s rest rounds (§4.1)


class WeekSession(BaseModel):
    day: Annotated[Weekday, BeforeValidator(_day)]
    title: Text(LIMITS["session_title"])
    focus: Text(LIMITS["session_focus"]) = ""
    items: list[WeekItem] = Field(min_length=1, max_length=12)
    finisher: WeekFinisher | None = None


class WeekPlan(BaseModel):
    sessions: list[WeekSession] = Field(min_length=1, max_length=7)
    week_note: Text(LIMITS["week_note"]) = ""
