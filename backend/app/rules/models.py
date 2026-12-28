"""Typed models for the training rule files (`rules/v<major>.<minor>/*.yaml`).

Every model forbids unknown keys and is immutable. Section numbers refer to
`docs/training-rules-v0.1.md`.
"""

import string
from datetime import date
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

# --- Vocabularies -----------------------------------------------------------


class GoalMode(StrEnum):
    general_fitness = "general_fitness"
    climbing_complement = "climbing_complement"


class Level(StrEnum):
    beginner = "beginner"
    intermediate = "intermediate"


class Pattern(StrEnum):
    squat = "squat"
    hinge = "hinge"
    lunge = "lunge"
    h_push = "h_push"
    v_push = "v_push"
    h_pull = "h_pull"
    v_pull = "v_pull"
    core_ext = "core_ext"
    core_rot = "core_rot"
    shoulder = "shoulder"
    calves = "calves"  # 0.3.0: emphasis presets only (no template slot)
    isolation = "isolation"  # 0.5.0: presets and goals only (curls, extensions, wrist curls)
    conditioning = "conditioning"
    mobility = "mobility"  # 0.6.0 (TASK-021): mobility add-on only (no template slot, §19)


class Role(StrEnum):
    main = "main"
    secondary = "secondary"
    accessory = "accessory"
    finisher = "finisher"
    mobility = "mobility"  # 0.6.0: the mobility part and rest-day mobility sessions (§19)


class BlockName(StrEnum):
    warmup = "warmup"
    main = "main"
    accessory = "accessory"
    finisher = "finisher"
    cooldown = "cooldown"


class Severity(StrEnum):
    none = "none"
    mild = "mild"
    severe = "severe"


class FinisherSetting(StrEnum):
    auto = "auto"
    always = "always"
    off = "off"


class Stability(StrEnum):
    low = "low"
    medium = "medium"
    high = "high"


Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Name = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]


class Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


# --- Range ------------------------------------------------------------------


