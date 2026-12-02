"""Progression from set logs (rules §8.1–§8.4): what the next plan prescribes for an exercise.

Pure: the planner passes the exercise, its dose, its completed logs (newest first), the
achievable loads and a function returning the next possible harder variant (§8.2 skip rule).

- §8.1 double progression: every prescribed set at the top of the range with RIR ≥ the target's
  lower bound → the next achievable load, back to the bottom of the range; otherwise the same
  load and one more rep than the best set, capped at the top.
- §8.2 / §8.3 load cap (or no load at all): top of the range at the maximum load → extend the
  rep range → add a tempo → the harder variant (skip rule; otherwise stay on rungs 1–2).
- §8.4: reps below the range at RIR 0 → one load step down; no progress three sessions in a row
  → one set less for a week (two in a row: keep the load, +1 rep, which is the default).
- §9: a deload week keeps the load; the first week back after a long break is one step lighter.
- Seconds-measured exercises and the finisher are not progressed here (their dose stays).
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from app.exercises.models import Exercise
from app.planner.base import ExerciseLog
from app.plans.schema import Progression, Reason, WeekModifier
from app.rules.models import Range, RuleSet
from app.validator.rules_math import LOADED, extended_range, tempo_seconds

STALL_SETS_AFTER = 3  # progression.yaml stalls no_progress_3 (read from the rules when present)


@dataclass
class Prescription:
    exercise: Exercise
    reps: Range | None  # None = keep the dose range
    load_kg: float | None
    progression: Progression | None
    sets_delta: int = 0
    reasons: list[Reason] = field(default_factory=list)


def _stall_threshold(rules: RuleSet) -> int:
    for stall in rules.progression.stalls:
        if "sets_minus_one" in [a.value if hasattr(a, "value") else a for a in stall.actions]:
            if stall.trigger.no_progress_sessions:
                return stall.trigger.no_progress_sessions
    return STALL_SETS_AFTER


def _work(log: ExerciseLog):
    return [s for s in log.sets if s.reps is not None]


def _used_load(log: ExerciseLog) -> float | None:
    loads = [s.load_kg for s in _work(log) if s.load_kg is not None]
    return min(loads) if loads else None


def _score(log: ExerciseLog) -> tuple[float, int, int]:
    """For "progress": rung, then load, then total reps."""
    rung = (
        log.prescribed.progression.rung if log.prescribed and log.prescribed.progression else "base"
    )
    rank = {"base": 0, "extended": 1, "tempo": 2}[rung]
    return (rank, _used_load(log) or 0.0, sum(s.reps or 0 for s in _work(log)))


def stall_sessions(logs: tuple[ExerciseLog, ...]) -> int:
    """Sessions in a row (newest first) that did not improve on the session before."""
    n = 0
    for newer, older in zip(logs, logs[1:], strict=False):
        if _score(newer) > _score(older):
            break
        n += 1
    return n


def _snap_down(loads: list[float], value: float | None) -> float | None:
    """The achievable load at or below `value` (loads may have changed since the session)."""
    if value is None or not loads:
        return None
    lower = [x for x in loads if x <= value + 1e-9]
    return max(lower) if lower else min(loads)


def _step(loads: list[float], value: float | None, steps: int) -> float | None:
    if value is None or not loads or steps == 0:
        return value
    ordered = sorted(loads)
    i = ordered.index(value) if value in ordered else 0
    return ordered[max(0, min(len(ordered) - 1, i + steps))]


def prescribe(
    ex: Exercise,
    dose_reps: Range | None,
    logs: tuple[ExerciseLog, ...],
    loads: list[float] | None,
    rules: RuleSet,
    modifier: WeekModifier | None,
    harder: Callable[[Exercise], Exercise | None],
    load_steps_delta: int = 0,
) -> Prescription:
    """The §8 prescription for `ex` from its logs. No logs (or seconds) → the dose as is."""
    base = Prescription(exercise=ex, reps=None, load_kg=None, progression=None)
    if not logs or dose_reps is None or ex.measure == "seconds":
        return base
    last = logs[0]
    work = _work(last)
    if not work:
        return base
    p = last.prescribed
    state = (p.progression if p and p.progression else None) or Progression()
    rung = state.rung
    current = extended_range(rules, dose_reps) if rung in ("extended", "tempo") else dose_reps
    last_min = p.reps_min if p and p.reps_min is not None else current.min
    last_max = p.reps_max if p and p.reps_max is not None else current.max
    rir_floor = p.rir_min if p and p.rir_min is not None else None
    prescribed_sets = p.sets if p else len(work)
    loaded = ex.load in LOADED and bool(loads)
    loads = sorted(loads or [])
    used = _snap_down(loads, _used_load(last)) if loaded else None
    best = max(s.reps or 0 for s in work)
    top = len(work) >= prescribed_sets and all(
        (s.reps or 0) >= last_max and (rir_floor is None or s.rir is None or s.rir >= rir_floor)
        for s in work[:prescribed_sets]
    )
    missed = any((s.reps or 0) < last_min and s.rir == 0 for s in work)
    tempo = tempo_seconds(rules)

    def state_for(r: str, target: int | None, stall: int = 0) -> Progression:
        return Progression(
            rung=r,
            target_reps=target,
            tempo_eccentric_s=tempo[0] if r == "tempo" else None,
            tempo_pause_s=tempo[1] if r == "tempo" else None,
            stall_sessions=stall,
        )

    def out(load, r, reps_range, target, reasons, sets_delta=0, stall=0) -> Prescription:
        load = _step(loads, load, load_steps_delta) if loaded else None
        return Prescription(
            exercise=ex,
            reps=reps_range,
            load_kg=load,
            progression=state_for(r, target, stall),
            sets_delta=sets_delta,
            reasons=reasons,
        )

    # §9 deload week: same exercise, same load, no progression step.
    if modifier is not None and modifier.kind == "deload_week":
        return out(used, rung, current, None, [])

    if top:
        nxt = next((x for x in loads if x > (used or 0) + 1e-9), None) if loaded else None
        if loaded and used is None:
            nxt = None  # logged without a load: start again from the chips
        if nxt is not None:
            return out(nxt, rung, current, current.min, [Reason(code="progression_load_up")])
        # §8.2 / §8.3: top of the range at the maximum load (or without a load): next rung
        extended = extended_range(rules, dose_reps)
        if rung == "base":
            return out(used, "extended", extended, extended.min,
                       [Reason(code="progression_range_extended")])  # fmt: skip
        if rung == "extended":
            return out(used, "tempo", extended, extended.min, [Reason(code="progression_tempo")])
        variant = harder(ex)
        if variant is not None:
            # A new exercise: no logs on it yet, so no load; restart at the range bottom.
            return Prescription(
                exercise=variant,
                reps=None,
                load_kg=None,
                progression=Progression(target_reps=dose_reps.min),
                reasons=[Reason(code="progression_ladder")],
            )
        # Skip rule: no possible harder rung within the difficulty jump → stay on the tempo rung.
        return out(used, "tempo", extended, extended.max, [])

    if missed and loaded and used is not None:
        lower = next((x for x in reversed(loads) if x < used - 1e-9), None)
        if lower is not None:
            return out(lower, rung, current, current.min, [Reason(code="load_down")])
    stall = stall_sessions(logs)
    target = min(max(best + 1, current.min), current.max)
    if stall >= _stall_threshold(rules):
        # §8.4: no progress three sessions in a row → one set less for one week
        return out(used, rung, current, target, [Reason(code="stall_sets_reduced")],
                   sets_delta=-1, stall=0)  # fmt: skip
    return out(used, rung, current, target, [Reason(code="progression_reps")], stall=stall)
