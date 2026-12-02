"""What the LLMPlanner's model returns (structured output, TASK-011).

Strings longer than their limit are cut (not rejected): the limits are guidance for the model
and keep the stored texts short. The texts still go through the safety checks before use.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field, model_validator

Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ModelRole = Literal["main", "secondary", "accessory", "shoulder", "core"]


def _cut(limit: int):
    def cut(value: object) -> object:
        return value[:limit] if isinstance(value, str) else value

    return BeforeValidator(cut)


def Text(limit: int):  # noqa: N802 - a type factory
    return Annotated[str, _cut(limit), Field(max_length=limit)]


def _day(value: object) -> object:
    return value.strip().lower()[:3] if isinstance(value, str) else value


class OutlineWeek(BaseModel):
    focus: Text(80)
    intent: Text(200)
    volume_level: Literal["low", "normal", "high"]
    deload: bool = False


class BlockOutline(BaseModel):
    title: Text(60)
    summary: Text(400)
    weeks: list[OutlineWeek] = Field(min_length=4, max_length=4)
    session_pattern: Text(200)
    key_exercises: list[str] = Field(default=[], max_length=12)

    @model_validator(mode="after")
    def _one_deload(self) -> "BlockOutline":
        if sum(w.deload for w in self.weeks) > 1:
            raise ValueError("at most one deload week")
        return self


class WeekItem(BaseModel):
    exercise_id: str
    role: ModelRole
    sets: int = Field(ge=1, le=10)
    reps_min: int | None = Field(default=None, ge=1, le=100)
    reps_max: int | None = Field(default=None, ge=1, le=100)
    seconds_min: int | None = Field(default=None, ge=1, le=600)
    seconds_max: int | None = Field(default=None, ge=1, le=600)
    rir_min: int | None = Field(default=None, ge=0, le=5)
    rir_max: int | None = Field(default=None, ge=0, le=5)
    rest_s: int = Field(ge=0, le=600)
    note: Text(160) = ""


class WeekFinisher(BaseModel):
    exercise_id: str
    rounds: int = Field(ge=1, le=20)  # 30 s work / 30 s rest rounds (§4.1)


class WeekSession(BaseModel):
    day: Annotated[Weekday, BeforeValidator(_day)]
    title: Text(40)
    focus: Text(80) = ""
    items: list[WeekItem] = Field(min_length=1, max_length=12)
    finisher: WeekFinisher | None = None


class WeekPlan(BaseModel):
    sessions: list[WeekSession] = Field(min_length=1, max_length=7)
    week_note: Text(300) = ""
