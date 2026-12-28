"""Mobility add-on (rules 0.6.0, TASK-021, spec §19, `mobility.yaml`).

Mobility works with any goal and is low intensity: it never counts toward the §6 volume caps,
the §9 break rule or deloads. Two parts, both built from the catalogue's `mobility` pattern:

- **the mobility part** at the end of every training session (when on): 3–4 holds, 5–8 min,
  replacing the 3-min cool-down. At least one hamstring or lower-back item; the others favour
  the areas the session trained. Over `max_session_min`: drop the finisher, then the
  lowest-value accessory, then shorten the part to its 5-min minimum. Mains and the goal's
  required items are never cut.
- **rest-day mobility sessions** (M1 / M2 alternating) on non-training days: 1–2 dynamic
  openers, then holds; 5–7 items fitted to the chosen length (10 / 15 min, ±1 min).

Block stability: a block week keeps last week's mobility exercise in each slot (like
accessories); it changes only for a reason (ladder, the user's swap, not eligible).
Progression (no loads): holds +5–10 s every 2 weeks up to 60 s, then the next harder rung;
dynamic items +2 reps up to 12. A deload week keeps last week's mobility unchanged.

Everything here works on plan data (`PlanDraft` and its `inputs`), so "Add mobility to this
week" can build rest-day sessions for a stored plan without re-planning its strength sessions.
"""

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import product
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from app.exercises.models import Catalogue, Exercise
from app.plans.schema import (
    WEEKDAYS,
    Candidate,
    PlanDraft,
    PlanItem,
    PlanSession,
    Progression,
    Reason,
    RemovedSlot,
    Weekday,
)
from app.rules.models import Dose, RuleSet
from app.validator.rules_math import (
    RuleContext,
    budget_seconds,
    dose_for,
    exclusion,
    fixed_blocks,
    item_seconds,
    session_seconds,
    shown_minutes,
)

PATTERN = "mobility"
ROLE = "mobility"
BLOCK = "mobility"
PROFILE = "mobility"
Area = Literal["hamstrings", "lower_back", "hips", "thoracic_shoulders", "ankles"]
AREA_ORDER: tuple[str, ...] = ("hamstrings", "lower_back", "hips", "thoracic_shoulders", "ankles")
DEFAULT_AREAS: tuple[str, ...] = ("hamstrings", "lower_back", "hips", "thoracic_shoulders")
ALWAYS: tuple[str, ...] = ("hamstrings", "lower_back")
FIRST_ORDER = 100  # rest-day sessions' `order` starts here (training sessions: 1..3)


# --- settings ---------------------------------------------------------------------------------


class MobilitySettings(BaseModel):
    """The user's mobility settings (Profile → Mobility, the Plan sheet's Advanced section; the
    strategy and the block keep a copy). `rest_days`: None = automatic (up to 3 non-training
    days, not the day before a match); [] = no rest-day sessions."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    areas: list[Area] = list(DEFAULT_AREAS)  # type: ignore[arg-type]
    in_sessions: bool = True
    rest_days: list[Weekday] | None = None
    rest_min: Literal[10, 15] = 15

    @model_validator(mode="after")
    def _always_areas(self) -> "MobilitySettings":
        """Hamstrings and lower back are always on; areas in a fixed order, no duplicates."""
        chosen = set(self.areas) | set(ALWAYS)
        self.areas = [a for a in AREA_ORDER if a in chosen]  # type: ignore[misc]
        if self.rest_days is not None:
            days = set(self.rest_days)
            self.rest_days = [d for d in WEEKDAYS if d in days]
        return self


def settings_of(strategy) -> MobilitySettings | None:
    """The strategy's mobility settings when mobility is on (None: off or not set)."""
    if strategy is None:
        return None
    raw = strategy.get("mobility") if isinstance(strategy, dict) else strategy.mobility
    if raw is None:
        return None
    m = raw if isinstance(raw, MobilitySettings) else MobilitySettings.model_validate(raw)
    return m if m.enabled else None


# --- choosing exercises -----------------------------------------------------------------------