class Range(Frozen):
    """Inclusive integer range. YAML accepts a single number or a `[min, max]` pair."""

    min: StrictInt
    max: StrictInt

    @model_validator(mode="before")
    @classmethod
    def _coerce(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("expected a number or a [min, max] pair")
        if isinstance(value, int):
            return {"min": value, "max": value}
        if isinstance(value, list | tuple):
            if len(value) != 2:
                raise ValueError("expected a number or a [min, max] pair")
            return {"min": value[0], "max": value[1]}
        return value

    @model_validator(mode="after")
    def _ordered(self) -> "Range":
        if self.min > self.max:
            raise ValueError(f"min ({self.min}) must be <= max ({self.max})")
        return self

    def __contains__(self, value: int) -> bool:
        return self.min <= value <= self.max


class SecondsUnits(Frozen):
    duration: Literal["seconds"]
    rest: Literal["seconds"]


# --- rule_set.yaml (§1) -----------------------------------------------------


class Inputs(Frozen):
    sessions_per_week: Range
    max_session_min: Range
    history_weeks: StrictInt = Field(gt=0)
    # 0.7.1 (TASK-022b): the longest session at this many sessions a week
    max_session_min_by_sessions: dict[StrictInt, StrictInt] = {}

    def max_minutes(self, sessions: int) -> int:
        """The longest session the rules allow at `sessions` a week."""
        top = self.max_session_min.max
        return min(top, self.max_session_min_by_sessions.get(sessions, top))


class Units(Frozen):
    load: Literal["kg"]
    time: Literal["seconds"]
    note: str


class Later(Frozen):
    goal_modes: tuple[str, ...]
    levels: tuple[str, ...]


class RuleSetFile(Frozen):
    version: str
    status: Literal["draft", "reviewed"]
    reviewed_on: date
    goal_modes: tuple[GoalMode, ...]
    levels: tuple[Level, ...]
    limitation_severities: tuple[Severity, ...]
    inputs: Inputs
    units: Units
    later: Later


# --- patterns.yaml (§2) -----------------------------------------------------


class CatalogueRequirement(Frozen):
    min_exercises_per_pattern: StrictInt = Field(ge=1)
    bodyweight: bool
    max_joint_stress: StrictInt = Field(ge=0)


class PatternInfo(Frozen):
    description: str = Field(min_length=1)
    examples: tuple[str, ...] = ()


class PatternsFile(Frozen):
    version: str
    catalogue_requirement: CatalogueRequirement
    patterns: dict[Pattern, PatternInfo]


# --- templates.yaml (§3) ----------------------------------------------------


class Slot(Frozen):
    id: str = Field(pattern=r"^[A-Za-z0-9_]+$")
    pattern: Pattern
    role: Role
    dosing: str | None = None
    optional: bool = False


class SessionTemplate(Frozen):
    slots: tuple[Slot, ...] = Field(min_length=1)
    region: Name | None = None  # 0.7.0 (§3.5): a split session (templates.yaml `regions`)


class WeeklyLayout(Frozen):
    weeks: tuple[tuple[str, ...], ...] = Field(min_length=1)
    min_rest_days_between: StrictInt = Field(ge=0)
    example_days: tuple[Weekday, ...] = ()
    # 0.7.0 (§3.5): rest days between sessions of different regions (upper then lower); None:
    # `min_rest_days_between` between any two sessions
    split_rest_days_between: StrictInt | None = Field(default=None, ge=0)

    def rest_days(self, region_a: str | None, region_b: str | None) -> int:
        """Rest days needed between two sessions in a row (0.7.0: by their regions)."""
        if (
            self.split_rest_days_between is not None
            and region_a is not None
            and region_b is not None
            and region_a != region_b
        ):
            return self.split_rest_days_between
        return self.min_rest_days_between


class SlotChange(Frozen):
    slot: str
    replace_pattern: Pattern | None = None
    set_dosing: str | None = None
    reason_code: str | None = None

    @model_validator(mode="after")
    def _does_something(self) -> "SlotChange":
        if self.replace_pattern is None and self.set_dosing is None:
            raise ValueError("a slot change needs replace_pattern and/or set_dosing")
        return self


class AddedSlot(Frozen):
    after: str
    slot: Slot
    reason_code: str | None = None


class ShoulderSlotRule(Frozen):
    mandatory: bool
    prefer: tuple[str, ...] = ()


class OptionalAccessory(Frozen):
    id: Name
    example: str
    dosing: str
    when: Literal["time_allows"]
    reason_code: str | None = None


class ClimbingModifications(Frozen):
    slot_changes: tuple[SlotChange, ...] = ()
    added_slots: tuple[AddedSlot, ...] = ()
    min_push_slots_per_session: StrictInt = Field(ge=0)
    push_patterns: tuple[Pattern, ...]
    shoulder_slot: ShoulderSlotRule
    full_volume_patterns: tuple[Pattern, ...] = ()
    preferred_core_pattern: Pattern
    optional_accessories: tuple[OptionalAccessory, ...] = ()


class ShortTemplates(Frozen):
    """0.4.0 (§3.4): the slots each session keeps when it is short, per goal mode."""

    keep: dict[GoalMode, dict[str, tuple[str, ...]]]


class TemplatesFile(Frozen):
    version: str
    sessions: dict[str, SessionTemplate]
    weekly_layouts: dict[StrictInt, WeeklyLayout]
    climbing_complement: ClimbingModifications
    short_sessions: ShortTemplates | None = None
    regions: dict[Name, tuple[Pattern, ...]] = {}  # 0.7.0 (§3.5)

    def region_of(self, template: str) -> str | None:
        """A split session's region (0.7.0), None for a full-body template."""
        t = self.sessions.get(template)
        return t.region if t is not None else None

    def allows(self, template: str, pattern: str) -> bool:
        """0.7.0: whether a session of `template` takes items of `pattern` (full body: all;
        the finisher and mobility belong to every session)."""
        region = self.region_of(template)
        if region is None or pattern in ("conditioning", "mobility"):
            return True
        return pattern in {p.value for p in self.regions.get(region, ())}

    def resolved(self, mode: GoalMode, short: bool = False) -> dict[str, tuple[Slot, ...]]:
        """Sessions for a goal mode, with the §3.3 modifications applied; `short`: the short
        variants (0.4.0).

        Assumes the references were checked (see `checks.py`).
        """
        sessions = {name: list(t.slots) for name, t in self.sessions.items()}
        if mode is GoalMode.climbing_complement:
            mods = self.climbing_complement
            for change in mods.slot_changes:
                for slots in sessions.values():
                    for i, slot in enumerate(slots):
                        if slot.id == change.slot:
                            update: dict[str, Any] = {}
                            if change.replace_pattern is not None:
                                update["pattern"] = change.replace_pattern
                            if change.set_dosing is not None:
                                update["dosing"] = change.set_dosing
                            slots[i] = slot.model_copy(update=update)
            for added in mods.added_slots:
                for slots in sessions.values():
                    ids = [s.id for s in slots]
                    if added.after in ids:
                        slots.insert(ids.index(added.after) + 1, added.slot)
        if short and self.short_sessions is not None:
            keep = self.short_sessions.keep.get(mode, {})
            sessions = {
                name: [s for s in slots if s.id in keep[name]] if name in keep else slots
                for name, slots in sessions.items()
            }
        return {name: tuple(slots) for name, slots in sessions.items()}


# --- session.yaml (§4, §4.1) ------------------------------------------------


class Block(Frozen):
    name: BlockName
    duration: Literal["computed"] | Range
    roles: tuple[Role, ...] = ()
    parts: dict[str, StrictInt] | None = None
    optional: bool = False


class SetTime(Frozen):
    formula: str
    default_sec_per_rep: StrictInt = Field(gt=0)
    unilateral_counts_each_side: bool


class Budget(Frozen):
    max_total: Literal["max_session_min"]
    hard: bool


class ReductionStep(Frozen):
    step: StrictInt = Field(ge=1)
    action: Literal["remove", "remove_one", "rest_to_min", "sets_delta", "reject"]
    role: Role | None = None
    pattern: Pattern | None = None
    delta: StrictInt | None = None
    not_in_modes: tuple[GoalMode, ...] = ()
    only_short: bool = False  # 0.4.0: a step of short sessions only (session.yaml short_sessions)
    # 0.5.0: an `only_short` step also applies to plans dosed with these variants (dosing.yaml
    # `variants`, e.g. strength: 4 sets with long rests)
    also_variants: tuple[str, ...] = ()
    # 0.5.0: a step only for plans dosed with these variants (mains a second set down)
    only_variants: tuple[str, ...] = ()
    min_sets: StrictInt | None = Field(default=None, ge=1)  # 0.4.0: sets_delta never below this
    message_key: str | None = None
    reason_code: str | None = None

    @model_validator(mode="after")
    def _shape(self) -> "ReductionStep":
        target = (self.role is not None) + (self.pattern is not None)
        if self.action == "reject":
            if target or not self.message_key:
                raise ValueError("reject needs message_key and no role/pattern")
        elif self.action == "remove":
            if target != 1:
                raise ValueError("remove needs exactly one of role or pattern")
        elif self.role is None or self.pattern is not None:
            raise ValueError(f"{self.action} needs a role (and no pattern)")
        if self.action == "sets_delta" and (self.delta is None or self.delta >= 0):
            raise ValueError("sets_delta needs a negative delta")
        if self.action != "sets_delta" and self.delta is not None:
            raise ValueError("delta is only allowed with sets_delta")
        return self


class IntervalFormat(Frozen):
    work: StrictInt = Field(gt=0)
    rest: StrictInt = Field(ge=0)


class EmomFormat(Frozen):
    interval: StrictInt = Field(gt=0)


class FinisherFormats(Frozen):
    intervals: IntervalFormat
    emom: EmomFormat


class FinisherRounds(Frozen):
    """0.8.0 (TASK-026): the finisher's rounds, their progression from the logs, the deload and
    the start of a new block."""

    start: dict[Level, StrictInt]
    min: StrictInt = Field(ge=1)
    max: StrictInt = Field(ge=1)
    step: StrictInt = Field(ge=0)
    deload_factor: float = Field(gt=0, le=1)
    new_block_delta: StrictInt = Field(le=0)

    @model_validator(mode="after")
    def _order(self) -> "FinisherRounds":
        if not all(self.min <= n <= self.max for n in self.start.values()):
            raise ValueError("finisher.rounds.start must be within min and max")
        return self


class Finisher(Frozen):
    settings: tuple[FinisherSetting, ...]
    default_by_mode: dict[GoalMode, FinisherSetting]
    auto_min_remaining: StrictInt = Field(ge=0)
    duration: Range
    rounds: FinisherRounds | None = None  # 0.8.0; None (older rule sets): as many as fit
    formats: FinisherFormats
    examples: tuple[str, ...] = ()


class FillItem(Frozen):
    """A pattern the time fill may add as a new accessory, with its §5 dosing profile."""

    pattern: Pattern
    dosing: str
    # 0.7.0 (§3.5): may add a second exercise of a pattern the session already has (another
    # exercise; at most 2 of the pattern in the session)
    repeat: bool = False


class TimeFill(Frozen):
    """§4.2 (0.3.1) soft rule: fill short sessions up to `target` × max_session_min. First one
    more set at a time on the items of `set_roles` (in that order, within the §5 ranges); only
    when the session is still below `below` a new accessory from `new_items`, with at least
    `new_item_min_sets` sets (never a one-set extra)."""

    below: float = Field(gt=0, le=1)
    target: float = Field(gt=0, le=1)
    set_roles: tuple[Role, ...] = Field(min_length=1)
    new_items: tuple[FillItem, ...] = ()
    new_item_min_sets: StrictInt = Field(ge=1)
    reason_code: Name
    split_new_items: tuple[FillItem, ...] = ()  # 0.7.0: split sessions only (§3.5)
    split_below: float | None = Field(default=None, gt=0, le=1)  # 0.7.0 (§3.5)

    @model_validator(mode="after")
    def _order(self) -> "TimeFill":
        if self.target < self.below:
            raise ValueError("time_fill.target must be at least time_fill.below")
        if Role.finisher in self.set_roles:
            raise ValueError("time_fill.set_roles: the finisher has rounds, not sets")
        return self


class LongSessions(Frozen):
    """0.7.0 (TASK-022): sessions of at least `min_session_min` minutes use more of their time.
    After the §4.2 fill, while the session is below `target` × its length: rests to the top of
    the dose's range for `rest_roles`, a longer conditioning finisher (up to its maximum), then
    up to `extra_items` accessories over `max_items_per_session` (from `new_items`, then the
    time fill's). Never past a §6 cap or the time budget; never in a lighter week (§9 / a goal's
    ramp) or for `skip_goals` (short by design)."""

    min_session_min: StrictInt = Field(gt=0)
    target: float = Field(gt=0, le=1)
    rest_roles: tuple[Role, ...] = ()
    longer_finisher: bool = True
    extra_items: StrictInt = Field(default=0, ge=0)
    new_items: tuple[FillItem, ...] = ()
    skip_goals: tuple[Name, ...] = ()


class TimeCorrection(Frozen):
    """§4.4 (0.8.0): the user's actual / estimated session time, from the logs."""

    sessions: StrictInt = Field(ge=1)
    min_sessions: StrictInt = Field(ge=1)
    min_sets_logged: float = Field(gt=0, le=1)
    clamp: tuple[float, float]

    @model_validator(mode="after")
    def _order(self) -> "TimeCorrection":
        if not 0 < self.clamp[0] <= 1 <= self.clamp[1]:
            raise ValueError("time_correction.clamp must contain 1")
        if self.min_sessions > self.sessions:
            raise ValueError("time_correction.min_sessions is above sessions")
        return self


class ShortSessions(Frozen):
    """§4 (0.4.0): sessions of at most `max_session_min` minutes use the short template
    variants (templates.yaml) and this warm-up (seconds)."""

    max_session_min: StrictInt = Field(gt=0)
    warmup: StrictInt = Field(gt=0)


class SessionFile(Frozen):
    version: str
    units: SecondsUnits
    blocks: tuple[Block, ...] = Field(min_length=1)
    set_time: SetTime
    budget: Budget
    reduction_order: tuple[ReductionStep, ...] = Field(min_length=1)
    main_min_sets: StrictInt = Field(ge=1)
    max_items_per_session: StrictInt = Field(ge=1)  # 0.3.1: finisher included
    finisher: Finisher
    time_fill: TimeFill
    short_sessions: ShortSessions | None = None
    long_sessions: LongSessions | None = None  # 0.7.0
    time_correction: TimeCorrection | None = None  # 0.8.0

    def is_long(self, max_session_min: int | None) -> bool:
        s = self.long_sessions
        return (
            s is not None and max_session_min is not None and max_session_min >= s.min_session_min
        )

    def item_cap(self, max_session_min: int | None) -> int:
        """Items a session may have: `max_items_per_session`, plus the long sessions' extra."""
        extra = self.long_sessions.extra_items if self.is_long(max_session_min) else 0
        return self.max_items_per_session + extra

    def is_short(self, max_session_min: int | None) -> bool:
        s = self.short_sessions
        return (
            s is not None and max_session_min is not None and max_session_min <= s.max_session_min
        )


# --- dosing.yaml (§5) -------------------------------------------------------


class DoseTempo(Frozen):
    """0.5.0: a tempo note on an item (display): seconds lowering and pause per rep. The §4
    time estimate adds them to every rep."""

    eccentric: StrictInt = Field(ge=0)
    pause: StrictInt = Field(default=0, ge=0)


class Dose(Frozen):
    sets: Range
    reps: Range | None = None
    seconds: Range | None = None
    rir: Range | None = None  # 0.6.0: only the `mobility` profile has none (no RIR)
    rest: Range
    note: str | None = None
    tempo: DoseTempo | None = None  # 0.5.0 (dosing variants, e.g. leg_endurance)

    @model_validator(mode="after")
    def _has_target(self) -> "Dose":
        if self.reps is None and self.seconds is None:
            raise ValueError("a dose needs reps and/or seconds")
        return self


DoseProfile = dict[Literal["all", "beginner", "intermediate"], Dose]


def _level_dose(entry: DoseProfile | None, level: Level) -> Dose | None:
    if entry is None:
        return None
    return entry.get(level.value) or entry.get("all")


class DosingVariant(Frozen):
    """0.5.0 (TASK-019): a goal's (or a preset's) dosing. Its profiles replace the mode's
    profiles of the same name; the others stay. `patterns`: only slots of these patterns use it
    (empty = every slot)."""

    patterns: tuple[Pattern, ...] = ()
    profiles: dict[str, DoseProfile] = Field(min_length=1)
    # strength: a loaded main / secondary whose load fit is below 1 (the weights are light for
    # the rep range) moves to the next harder ladder rung first; without one it gets `light_tempo`
    prefer_harder_when_light: bool = False
    light_tempo: DoseTempo | None = None
    # hypertrophy: the volume bars' target band is the upper half of the §6 target
    volume_target: Literal["upper_half"] | None = None
    note: str = ""

    def lookup(self, profile: str, level: Level, pattern: str | None) -> Dose | None:
        if self.patterns and pattern not in {p.value for p in self.patterns}:
            return None
        return _level_dose(self.profiles.get(profile), level)


class DosingFile(Frozen):
    version: str
    units: SecondsUnits
    general_fitness: dict[str, DoseProfile]
    climbing_complement: dict[str, DoseProfile]
    variants: dict[Name, DosingVariant] = {}  # 0.5.0

    @model_validator(mode="after")
    def _all_is_exclusive(self) -> "DosingFile":
        for mode in GoalMode:
            for name, profile in getattr(self, mode.value).items():
                if "all" in profile and len(profile) > 1:
                    raise ValueError(f"{mode.value}.{name}: use either `all` or per-level keys")
                for dose in profile.values():  # 0.6.0: only mobility has no RIR
                    if dose.rir is None and name != "mobility":
                        raise ValueError(f"{mode.value}.{name}: a dose needs a RIR")
        return self

    def profiles(self, mode: GoalMode) -> dict[str, DoseProfile]:
        return getattr(self, mode.value)

    def lookup(
        self,
        mode: GoalMode,
        profile: str,
        level: Level,
        pattern: str | None = None,
        variants: tuple[str, ...] = (),
    ) -> Dose | None:
        """The dose of a profile; 0.5.0: the first variant (in order) with this profile for the
        slot's pattern wins over the mode's."""
        for name in variants:
            v = self.variants.get(name)
            dose = v.lookup(profile, level, pattern) if v is not None else None
            if dose is not None:
                return dose
        return _level_dose(self.profiles(mode).get(profile), level)


# --- volume.yaml (§6) -------------------------------------------------------


class VolumeCounting(Frozen):
    primary: float = Field(gt=0)
    secondary: float = Field(ge=0)


class VolumeLevel(Frozen):
    minimum: StrictInt = Field(ge=0)
    target: Range
    maximum: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> "VolumeLevel":
        if not (self.minimum <= self.target.min <= self.target.max <= self.maximum):
            raise ValueError(
                f"need minimum <= target <= maximum, got {self.minimum} / "
                f"[{self.target.min}, {self.target.max}] / {self.maximum}"
            )
        return self


class VolumeCap(Frozen):
    muscles: tuple[str, ...] = Field(min_length=1)
    max_sets: StrictInt = Field(ge=0)
    applies: Literal["each"]
    reason_code: str | None = None


class PresetScaling(Frozen):
    factor: float = Field(gt=0, le=1)
    muscles: tuple[str, ...] = Field(min_length=1)


class MinimumScaling(Frozen):
    """0.3.1: factors on the §6 minimum and target band (rounded down)."""

    sessions: dict[StrictInt, float] = {}
    presets: dict[str, PresetScaling] = {}


class VolumeFile(Frozen):
    version: str
    counting: VolumeCounting
    levels: dict[Level, VolumeLevel]
    below_minimum: Literal["warning"]
    minimum_scaling: MinimumScaling = MinimumScaling()
    above_maximum: Literal["error"]
    mode_caps: dict[GoalMode, tuple[VolumeCap, ...]] = {}
    # §6 – never counted against a cap; names are catalogue muscles (checked with the catalogue)
    cap_exempt_muscles: tuple[str, ...]


# --- recovery.yaml (§7) -----------------------------------------------------


class Spacing(Frozen):
    no_consecutive_full_body_days: bool
    max_sessions_per_week: Literal["sessions_per_week"]


class ActivityDays(Frozen):
    fields: tuple[Literal["date", "sport", "intensity"], ...]
    intensity: Range


class ClimbingSuggestion(Frozen):
    sport: str
    min_days: StrictInt = Field(ge=1)
    window_days: StrictInt = Field(ge=1)
    when_mode: GoalMode
    suggest_mode: GoalMode
    automatic_switch: bool


class AvoidSlot(Frozen):
    pattern: Pattern
    role: Role


class ClimbingDay(Frozen):
    sport: str
    days_around: StrictInt = Field(ge=0)
    avoid: AvoidSlot
    alternative_session: str  # templates.yaml session without the avoided slot (§7)
    other_alternatives: tuple[str, ...] = ()  # 0.3.0: when the alternative is already in the week
    actions: tuple[Literal["swap_session_variant", "move_session"], ...]
    reason_code: str | None = None
    grip_heavy: "GripHeavy | None" = None  # 0.3.0


class GripHeavy(Frozen):
    """0.3.0: no exercise with one of these primary muscles the day(s) before climbing.
    0.3.1: and no item of these patterns, whatever its role (the slot uses its fallback pattern
    or is left out)."""

    days_before: StrictInt = Field(ge=1)
    primary_muscles: tuple[str, ...] = Field(min_length=1)
    patterns: tuple[Pattern, ...] = ()


class RunningDay(Frozen):
    """0.3.0: the day(s) before a run, no single-leg main and no plyometric item."""

    sport: str
    days_before: StrictInt = Field(ge=1)
    single_leg_main_patterns: tuple[Pattern, ...]
    plyo_exercises: tuple[str, ...]
    reason_code: str | None = None


class SportDay(Frozen):
    """0.5.0 (TASK-019): the day before an other-sport day of a goal (team or racket sports):
    no plyometric item (running_day `plyo_exercises`; hard: the slot gets another exercise or
    is left out) and, optionally, lower-body mains at the minimum of their set range."""

    sport: Literal["team_sport", "racket_sport"]
    days_before: StrictInt = Field(ge=1)
    no_plyometrics: bool = True
    lower_body_main_sets: Literal["minimum"] | None = None
    reason_code: str | None = None


class SportDayLight(Frozen):
    """0.5.1 (TASK-019b): the session the day before the week's key sport day (the match / the
    long run: the week's last day of that sport) is light on the legs: at most
    `max_lower_items` lower-body items at `lower_sets` sets, no tempo, no plyometric item and
    no item with a primary muscle in `avoid_primary_muscles` (high groin load). The other
    lower-body slots move to the session furthest from the next sport day. The strategy keeps
    gym days off that day when it can (`relaxed_min_rest_days` between gym sessions if that is
    the only way); the user's own days win."""

    sports: tuple[Literal["team_sport", "running"], ...] = Field(min_length=1)
    key_day: Literal["last_in_week"] = "last_in_week"
    days_before: StrictInt = Field(default=1, ge=1)
    max_lower_items: StrictInt = Field(default=1, ge=0)
    lower_sets: StrictInt = Field(default=2, ge=1)
    lower_patterns: tuple[Pattern, ...] = Field(min_length=1)
    no_tempo: bool = True
    no_plyometrics: bool = True
    avoid_primary_muscles: tuple[str, ...] = ()
    relaxed_min_rest_days: StrictInt = Field(default=1, ge=0)
    reason_code: str | None = None

    def applies(self, sport: str | None) -> bool:
        return sport in self.sports


class PainSubstitute(Frozen):
    same_pattern: bool
    joint_stress: Literal["lower"]


class PainFlag(Frozen):
    exclude_days: StrictInt = Field(ge=1)
    substitute: PainSubstitute
    reason_code: str | None = None


class RecoveryFile(Frozen):
    version: str
    spacing: Spacing
    activity_days: ActivityDays
    climbing_suggestion: ClimbingSuggestion
    climbing_day: ClimbingDay
    running_day: RunningDay | None = None  # 0.3.0
    sport_days: tuple[SportDay, ...] = ()  # 0.5.0
    sport_day_light: SportDayLight | None = None  # 0.5.1

    def sport_day(self, sport: str | None) -> SportDay | None:
        return next((d for d in self.sport_days if d.sport == sport), None)

    pain_flag: PainFlag


# --- progression.yaml (§8) --------------------------------------------------


class DoubleProgression(Frozen):
    applies_to: Literal["loaded"]
    start: Literal["bottom_of_range_at_target_rir"]
    add: Literal["reps"]
    increase_when: Literal["all_sets_top_of_range_at_target_rir"]
    load_step: Literal["next_achievable_load"]
    after_increase: Literal["bottom_of_range"]


class PairRule(Frozen):
    same_load_both: bool
    shared_plates: bool


class SingleRule(Frozen):
    whole_inventory: bool
    limit: Literal["max_plates_per_side"] | None = None


class AchievableLoads(Frozen):
    dumbbell: Literal["handle_plus_plates"]
    plates: Literal["symmetric"]
    pair: PairRule
    single: SingleRule
    next_step: Literal["next_achievable_value"]


RungId = Literal["extend_rep_range", "tempo_or_pause", "harder_variant"]


class Tempo(Frozen):
    eccentric: StrictInt = Field(ge=0)
    pause: StrictInt = Field(ge=0)


class RepRangeExtension(Frozen):
    """§8.2: new range = [old_max, max(max_floor, old_max + max_offset)]."""

    new_min: Literal["old_max"]
    max_floor: StrictInt = Field(ge=1)
    max_offset: StrictInt = Field(ge=1)

    def apply(self, old: Range) -> Range:
        """Raises ValueError if the result is not a valid range."""
        return Range(min=old.max, max=max(self.max_floor, old.max + self.max_offset))


class Rung(Frozen):
    id: RungId
    once: bool = False
    example: str | None = None
    extension: RepRangeExtension | None = None
    tempo: Tempo | None = None
    restart: Literal["bottom_of_range"] | None = None

    @model_validator(mode="after")
    def _extension_only_for_extend(self) -> "Rung":
        if (self.id == "extend_rep_range") != (self.extension is not None):
            raise ValueError("extend_rep_range needs `extension`; other rungs must not have one")
        return self


class LoadCapLadder(Frozen):
    applies_when: Literal["top_of_range_at_max_load"]
    rungs: tuple[Rung, ...] = Field(min_length=1)


class BodyweightLadder(Frozen):
    rungs: tuple[RungId, ...] = Field(min_length=1)


class StallTrigger(Frozen):
    no_progress_sessions: StrictInt | None = Field(default=None, ge=1)
    reps_below_range: bool | None = None
    at_rir: StrictInt | None = Field(default=None, ge=0)
    effort_at_least: StrictInt | None = Field(default=None, ge=1, le=10)
    sessions_in_week: StrictInt | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _not_empty(self) -> "StallTrigger":
        if not self.model_dump(exclude_none=True):
            raise ValueError("a trigger needs at least one condition")
        return self


StallAction = Literal[
    "keep_load",
    "reps_plus_one",
    "sets_minus_one",
    "swap_same_pattern_variant",
    "load_minus_one_increment",
    "easier_variant",
    "deload_next_week",
]


class Stall(Frozen):
    id: Name
    trigger: StallTrigger
    actions: tuple[StallAction, ...] = Field(min_length=1)
    choose: Literal["all", "one"]
    applies: Literal["next_session", "next_week"]
    duration_weeks: StrictInt | None = Field(default=None, ge=1)


class ExerciseBlocks(Frozen):
    main_exercise_weeks: Range
    accessories_rotate: Literal["weekly"]


class LadderSkip(Frozen):
    """§8.2 skip rule: skip harder rungs the setup can't do; a jump of more than
    `max_difficulty_jump` first uses the `before_bigger_jump` rungs on the current exercise."""

    skip_unavailable: bool
    max_difficulty_jump: StrictInt = Field(ge=1)
    before_bigger_jump: tuple[RungId, ...] = Field(min_length=1)


class ProgressionFile(Frozen):
    version: str
    double_progression: DoubleProgression
    achievable_loads: AchievableLoads
    load_cap_ladder: LoadCapLadder
    bodyweight: BodyweightLadder
    ladder_skip: LadderSkip
    stalls: tuple[Stall, ...] = Field(min_length=1)
    blocks: ExerciseBlocks


# --- deload.yaml (§9) -------------------------------------------------------


class ScheduledDeload(Frozen):
    every_n_weeks: StrictInt = Field(ge=2)
    reset_gap_days: StrictInt = Field(default=7, ge=1)  # 0.8.1: days without a session
    sets_factor: float = Field(gt=0, le=1)
    same_exercises: bool
    rir: StrictInt = Field(ge=0)
    reason_code: str | None = None


class ReactiveDeload(Frozen):
    trigger: str
    same_as: Literal["scheduled"]
    reason_code: str | None = None


class BreakWeek(Frozen):
    sets_factor: float = Field(gt=0, le=1)
    rir_delta: StrictInt = Field(default=0, ge=0)
    load_increment_delta: StrictInt = Field(default=0, le=0)


class BreakBand(Frozen):
    min_days: StrictInt = Field(ge=0)
    max_days: StrictInt | None = None
    weeks: tuple[BreakWeek, ...] = ()

    @model_validator(mode="after")
    def _ordered(self) -> "BreakBand":
        if self.max_days is not None and self.max_days < self.min_days:
            raise ValueError(f"min_days ({self.min_days}) must be <= max_days ({self.max_days})")
        return self


class ReturnAfterBreak(Frozen):
    reason_code: str | None = None
    bands: tuple[BreakBand, ...] = Field(min_length=1)


class DeloadFile(Frozen):
    version: str
    scheduled: ScheduledDeload
    reactive: ReactiveDeload
    return_after_break: ReturnAfterBreak


# --- selection.yaml (§10) ---------------------------------------------------


class Difficulty(Frozen):
    scale: Range
    cap_by_level: dict[Level, StrictInt]


class JointStress(Frozen):
    scale: Range
    allowed_by_severity: dict[Severity, StrictInt]


class Weights(Frozen):
    load_fit: float = Field(ge=0)
    continuity: float = Field(ge=0)
    variety: float = Field(ge=0)
    preference: float = Field(ge=0)
    time_cost: float = Field(ge=0)

    @model_validator(mode="after")
    def _sum_to_one(self) -> "Weights":
        total = sum(self.model_dump().values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"weights sum to {total:g}, expected 1.0")
        return self


class Scoring(Frozen):
    weights: Weights
    variety_lookback_weeks: StrictInt = Field(ge=0)
    candidates_per_slot: StrictInt = Field(ge=1)
    candidates_when_llm_off: StrictInt = Field(ge=1)
    # 0.4.2: subtracted from the score of an exercise whose direct ladder neighbour (easier /
    # harder) is already in the week (e.g. lateral lunge and goblet lateral lunge); soft
    same_family_penalty: float = Field(default=0.0, ge=0, le=1)
    # 0.5.2 (TASK-020): week N of a block reuses week N-1's exercise in each slot; the variety
    # penalty then counts within the week only. False (older rule sets): as before.
    block_stability: bool = False


class BlockRotation(Frozen):
    """§10.5 (0.8.0): what a new block changes after a block of the same goal."""

    share: float = Field(ge=0, le=1)
    min_slots: StrictInt = Field(ge=0)
    unused_equipment_blocks: StrictInt = Field(ge=1)
    ignore_equipment: tuple[str, ...] = ()
    reason_code: Name
    setup_reason_code: Name


class Substitution(Frozen):
    same_pattern: bool
    max_difficulty_delta: StrictInt = Field(ge=0)
    joint_stress: Literal["not_higher"]
    prefer_explicit_links: bool


class StabilityLevel(Frozen):
    id: Stability
    description: str


class SupportStability(Frozen):
    levels: tuple[StabilityLevel, ...]


SelectionFilter = Literal[
    "equipment_available",
    "difficulty_cap",
    "joint_stress_allowed",
    "pattern_matches_slot",
    "not_pain_flagged",
]


class LoadFit(Frozen):
    """§10.2 load fit (heuristic, see selection.yaml)."""

    loaded_roles: tuple[Role, ...]
    unilateral_factor: float = Field(gt=0)
    min_useful_kg: dict[Pattern, dict[Level, float]]
    bodyweight_target_difficulty: dict[Literal["main", "other"], dict[Level, StrictInt]]
    difficulty_span: StrictInt = Field(ge=1)


class SlotFallbacks(Frozen):
    """§2: pattern -> patterns to try, in order, when the slot can't be filled.

    Patterns are plain names here (not `Pattern`) so that `checks.py` can report unknown
    patterns, cycles and chain ends with a clear message.
    """

    reason_code: str | None = None
    chains: dict[Name, tuple[Name, ...]]

    def chain(self, pattern: str) -> tuple[str, ...]:
        return self.chains.get(pattern, ())


class SelectionFile(Frozen):
    version: str
    filters: tuple[SelectionFilter, ...] = Field(min_length=1)
    difficulty: Difficulty
    joint_stress: JointStress
    pain_flag_days: StrictInt = Field(ge=1)
    scoring: Scoring
    load_fit: LoadFit
    substitution: Substitution
    support_stability: SupportStability
    slot_fallbacks: SlotFallbacks
    block_rotation: BlockRotation | None = None  # 0.8.0


# --- reason_codes.yaml (§11) ------------------------------------------------


class ReasonCode(Frozen):
    code: Name
    key: str = Field(min_length=1)
    meaning: str = Field(min_length=1)
    params: tuple[str, ...] = ()
    sentence: str = Field(min_length=1)

    @model_validator(mode="after")
    def _placeholders_match(self) -> "ReasonCode":
        used = {f for _, f, _, _ in string.Formatter().parse(self.sentence) if f}
        if used != set(self.params):
            raise ValueError(
                f"sentence placeholders {sorted(used)} do not match params {sorted(self.params)}"
            )
        return self


class ReasonCodesFile(Frozen):
    version: str
    codes: tuple[ReasonCode, ...] = Field(min_length=1)

    def get(self, code: str) -> ReasonCode | None:
        return next((c for c in self.codes if c.code == code), None)


# --- emphasis.yaml (§17, 0.3.0) ---------------------------------------------


class Match(Frozen):
    """Conditions an exercise must all meet (empty = any)."""

    patterns: tuple[Pattern, ...] = ()
    unilateral: bool | None = None
    ids: tuple[str, ...] = ()
    muscles: tuple[str, ...] = ()  # primary or secondary

    def matches(self, ex: Any) -> bool:
        if self.patterns and ex.pattern not in {p.value for p in self.patterns}:
            return False
        if self.unilateral is not None and bool(ex.unilateral) != self.unilateral:
            return False
        if self.ids and ex.id not in self.ids:
            return False
        if self.muscles:
            mine = set(ex.muscles.primary) | set(ex.muscles.secondary)
            if not mine & set(self.muscles):
                return False
        return True


class TakeSet(Frozen):
    role: Literal["main", "secondary", "accessory"]
    patterns: tuple[Pattern, ...] = Field(min_length=1)


class AddSlot(Frozen):
    patterns: tuple[Pattern, ...] = Field(min_length=1)
    role: Literal["secondary", "accessory"]
    dosing: str
    # 0.4.1: an every-session add takes the patterns in turn across the week's sessions
    # (front / side core alternating) instead of the first one the session lacks
    alternate: bool = False
    # 0.4.2: a weekly add goes to the last template (`last`) or to the template with the
    # fewest slots (`fewest_items`, the session with the most time left; ties: the last one)
    session: Literal["last", "fewest_items"] = "last"
    # 0.5.2: the add goes to a session with an item of this role and pattern, which gives up a
    # set for it (within its set range; reason `goal_item_room`)
    take_set_from: TakeSet | None = None


Fix = Literal["restrict", "add"]


class MainSessions(Frozen):
    id: Name
    pattern: Pattern
    min: StrictInt | Literal["all"]
    swap_from: tuple[Pattern, ...] = ()
    promote: bool = False


class Requirement(Frozen):
    id: Name
    match: Match
    min: StrictInt = Field(default=1, ge=1)
    role: Literal["any", "main"] = "any"
    fix: tuple[Fix, ...] = ()
    add: AddSlot | None = None
    distinct_consecutive: bool = False
    # 0.4.1 (goal rules). Weekly: `restrict` looks in slots of these patterns instead of the
    # match's (a hanging core item can be the grip item); the `add` slot is then only filled
    # when the week has no matching item yet. Every session: a slot of these patterns (of the
    # add role) is turned into the add pattern and restricted, before a slot is added
    restrict_patterns: tuple[Pattern, ...] = ()
    # 0.5.0: a nice-to-have ("when time allows"): its slots are not protected from the item
    # cap or the time budget, and an unmet minimum gives no warning
    optional: bool = False
    # 0.5.0: a weekly add of a plyometric item goes only to a session that is not the day
    # before an other-sport day (recovery.yaml sport_days `no_plyometrics`)
    not_before_sport: bool = False
    # 0.5.1: every session – session i restricts its slot to `rotate[i % n]` instead of the
    # match (arms_and_delts: biceps, side delts, triceps in turn)
    rotate: tuple[Match, ...] = ()

    @model_validator(mode="after")
    def _add_needs_slot(self) -> "Requirement":
        if "add" in self.fix and self.add is None:
            raise ValueError("fix `add` needs an `add` slot")
        return self


class Balance(Frozen):
    id: Name
    by: Literal["patterns", "muscles"]
    numerator: tuple[str, ...] = Field(min_length=1)
    denominator: tuple[str, ...] = Field(min_length=1)
    min: float = Field(gt=0)
    roles: tuple[Literal["main", "secondary", "accessory"], ...] = ()  # 0.4.0: empty = all
    # 0.5.1: while it fails, the high week adds sets only on the numerator side
    high_week_favoured_only: bool = False


class MaxMainSessions(Frozen):
    """0.5.0: at most `max` sessions with a main of `pattern`; the later ones become
    `swap_to` mains (e.g. racket sports: one overhead-press main a week)."""

    id: Name
    pattern: Pattern
    max: StrictInt = Field(ge=0)
    swap_to: Pattern


class PresetSlotChange(Frozen):
    """0.3.1: a template slot's pattern changed by a preset (e.g. posterior_chain: C4 → hinge)."""

    slot: str
    replace_pattern: Pattern


class Preset(Frozen):
    conflicts: tuple[str, ...] = ()
    slot_changes: tuple[PresetSlotChange, ...] = ()
    bonus: Match | None = None
    main_sessions: tuple[MainSessions, ...] = ()
    max_main_sessions: tuple[MaxMainSessions, ...] = ()  # 0.5.0
    every_session: tuple[Requirement, ...] = ()
    weekly: tuple[Requirement, ...] = ()
    balance: tuple[Balance, ...] = ()
    finisher: Literal["always", "off"] | None = None
    max_plyo_items: StrictInt | None = Field(default=None, ge=0)
    upper_body_sets: Literal["minimum"] | None = None
    # 0.5.0: those upper-body items are held there (reason maintenance_sets: no time fill or
    # high-week set), like legs at maintenance
    hold_upper_body: bool = False
    # 0.5.1: held upper-body mains at this many sets (below the range's minimum: maintenance
    # for real; reason maintenance_sets counts as a set trim), e.g. 2
    upper_main_sets: StrictInt | None = Field(default=None, ge=1)
    # 0.5.2: core accessories (core_ext / core_rot) at least this many sets (team sports at 2
    # sessions: abs and obliques reach their minimum)
    core_sets: StrictInt | None = Field(default=None, ge=1, le=5)
    # 0.5.1: an isolation item of one of these muscles is skipped (its slot takes another
    # muscle of the rotation) when the week's other items already reach the middle of the §6
    # band for it (triceps from pressing)
    isolation_volume_cap: tuple[str, ...] = ()
    # 0.5.1: a goal rule that applies only from this many sessions a week / minutes a session
    # (Build muscle's chest volume: 3 × 60; shorter weeks keep their core work)
    min_sessions: StrictInt | None = Field(default=None, ge=1)
    min_session_min: StrictInt | None = Field(default=None, ge=1)
    levels: tuple[Level, ...] = ()  # 0.5.1: a goal rule for these levels only (empty: all)
    # 0.5.0: the preset's dosing variant (dosing.yaml `variants`), e.g. leg_endurance
    dosing_variant: Name | None = None
    # 0.4.1: lower-body secondaries at the minimum of their set range (legs at maintenance)
    lower_body_secondary_sets: Literal["minimum"] | None = None
    # 0.4.2: §6 minimum warnings of these muscles are kept but marked suppressed (lighter on
    # purpose, e.g. legs at maintenance)
    quiet_volume_muscles: tuple[str, ...] = ()
    protect: tuple[Pattern, ...] = ()
    # 0.4.1: a goal rule (goals.yaml `rules`, `two_session_rules`), never a user focus: it is
    # not counted in `max_presets`, not offered as an extra focus and not shown as a focus;
    # the slots it adds are kept by the item cap and the time budget (they replace a
    # lower-value accessory)
    internal: bool = False


class WeekLevel(Frozen):
    sets_factor: float | None = Field(default=None, gt=0, le=1)
    extra_sets: StrictInt | None = Field(default=None, ge=1)
    reason_code: str | None = None
    # 0.4.1 (`high`): the roles that get `extra_sets`, in this order, and how many sets over
    # the §5 range each role may go (mains: only when time and caps allow, like every role)
    roles: tuple[Literal["main", "secondary", "accessory"], ...] = ()
    above_range: dict[Literal["main", "secondary", "accessory"], StrictInt] = {}


class WeekFocusRule(Frozen):
    """0.3.1: the block week's focus preset adds sets, up to `above_range` over §5."""

    extra_sets: StrictInt = Field(ge=1)
    above_range: StrictInt = Field(ge=0)
    reason_code: Name


class Compatibility(Frozen):
    """0.3.1: a strategy part that can't work in a situation is dropped (with a note) when the
    strategy is resolved, or a preset balance is not applied. `mode` / `presets` say when."""

    id: Name
    mode: GoalMode | None = None
    presets: tuple[str, ...] = ()  # all of them in the strategy
    drop_presets: tuple[str, ...] = ()
    drop_required: tuple[Pattern, ...] = ()
    skip_balances: tuple[str, ...] = ()  # balance ids of `presets`

    def applies(self, mode: GoalMode, emphasis) -> bool:
        return (self.mode is None or self.mode == mode) and all(p in emphasis for p in self.presets)


class EmphasisFile(Frozen):
    version: str
    max_presets: StrictInt = Field(ge=0)
    reason_code: Name
    bonus_weight: float = Field(ge=0, le=1)
    prefer_weight: float = Field(ge=0, le=1)
    prefer_max_load_fit_gap: float = Field(ge=0, le=1)
    # 0.3.1: a preferred exercise on a ladder → the rung to start on without logs: the hardest
    # rung up to the preferred one with at most this difficulty (the target is noted)
    ladder_start_difficulty: dict[Level, StrictInt] = {}
    ladder_reason_code: Name | None = None
    trim_reason_code: Name = "emphasis_trim"  # 0.4.0: a main one set below its range
    week_levels: dict[Literal["low", "normal", "high"], WeekLevel]
    week_focus: WeekFocusRule | None = None
    presets: dict[Name, Preset] = Field(min_length=1)
    compatibility: tuple[Compatibility, ...] = ()


# --- goals.yaml (§18, 0.4.0) -------------------------------------------------


class Favoured(Frozen):
    id: Name
    level: Literal["strong", "normal"] = "normal"
    ladder: bool = False  # planned on the user's rung of its ladder
    gate: bool = False  # the id (and harder) only once §8 progression reaches it


class Excluded(Frozen):
    ids: tuple[Name, ...] = ()
    groups: tuple[Name, ...] = ()


class Limit(Frozen):
    group: Name | None = None
    ids: tuple[Name, ...] = ()
    max_per_week: StrictInt = Field(ge=0)

    @model_validator(mode="after")
    def _names_something(self) -> "Limit":
        if (self.group is None) == (not self.ids):
            raise ValueError("a limit names a group or ids (one of them)")
        return self


class OtherSport(Frozen):
    # 0.5.0: team_sport, racket_sport (recovery.yaml sport_days)
    type: Literal["none", "climbing", "running", "team_sport", "racket_sport"] = "none"
    ask_days: bool = False
    required: bool = False


class GoalWeek(Frozen):
    volume_level: Literal["low", "normal", "high"] = "normal"
    preset: str | None = None
    sets_factor: float | None = Field(default=None, gt=0, le=1)
    rir_delta: StrictInt | None = Field(default=None, ge=0)
    finisher: Literal["auto", "never", "always"] | None = None


class GoalFillItem(Frozen):
    """0.5.0: an extra time-fill item of a goal (tried before session.yaml's), e.g. a wrist
    curl "when time allows"; `ids`: only these exercises (none fits: no item)."""

    pattern: Pattern
    dosing: str
    ids: tuple[Name, ...] = ()


class Goal(Frozen):
    id: Name
    label_key: str
    description_key: str
    model_hint: str = ""  # English, for the goal suggestion prompt only (never shown)
    group: Literal["general", "sport", "skill"]
    mode: GoalMode
    presets: tuple[str, ...] = ()
    required_patterns: tuple[Pattern, ...] = ()
    required_every_session: tuple[Pattern, ...] = ()
    favoured: tuple[Favoured, ...] = ()
    excluded: Excluded = Excluded()
    limited: tuple[Limit, ...] = ()
    difficulty_offset: StrictInt = Field(default=0, ge=-2, le=0)
    finisher: Literal["auto", "never", "always"] = "auto"
    # 0.4.2: exercises the finisher slot uses first (in order, intervals), e.g. hangs and
    # core holds for climbing instead of plyometrics; empty: the conditioning pattern
    finishers: tuple[Name, ...] = ()
    other_sport: OtherSport = OtherSport()
    block: tuple[GoalWeek, ...] = Field(min_length=4, max_length=4)
    ramp: bool = False
    # 0.4.1: internal presets (goal rules) always applied, and those for 2 sessions a week
    # (None: the file's `two_session_rules`)
    rules: tuple[str, ...] = ()
    two_session_rules: tuple[str, ...] | None = None
    # 0.5.0 (TASK-019): the goal's dosing (dosing.yaml `variants`; None: the mode's §5 dosing)
    dosing_variant: Name | None = None
    # 0.5.0: extra time-fill items, tried before session.yaml's (§4.2)
    fill_items: tuple[GoalFillItem, ...] = ()
    # 0.5.0: frames the goal can't plan (the sweep's known exceptions): the form prevents them
    min_session_min: StrictInt | None = None
    # 0.7.1 (TASK-022b): a longer minimum at this many sessions a week (4: 45 for get_stronger)
    min_session_min_by_sessions: dict[StrictInt, StrictInt] = {}
    # 0.7.0 (TASK-022): at most this many sessions a week (None: the rules' maximum)
    max_sessions: StrictInt | None = Field(default=None, ge=1)
    # 0.5.1: §6 minimum warnings of these muscles are kept but marked suppressed (trained less
    # on purpose by this goal; added to its presets' lists)
    quiet_volume_muscles: tuple[str, ...] = ()


class GoalsFile(Frozen):
    version: str
    default_goal: Name
    from_goal_mode: dict[GoalMode, Name]
    favour_weights: dict[Literal["strong", "normal"], float]
    reason_code: Name
    ramp_reason_code: Name
    groups: dict[Name, tuple[Name, ...]] = {}
    two_session_rules: tuple[str, ...] = ()  # 0.4.1: every goal at 2 sessions (core)
    goals: tuple[Goal, ...] = Field(min_length=1)

    def get(self, goal_id: str | None) -> Goal | None:
        return next((g for g in self.goals if g.id == goal_id), None)

    def group_ids(self, names) -> set[str]:
        return {i for n in names for i in self.groups.get(n, ())}


# --- mobility.yaml (0.6.0, §19) -------------------------------------------------


class MobilitySafety(Frozen):
    key: str = Field(min_length=1)
    sentence: str = Field(min_length=1)


class MobilityAreas(Frozen):
    always: tuple[Name, ...] = Field(min_length=1)
    optional: tuple[Name, ...] = ()
    later: tuple[Name, ...] = ()
    labels: dict[Name, str] = {}  # 0.6.1: readable names for reason sentences

    def all(self) -> tuple[str, ...]:
        return (*self.always, *self.optional, *self.later)


class MobilityShortPart(Frozen):
    """0.6.1: the short part when the full one can't fit."""

    duration: Range
    items: Range


class MobilityPart(Frozen):
    """The mobility part at the end of a training session (replaces the cool-down)."""

    duration: Range
    items: Range
    kind: Literal["hold", "dynamic"]
    first_areas: tuple[Name, ...] = Field(min_length=1)
    favour: dict[Name, tuple[Pattern, ...]] = {}
    trim_order: tuple[Literal["finisher", "accessory", "shorten"], ...]
    # 0.7.1 (TASK-022b): never drop an accessory below this many exercises (None: no floor)
    min_exercises_kept: StrictInt | None = Field(default=None, ge=1)
    reason_code: Name
    trim_reason_code: Name
    short: MobilityShortPart | None = None  # 0.6.1


class MobilityRestDay(Frozen):
    lengths: tuple[StrictInt, ...] = Field(min_length=1)
    default_length: StrictInt
    max_sessions: StrictInt = Field(ge=0, le=7)
    items: Range
    openers: Range
    templates: dict[Annotated[str, Field(pattern=r"^M[0-9]$")], tuple[Name, ...]] = Field(
        min_length=1
    )
    fit_tolerance_sec: StrictInt = Field(ge=0)
    not_before_sport_day: bool = True
    reason_code: Name

    @model_validator(mode="after")
    def _default_in_lengths(self) -> "MobilityRestDay":
        if self.default_length not in self.lengths:
            raise ValueError("default_length must be one of lengths")
        return self


class MobilityProgression(Frozen):
    every_weeks: StrictInt = Field(ge=1)
    hold_step_small: StrictInt = Field(ge=1)
    hold_step_large: StrictInt = Field(ge=1)
    hold_step_below: StrictInt = Field(ge=0)
    max_hold: StrictInt = Field(ge=1)
    reps_step: StrictInt = Field(ge=1)
    max_reps: StrictInt = Field(ge=1)
    reason_code: Name


class MobilityChecks(Frozen):
    every_weeks: StrictInt = Field(ge=1)
    toe_touch_cm: Range
    deep_squat_s: Range
    overhead_reach: tuple[str, ...] = Field(min_length=2)


class MobilityFile(Frozen):
    version: str
    units: SecondsUnits
    safety: MobilitySafety
    areas: MobilityAreas
    transition_sec: StrictInt = Field(ge=0)
    session_part: MobilityPart
    rest_day: MobilityRestDay
    progression: MobilityProgression
    hold_caps: dict[Name, StrictInt] = {}
    grip_items: tuple[Name, ...] = ()
    checks: MobilityChecks


# --- RuleSet ----------------------------------------------------------------


class RuleSet(Frozen):
    """All rule files of one version, cross-checked. Plans store version + content_hash."""

    version: str
    content_hash: str
    files: tuple[str, ...]
    rule_set: RuleSetFile
    patterns: PatternsFile
    templates: TemplatesFile
    session: SessionFile
    dosing: DosingFile
    volume: VolumeFile
    recovery: RecoveryFile
    progression: ProgressionFile
    deload: DeloadFile
    selection: SelectionFile
    reason_codes: ReasonCodesFile
    emphasis: EmphasisFile
    goals: GoalsFile
    mobility: MobilityFile  # 0.6.0 (§19)
