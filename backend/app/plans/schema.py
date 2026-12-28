"""The plan data model shared by planners, the validator and storage (architecture §2–§3).

A plan is plain data: any planner (RulePlanner now, LLMPlanner later) produces it, the validator
checks it, and the API stores and serves it. Nothing here depends on how it was made.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.exercises.models import Load
from app.rules.models import Stability

Block = Literal["main", "accessory", "finisher", "mobility"]  # 0.6.0: mobility (§19)
Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAYS: tuple[Weekday, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Reason(Model):
    """A reason code (rules §11) with its parameters, e.g. joint_friendly {joint: knee}."""

    code: str
    params: dict[str, str] = {}


class Candidate(Model):
    """One of the top candidates of a slot, with the weighted score and its parts (0..1)."""

    exercise_id: str
    score: float
    parts: dict[str, float] = {}


class LoadHint(Model):
    """No load is prescribed without set logs: the achievable loads for the load type, and the
    instruction to pick the heaviest one that leaves the target RIR at the top of the range."""

    load_type: Load
    loads_kg: list[float]


class Progression(Model):
    """§8 progression state of an item, read back from the logs by the next plan.

    `rung` is the load-cap ladder position on the current exercise (§8.2 / §8.3): the base rep
    range, the extended range (`extend_rep_range`), or the extended range with a tempo
    (`tempo_or_pause`). The next rung after `tempo` is the harder variant (a new exercise).
    """

    rung: Literal["base", "extended", "tempo"] = "base"
    target_reps: int | None = None  # "aim for N" (from the last session; None = range bottom)
    tempo_eccentric_s: int | None = None  # tempo rung: seconds down
    tempo_pause_s: int | None = None  # tempo rung: pause at the bottom
    stall_sessions: int = 0  # sessions in a row without progress (§8.4)
    # 0.6.0 (§19.4): mobility items – weeks at the current hold / reps (a step every 2 weeks);
    # left out of the JSON when None (strength items, older plans)
    weeks_at: int | None = Field(default=None, exclude_if=lambda v: v is None)


class ItemTempo(Model):
    """0.5.0: a tempo note of the dosing (display; the §4 estimate counts it per rep)."""

    eccentric: int = Field(ge=0)  # seconds lowering
    pause: int = Field(default=0, ge=0)  # seconds pause at the bottom


class PlanItem(Model):
    block: Block
    order: int
    slot_id: str
    slot_pattern: str  # the template slot's pattern
    pattern: str  # the exercise's pattern (differs after a fallback)
    role: str
    dosing_profile: str | None  # None for the finisher
    exercise_id: str
    sets: int = Field(ge=1)
    reps_min: int | None = None
    reps_max: int | None = None
    seconds_min: int | None = None  # seconds-measured exercises; finisher work interval
    seconds_max: int | None = None
    rir_min: int | None = None
    rir_max: int | None = None
    rest_sec: int = Field(ge=0)
    load_kg: float | None = None  # prescribed from the logs (progression, §8); None = pick
    load_hint: LoadHint | None = None
    progression: Progression | None = None  # §8 state; None = first time (no logs)
    # 0.5.0: the dosing's tempo note (leg_endurance, strength with light weights); left out of
    # the JSON when None (older plans and snapshots unchanged)
    tempo: ItemTempo | None = Field(default=None, exclude_if=lambda v: v is None)
    reasons: list[Reason] = []
    candidates: list[Candidate] = []


class RemovedSlot(Model):
    """A template slot without an item, and why (validator check 2)."""

    slot_id: str
    pattern: str
    # emphasis_balance (TASK-012): a strategist plan dropped a secondary / accessory item to keep
    # a preset's balance (e.g. pull >= 1.3 x push); climbing_recovery (0.3.1): a strategist
    # plan left a vertical pull out the day before climbing (no fallback pattern fitted)
    reason: Literal[
        "time_budget_trim",
        "finisher_off",
        "finisher_no_time",
        "no_candidate",
        "emphasis_balance",
        "climbing_recovery",
        "volume_limit",  # 0.4.0: the §6 cap dropped an accessory (no one-set extras)
        "item_cap",  # 0.3.1: over max_items_per_session (preset slots)
        "goal_rule_met",  # 0.4.1: a goal rule's backup slot; another item already meets it
        "mobility_room",  # 0.6.0: left out so the mobility part fits the session (§19.2)
        "deload_same",  # 0.8.0: a slot last week didn't have; a deload adds no exercise (§9)
    ]


class PlanSession(Model):
    order: int
    date: date
    weekday: Weekday
    template: str  # A / B; 0.6.0: M1 / M2 for rest-day mobility sessions
    estimated_min: float
    items: list[PlanItem]
    removed: list[RemovedSlot] = []
    # 0.6.0: a rest-day mobility session's chosen length (10 / 15 min); left out otherwise
    length_min: int | None = Field(default=None, exclude_if=lambda v: v is None)


class WeekModifier(Model):
    """§9: return after a break or deload. `sets_factor` scales the §5 set ranges."""

    kind: Literal["return_from_break", "deload_week", "light_week", "goal_ramp"]  # light: block
    # outline; goal_ramp (0.4.0): a ramp goal's easier week (replaces the break rule)
    reason_code: str
    sets_factor: float = Field(gt=0, le=1)
    rir_delta: int = 0  # return from break: RIR + delta
    rir_fixed: int | None = None  # deload: fixed RIR
    break_band: int | None = None  # index in deload.yaml return_after_break.bands
    break_week: int | None = None  # week index within that band


class VolumeLine(Model):
    sets: float
    minimum: int
    target_min: int
    target_max: int
    maximum: int  # level maximum or a lower mode cap


class PlanWarning(Model):
    code: str
    params: dict[str, str] = {}
    # 0.4.1: not shown to the user (a lighter week: break, ramp, deload, block `low`); kept
    # for the goal tester and the rules check. Left out of the JSON when false (old plans and
    # snapshots unchanged)
    suppressed: bool = Field(default=False, exclude_if=lambda v: not v)


class Capabilities(Model):
    """Snapshot of the setup capabilities the plan was made for (profiles.setups)."""

    equipment: list[str]
    support: Stability | None
    dumbbell_pair: list[float] = []
    dumbbell_single: list[float] = []
    kettlebell: list[float] = []
    barbell: list[float] = []


class PlanInputs(Model):
    """Everything the plan was generated from, so it can be re-validated later."""

    goal_mode: str
    level: str
    sessions_per_week: int
    max_session_min: int
    finisher: str
    days: list[Weekday]
    layout_week: int  # 0 or 1 (weekly_layouts.weeks index)
    days_since_last_session: int | None
    limitations: dict[str, str] = {}  # joint -> mild / severe
    prefs: dict[str, str] = {}
    pain_flagged: list[str] = []  # exercises pain-flagged in the 7 days before the week (§7)
    climbing_days: list[date] = []  # logged / planned climbing days around the week (§7)
    setup_id: int | None = None
    capabilities: Capabilities
    # strategist mode (TASK-012)
    strategy: dict | None = None  # PlanStrategy snapshot (the validator rebuilds the layout)
    running_days: list[date] = []  # from the strategy (§17 running day)
    week_focus: dict | None = None  # block outline week: volume_level, deload, preset
    test_skip_break: bool = False  # admin test toggle: §9 break rule skipped, never activated
    # TASK-016 (§9): what the break rule was decided from: {"source": logs | entered |
    # previous_plan | unknown, "days": n | null}. Left out when not recorded (old plans)
    break_source: dict | None = Field(default=None, exclude_if=lambda v: v is None)
    # 0.5.0: other-sport days of a team / racket goal around the week (recovery.yaml
    # sport_days); left out when empty
    sport_days: list[date] = Field(default=[], exclude_if=lambda v: not v)
    # 0.8.0 (§4.4): the user's actual / estimated session time the plan was made with; left out
    # when there was none (older plans, too few logged sessions)
    time_factor: float | None = Field(default=None, gt=0, exclude_if=lambda v: v is None)


class PlanDraft(Model):
    week_start: date
    planner: str
    rules_version: str
    rules_hash: str
    catalogue_hash: str
    inputs: PlanInputs
    modifier: WeekModifier | None = None
    sessions: list[PlanSession]
    volume: dict[str, VolumeLine] = {}
    warnings: list[PlanWarning] = []
    # 0.6.0 (§19.3): rest-day mobility sessions (not training sessions: no volume, spacing,
    # break rule or deload); left out of the JSON when empty
    mobility_sessions: list[PlanSession] = Field(default=[], exclude_if=lambda v: not v)