@dataclass
class Selector:
    """Chooses and doses mobility items for one week (plan data only)."""

    rules: RuleSet
    catalogue: Catalogue
    rctx: RuleContext
    settings: MobilitySettings
    avoid: set[str] = field(default_factory=set)  # disliked, avoided, excluded
    liked: set[str] = field(default_factory=set)
    # last week's mobility items: slot -> item (block stability) and exercise -> item (progress)
    prev_slots: dict[str, PlanItem] = field(default_factory=dict)
    prev_by_ex: dict[str, PlanItem] = field(default_factory=dict)
    keep_slots: bool = False  # a block week 2+: keep last week's exercise per slot
    deload: bool = False  # a deload week: last week's mobility unchanged
    grip_days: set[date] = field(default_factory=set)  # climbing / sport days (grip items)
    week_used: Counter = field(default_factory=Counter)  # ladder family -> uses this week
    notes: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.cfg = self.rules.mobility
        self.dose: Dose = dose_for(self.rctx, PROFILE, PATTERN)  # type: ignore[assignment]
        if self.dose is None:
            raise ValueError("dosing.yaml has no `mobility` profile")
        self.pool = sorted(
            (
                e
                for e in self.catalogue.exercises
                if e.pattern == PATTERN
                and e.mobility is not None
                and e.id not in self.avoid
                and exclusion(e, PATTERN, self.rctx, self.dose) is None
            ),
            key=lambda e: e.id,
        )
        self.by_id = {e.id: e for e in self.pool}

    # ladder family: the easiest rung of the exercise's ladder
    def family(self, ex: Exercise) -> str:
        seen, cur = {ex.id}, ex
        while cur.easier and cur.easier not in seen:
            nxt = self.catalogue.get(cur.easier)
            if nxt is None:
                break
            seen.add(nxt.id)
            cur = nxt
        return cur.id

    def _entry(self, ex: Exercise) -> bool:
        """A first-time choice starts on the easiest rung the user can do (or a rung the
        progression already reached)."""
        if ex.id in self.prev_by_ex:
            return True
        easier = self.by_id.get(ex.easier) if ex.easier else None
        return easier is None

    def eligible(self, ex: Exercise, kind: str, day: date | None) -> bool:
        if ex.id not in self.by_id or ex.mobility is None or ex.mobility.kind != kind:
            return False
        if ex.id in self.cfg.grip_items and day is not None:
            if day in self.grip_days or day + timedelta(days=1) in self.grip_days:
                return False  # grip: never on or the day before a climbing / sport day
        return True

    def choose(
        self, slot_id: str, area: str, kind: str, used: set[str], day: date | None
    ) -> tuple[Exercise, list[Reason]] | None:
        """The slot's exercise: last week's in a block week (when still eligible), else the
        best entry exercise for the area."""
        prev = self.prev_slots.get(slot_id)
        reasons: list[Reason] = []
        self._ranked = []
        if self.keep_slots and prev is not None:
            ex = self.catalogue.get(prev.exercise_id)
            if ex is not None and self.eligible(ex, kind, day) and self.family(ex) not in used:
                swapped = [r for r in prev.reasons if r.code == "user_swap"]
                return ex, swapped
            reasons.append(Reason(code="not_eligible"))
        options = [
            e
            for e in self.pool
            if self.eligible(e, kind, day)
            and area in e.mobility.areas  # type: ignore[union-attr]
            and self._entry(e)
            and self.family(e) not in used
        ]
        if not options:
            return None

        def rank(e: Exercise) -> tuple:
            return (
                e.mobility.areas.index(area),  # type: ignore[union-attr]
                self.week_used[self.family(e)],
                e.id not in self.liked,
                e.difficulty,
                e.id,
            )

        ranked = sorted(options, key=rank)
        self._ranked = [e.id for e in ranked[: self.rules.selection.scoring.candidates_per_slot]]
        return ranked[0], reasons

    # --- dose and progression -------------------------------------------------------------

    def _start(self, ex: Exercise) -> int:
        if ex.measure == "seconds":
            start = self.dose.seconds.min  # type: ignore[union-attr]
            return min(start, self.cfg.hold_caps.get(ex.id, start))
        return self.dose.reps.min  # type: ignore[union-attr]

    def _limit(self, ex: Exercise) -> int:
        p = self.cfg.progression
        if ex.measure == "seconds":
            return min(p.max_hold, self.cfg.hold_caps.get(ex.id, p.max_hold))
        return p.max_reps

    def progress(
        self, ex: Exercise, kind: str, day: date | None
    ) -> tuple[Exercise, int, int, list[Reason]]:
        """(exercise, hold seconds or reps, weeks at it, reasons) from last week's item of this
        exercise: a step every `every_weeks` weeks; past the limit, the next harder rung."""
        p = self.cfg.progression
        prev = self.prev_by_ex.get(ex.id)
        if prev is None:
            return ex, self._start(ex), 1, []
        value = (prev.seconds_min if ex.measure == "seconds" else prev.reps_min) or self._start(ex)
        weeks = (prev.progression.weeks_at if prev.progression else None) or 1
        if self.deload:
            return ex, value, weeks, []  # recovery week: unchanged
        if weeks < p.every_weeks:
            return ex, value, weeks + 1, []
        limit = self._limit(ex)
        if value < limit:
            if ex.measure == "seconds":
                step = p.hold_step_large if value < p.hold_step_below else p.hold_step_small
            else:
                step = p.reps_step
            return ex, min(limit, value + step), 1, [Reason(code=p.reason_code)]
        harder = self.catalogue.get(ex.harder) if ex.harder else None
        if harder is not None and self.eligible(harder, kind, day):
            return harder, self._start(harder), 1, [Reason(code="ladder_up"),
                                                    Reason(code=p.reason_code)]  # fmt: skip
        return ex, value, weeks + 1, []  # top of the ladder: stays

    def item(
        self,
        slot_id: str,
        order: int,
        ex: Exercise,
        value: int,
        weeks: int,
        rounds: int,
        reasons: list[Reason],
    ) -> PlanItem:
        hold = ex.measure == "seconds"
        return PlanItem(
            block=BLOCK,  # type: ignore[arg-type]
            order=order,
            slot_id=slot_id,
            slot_pattern=PATTERN,
            pattern=PATTERN,
            role=ROLE,
            dosing_profile=PROFILE,
            exercise_id=ex.id,
            sets=rounds,
            reps_min=None if hold else value,
            reps_max=None if hold else value,
            seconds_min=value if hold else None,  # the progression's hold
            seconds_max=value if hold else None,  # the planned hold (>= it when a day is filled)
            rest_sec=self.cfg.transition_sec,
            progression=Progression(weeks_at=weeks),
            reasons=reasons,
        )

    def pick_item(
        self,
        slot_id: str,
        order: int,
        area: str,
        kind: str,
        used: set[str],
        day: date | None,
        base_reasons: list[Reason],
    ) -> PlanItem | None:
        chosen = self.choose(slot_id, area, kind, used, day)
        if chosen is None:
            return None
        ex, why = chosen
        ex, value, weeks, steps = self.progress(ex, kind, day)
        used.add(self.family(ex))
        self.week_used[self.family(ex)] += 1
        reasons = [*base_reasons, Reason(code="mobility_area", params={"area": area}), *why,
                   *steps]  # fmt: skip
        it = self.item(slot_id, order, ex, value, weeks, 1, _dedupe(reasons))
        # the swap sheet's options: the slot's best choices (no score parts for mobility)
        ids = [ex.id, *(i for i in self._ranked if i != ex.id)][:4]
        n = len(ids)
        return it.model_copy(update={"candidates": [
            Candidate(exercise_id=i, score=round(1 - k / (n + 1), 2)) for k, i in enumerate(ids)
        ]})  # fmt: skip

    def seconds(self, items: Iterable[PlanItem]) -> int:
        return sum(item_seconds(i, self.catalogue.get(i.exercise_id), self.rules) for i in items)


def _dedupe(reasons: list[Reason]) -> list[Reason]:
    seen: set[tuple] = set()
    out = []
    for r in reasons:
        key = (r.code, tuple(sorted(r.params.items())))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


# --- the mobility part (§19.2) ----------------------------------------------------------------


def _session_areas(session: PlanSession, sel: Selector, k: int) -> list[str]:
    """The part's areas, in item order: one of the first areas (hamstrings / lower back), then
    the user's areas the session trained most, rotating by session."""
    cfg = sel.cfg.session_part
    chosen = list(sel.settings.areas)
    patterns = Counter(
        it.pattern for it in session.items if it.role in ("main", "secondary", "accessory")
    )

    def score(area: str) -> int:
        return sum(patterns[p.value] for p in cfg.favour.get(area, ()))

    pool = tuple(a for a in cfg.first_areas if a in chosen)
    first = min(pool, key=lambda a: (-score(a), (pool.index(a) + k) % len(pool)))
    rest = sorted(
        (a for a in chosen if a != first),
        key=lambda a: (-score(a), (chosen.index(a) + k) % len(chosen)),
    )
    return [first, *rest]


def _fit_rounds(
    sel: Selector, items: list[PlanItem], low: int, high: int, prefer_long: bool
) -> list[PlanItem] | None:
    """Rounds (1–2) per item so the total is within [low, high]; the longest (or, to shorten,
    the shortest) such total. None when no combination fits."""
    best: tuple[int, list[PlanItem]] | None = None
    max_rounds = sel.dose.sets.max
    for rounds in product(range(sel.dose.sets.min, max_rounds + 1), repeat=len(items)):
        trial = [it.model_copy(update={"sets": r}) for it, r in zip(items, rounds, strict=True)]
        total = sel.seconds(trial)
        if not low <= total <= high:
            continue
        key = total if prefer_long else -total
        if best is None or key > best[0]:
            best = (key, trial)
    return best[1] if best else None


def session_part(
    sel: Selector, session: PlanSession, k: int, n_items: int, start_order: int
) -> list[PlanItem]:
    """The part's holds (one round each), chosen for this session."""
    cfg = sel.cfg.session_part
    areas = _session_areas(session, sel, k)
    used: set[str] = set(sel.cfg.grip_items)  # a cool-down part: no grip items (hangs)
    out: list[PlanItem] = []
    j = 0
    while len(out) < n_items and j < 3 * len(areas):
        area = areas[j % len(areas)]
        j += 1
        slot = f"mob{len(out) + 1}_{session.template}"[:16]
        it = sel.pick_item(slot, start_order + len(out), area, cfg.kind, used, session.date,
                           [Reason(code=cfg.reason_code)])  # fmt: skip
        if it is not None:
            out.append(it)
    return out


@dataclass
class PartResult:
    draft: PlanDraft
    actions: list[str]
    minutes_before: list[float]
    minutes_after: list[float]


@dataclass
class _Fitter:
    """One session's mobility part, fitted to its time (§19.2): the full part when it fits;
    else the finisher, the lowest-value accessory, a shorter part, then more accessories one at a
    time with the shorter part. A removal is kept only when the plan stays valid."""

    sel: Selector
    draft: PlanDraft
    si: int
    part: list[PlanItem]
    removable: Callable[[PlanDraft, int, PlanItem], bool]
    valid: Callable[[PlanDraft], bool]
    max_session_min: int
    cooldown: int
    time_factor: float | None = None  # 0.8.0 (§4.4)

    def fit(self, base: PlanSession, removed: list[RemovedSlot], shorten: bool):
        cfg = self.sel.cfg.session_part
        low, high = cfg.duration.min, cfg.duration.max
        used = session_seconds(base.items, self.sel.catalogue, self.sel.rules, self.max_session_min)
        budget = budget_seconds(self.max_session_min, self.time_factor)
        room = budget - (used - self.cooldown)
        if shorten:
            options = [_fit_rounds(self.sel, items, low, min(high, room), prefer_long=True)
                       for items in (self.part, self.part[: cfg.items.min])]  # fmt: skip
        else:
            full = _fit_rounds(self.sel, self.part, low, high, prefer_long=True)
            options = [full if full is not None and self.sel.seconds(full) <= room else None]
        for fit in options:
            if fit is not None and self.valid(
                _replace(self.draft, self.si, _with(base, fit, removed))
            ):
                return fit
        return None

    def drop(self, base: PlanSession, removed: list[RemovedSlot], step: str):
        """The lowest-value item of this kind whose removal keeps the plan valid; 0.7.1: an
        accessory only while the session keeps `min_exercises_kept` exercises."""
        floor = self.sel.cfg.session_part.min_exercises_kept
        if step == "accessory" and floor is not None and _exercises(base) <= floor:
            return None
        for victim in _victims(base, self.draft, self.si, step, self.removable):
            rs = RemovedSlot(slot_id=victim.slot_id, pattern=victim.slot_pattern,
                             reason="mobility_room")  # fmt: skip
            b = base.model_copy(update={"items": [i for i in base.items if i is not victim]})
            if self.valid(_replace(self.draft, self.si, _with(b, [], [*removed, rs]))):
                return victim, b, rs
        return None

    def run(self):
        base: PlanSession = self.draft.sessions[self.si]
        removed: list[RemovedSlot] = []
        done: list[str] = []
        shorten = False
        chosen = self.fit(base, removed, shorten)
        for step in (*self.sel.cfg.session_part.trim_order, *(["accessory"] * 4)):
            if chosen is not None:
                break
            if step == "shorten":
                shorten = True
            else:
                got = self.drop(base, removed, step)
                if got is None:
                    continue
                victim, base, rs = got
                removed = [*removed, rs]
                done.append(f"{step} {victim.exercise_id}")
            chosen = self.fit(base, removed, shorten)
        return chosen, base, removed, done, shorten


def add_session_parts(
    draft: PlanDraft,
    sel: Selector,
    removable: Callable[[PlanDraft, int, PlanItem], bool],
    valid: Callable[[PlanDraft], bool],
    max_session_min: int,
    time_factor: float | None = None,
) -> PartResult:
    """Every training session ends with the mobility part (§19.2), fitted to the session's
    time (`_Fitter`). Mains and the goal's required items are never `removable`."""
    cfg = sel.cfg.session_part
    cooldown = fixed_blocks(sel.rules, max_session_min).get("cooldown", 0)
    actions: list[str] = []
    before = [s.estimated_min for s in draft.sessions]
    for si in range(len(draft.sessions)):
        s = draft.sessions[si]
        start = max((it.order for it in s.items), default=0) + 1
        part = session_part(sel, s, si, cfg.items.max, start)
        if len(part) < cfg.items.min:
            actions.append(f"{s.template}{s.order}: no mobility part (too few eligible items)")
            continue
        fitted = _Fitter(sel, draft, si, part, removable, valid, max_session_min, cooldown,
                         time_factor)  # fmt: skip
        chosen, base, removed, done, shorten = fitted.run()
        if chosen is None:  # 0.6.1: a short part on the untouched session, nothing dropped
            chosen = _short_part(sel, draft, si, part, valid, max_session_min, cooldown,
                                 time_factor)  # fmt: skip
            base, removed, done, shorten = s, [], ["short part"], True
        if chosen is None:
            actions.append(f"{s.template}{s.order}: no room for the mobility part")
            continue
        new = _with(base, chosen, removed)
        seconds = session_seconds(new.items, sel.catalogue, sel.rules, max_session_min)
        minutes = shown_minutes(seconds, time_factor)
        draft = _replace(draft, si, new.model_copy(update={"estimated_min": minutes}))
        what = ", ".join(done) if done else "nothing dropped"
        actions.append(
            f"{s.template}{s.order}: {len(chosen)} items, {sel.seconds(chosen) / 60:.1f} min "
            f"({what}{', shortened' if shorten else ''})"
        )
    after = [s.estimated_min for s in draft.sessions]
    return PartResult(draft, actions, before, after)


def _short_part(
    sel: Selector,
    draft: PlanDraft,
    si: int,
    part: list[PlanItem],
    valid: Callable[[PlanDraft], bool],
    max_session_min: int,
    cooldown: int,
    time_factor: float | None = None,
) -> list[PlanItem] | None:
    """0.6.1: when the full part can't fit, 2–3 holds of one round each (2–4 min) within the
    session's time; it replaces the cool-down too, so a 3-min part costs no time."""
    short = sel.cfg.session_part.short
    if short is None:
        return None
    s = draft.sessions[si]
    used = session_seconds(s.items, sel.catalogue, sel.rules, max_session_min)
    room = budget_seconds(max_session_min, time_factor) - (used - cooldown)
    first = set(sel.cfg.session_part.first_areas)
    for n in range(short.items.max, short.items.min - 1, -1):
        items = [it.model_copy(update={"sets": 1}) for it in part[:n]]
        if len(items) < n or not any(first & _areas(sel, it) for it in items):
            continue
        total = sel.seconds(items)
        if not short.duration.min <= total <= min(short.duration.max, room):
            continue
        if valid(_replace(draft, si, _with(s, items, []))):
            return items
    return None


def _areas(sel: Selector, it: PlanItem) -> set[str]:
    ex = sel.catalogue.get(it.exercise_id)
    return set(ex.mobility.areas) if ex is not None and ex.mobility is not None else set()


def _with(base: PlanSession, items: list[PlanItem], removed: list[RemovedSlot]) -> PlanSession:
    return base.model_copy(
        update={"items": [*base.items, *items], "removed": [*base.removed, *removed]}
    )


def _replace(draft: PlanDraft, si: int, session: PlanSession) -> PlanDraft:
    sessions = list(draft.sessions)
    sessions[si] = session
    return draft.model_copy(update={"sessions": sessions})


def _exercises(session: PlanSession) -> int:
    """The session's exercises: mains and accessories, the finisher and mobility not counted."""
    return sum(
        1 for i in session.items if i.block in ("main", "accessory") and i.role != "finisher"
    )


def _victims(
    base: PlanSession,
    draft: PlanDraft,
    si: int,
    step: str,
    removable: Callable[[PlanDraft, int, PlanItem], bool],
) -> list[PlanItem]:
    """The items `step` may take out, lowest value first: the finisher; or the accessories,
    time-fill extras first, then from the last one back."""
    if step == "finisher":
        return [i for i in base.items if i.role == "finisher" and removable(draft, si, i)]
    accessories = [i for i in base.items if i.role == "accessory" and removable(draft, si, i)]
    filled = [i for i in accessories if any(r.code == "time_fill" for r in i.reasons)]
    rest = [i for i in accessories if i not in filled]
    return [*reversed(filled), *reversed(rest)]


def rest_days(
    settings: MobilitySettings,
    rules: RuleSet,
    week_start: date,
    training: set[date],
    sport_days: set[date],
    match_days: set[date],
    first_day: date | None = None,
) -> list[date]:
    """The week's rest-day mobility dates: the chosen weekdays, or up to `max_sessions`
    non-training days (the day after a training day first, other-sport days last, never the day
    before a match). Training days are never rest days; nothing before `first_day`."""
    cfg = rules.mobility.rest_day
    week = [week_start + timedelta(days=i) for i in range(7)]
    lo = first_day or week_start
    free = [d for d in week if d not in training and d >= lo]
    if settings.rest_days is not None:
        chosen = {WEEKDAYS.index(w) for w in settings.rest_days}
        return [d for d in free if d.weekday() in chosen]
    if cfg.not_before_sport_day:
        free = [d for d in free if d + timedelta(days=1) not in match_days]

    def pref(d: date) -> tuple:
        return (d in sport_days, d - timedelta(days=1) not in training, d)

    return sorted(sorted(free, key=pref)[: cfg.max_sessions])


def template_areas(sel: Selector, name: str) -> list[str]:
    """The template's areas the user chose; the other chosen areas fill it up to three
    (ankles, when chosen, join M2)."""
    cfg = sel.cfg.rest_day
    chosen = sel.settings.areas
    areas = [a for a in cfg.templates[name] if a in chosen]
    if "ankles" in chosen and name == sorted(cfg.templates)[-1]:
        areas.append("ankles")
    for a in chosen:
        if len(areas) >= 3:
            break
        if a not in areas and a != "ankles":
            areas.append(a)
    return areas


def rest_day_session(
    sel: Selector, name: str, day: date, order: int, length_min: int
) -> PlanSession | None:
    """One rest-day session: 1–2 dynamic openers, then holds over the template's areas; 5–7
    items fitted to `length_min` (±`fit_tolerance_sec`)."""
    cfg = sel.cfg.rest_day
    areas = template_areas(sel, name)
    target = length_min * 60
    n_open = cfg.openers.max if length_min >= max(cfg.lengths) else cfg.openers.min
    used: set[str] = set()
    base = [Reason(code=cfg.reason_code)]
    openers: list[PlanItem] = []
    for j in range(len(areas)):
        if len(openers) >= n_open:
            break
        it = sel.pick_item(f"{name}_{len(openers) + 1}", len(openers) + 1, areas[j], "dynamic",
                           used, day, base)  # fmt: skip
        if it is not None:
            openers.append(it)
    holds: list[PlanItem] = []
    j = 0
    while len(openers) + len(holds) < cfg.items.max and j < 4 * len(areas):
        area = areas[j % len(areas)]
        j += 1
        k = len(openers) + len(holds) + 1
        it = sel.pick_item(f"{name}_{k}", k, area, "hold", used, day, base)
        if it is not None:
            holds.append(it)
    if len(openers) + len(holds) < cfg.items.min:
        return None
    items = _fit_day(sel, openers, holds, target, cfg.fit_tolerance_sec)
    items = [it.model_copy(update={"order": k + 1}) for k, it in enumerate(items)]
    seconds = sel.seconds(items)
    return PlanSession(
        order=order,
        date=day,
        weekday=WEEKDAYS[day.weekday()],
        template=name,
        estimated_min=round(seconds / 60, 1),
        items=items,
        length_min=length_min,
    )


def _fit_day(
    sel: Selector, openers: list[PlanItem], holds: list[PlanItem], target: int, tol: int
) -> list[PlanItem]:
    """5–7 items and 1–2 rounds each, closest to the target; then, if still short (or long),
    the holds' planned seconds are evened out (never below the progression's hold or last
    week's planned hold of the same item, never above `max_hold`)."""
    cfg = sel.cfg.rest_day
    p = sel.cfg.progression

    def cap(it: PlanItem) -> int:
        return min(p.max_hold, sel.cfg.hold_caps.get(it.exercise_id, p.max_hold))

    def floor(it: PlanItem) -> int:
        """A planned hold never goes down from one week to the next (the fill used to absorb
        the progression); a deload week keeps last week's hold too."""
        low = it.seconds_min or 0
        prev = sel.prev_slots.get(it.slot_id)
        if prev is not None and prev.exercise_id == it.exercise_id and prev.seconds_max:
            low = max(low, prev.seconds_max)
        return min(low, cap(it))

    holds = [it.model_copy(update={"seconds_max": floor(it)}) if it.seconds_max else it
             for it in holds]  # fmt: skip
    best: tuple[tuple, list[PlanItem]] | None = None
    r_min, r_max = sel.dose.sets.min, sel.dose.sets.max
    for n_holds in range(max(1, cfg.items.min - len(openers)), len(holds) + 1):
        chosen = [*openers, *holds[:n_holds]]
        if not cfg.items.min <= len(chosen) <= cfg.items.max:
            continue
        for rounds in product(range(r_min, r_max + 1), repeat=len(chosen)):
            trial = [
                it.model_copy(update={"sets": r}) for it, r in zip(chosen, rounds, strict=True)
            ]
            gap = abs(sel.seconds(trial) - target)
            # closest; then more items (variety); then fewer rounds on the openers
            key = (gap, -len(trial), sum(rounds[: len(openers)]))
            if best is None or key < best[0]:
                best = (key, trial)
    assert best is not None
    items = best[1]
    for _ in range(40):
        diff = target - sel.seconds(items)
        if abs(diff) <= tol // 2:
            break
        step = 5 if diff > 0 else -5
        changed = False
        for k, it in enumerate(items):
            if it.seconds_max is None:
                continue
            new = it.seconds_max + step
            if new < floor(it) or new > cap(it) or sel.catalogue.get(it.exercise_id) is None:
                continue
            items[k] = it.model_copy(update={"seconds_max": new})
            changed = True
            if abs(target - sel.seconds(items)) <= tol // 2:
                break
        if not changed:
            break
    return items


def rest_day_sessions(
    sel: Selector,
    week_start: date,
    training: set[date],
    sport_days: set[date],
    match_days: set[date],
    first_day: date | None = None,
    skip: set[date] | None = None,
) -> list[PlanSession]:
    days = rest_days(sel.settings, sel.rules, week_start, training, sport_days, match_days,
                     first_day)  # fmt: skip
    names = sorted(sel.cfg.rest_day.templates)
    out = []
    for i, day in enumerate(days):
        if skip and day in skip:
            continue
        s = rest_day_session(sel, names[i % len(names)], day, FIRST_ORDER + i,
                             sel.settings.rest_min)  # fmt: skip
        if s is not None:
            out.append(s)
    return out


# --- history ----------------------------------------------------------------------------------


def mobility_items(draft: PlanDraft) -> list[PlanItem]:
    """Every mobility item of a plan (the session parts and the rest-day sessions)."""
    return [
        it
        for s in (*draft.sessions, *draft.mobility_sessions)
        for it in s.items
        if it.block == BLOCK
    ]


def previous_state(items: Iterable[PlanItem]) -> tuple[dict[str, PlanItem], dict[str, PlanItem]]:
    """slot -> item and exercise -> item (the furthest along) of last week's mobility."""
    slots: dict[str, PlanItem] = {}
    by_ex: dict[str, PlanItem] = {}
    for it in items:
        if any(r.code == "user_swap" for r in it.reasons) or it.slot_id not in slots:
            slots[it.slot_id] = it
        cur = by_ex.get(it.exercise_id)
        if cur is None or (it.seconds_min or it.reps_min or 0) > (
            cur.seconds_min or cur.reps_min or 0
        ):
            by_ex[it.exercise_id] = it
    return slots, by_ex


def selector_for(
    draft: PlanDraft,
    rules: RuleSet,
    catalogue: Catalogue,
    settings: MobilitySettings,
    prev_items: Iterable[PlanItem] = (),
    keep_slots: bool = False,
    deload: bool = False,
) -> Selector:
    """A selector for a plan's week, from the plan's own inputs (setup, level, limitations,
    pain flags, likes / dislikes, the strategy's avoided and excluded exercises)."""
    from app.validator.checks import context_for  # the validator imports this module

    inputs = draft.inputs
    st = inputs.strategy or {}
    avoid = set(st.get("avoid_exercises", [])) | set(st.get("excluded_exercises", []))
    avoid |= {k for k, v in inputs.prefs.items() if v == "dislike"}
    slots, by_ex = previous_state(prev_items)
    return Selector(
        rules=rules,
        catalogue=catalogue,
        rctx=context_for(draft, rules, catalogue),
        settings=settings,
        avoid=avoid,
        liked={k for k, v in inputs.prefs.items() if v == "like"},
        prev_slots=slots,
        prev_by_ex=by_ex,
        keep_slots=keep_slots,
        deload=deload,
        # climbing / sport days, and training days with a hang (the passive hang rests the grip)
        grip_days=set(inputs.climbing_days)
        | set(inputs.sport_days)
        | {
            s.date
            for s in draft.sessions
            if any("hang" in i.exercise_id and i.block != BLOCK for i in s.items)
        },
    )


def week_days(draft: PlanDraft, ctx=None) -> tuple[set[date], set[date], set[date]]:
    """(training days, other-sport days, match days) of a plan's week."""
    inputs = draft.inputs
    training = {s.date for s in draft.sessions}
    sport = set(inputs.climbing_days) | set(inputs.sport_days) | set(inputs.running_days)
    return training, sport, set(inputs.sport_days)
