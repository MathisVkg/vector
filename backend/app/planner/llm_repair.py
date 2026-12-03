"""Deterministic repair of a model's week (TASK-011 Part D step 4).

When violations remain after the model's repair rounds, the app fixes what it can without the
model, in this order: finishers, unknown / ineligible exercises (→ the RulePlanner's top
candidate for the same pattern and role), doses (clamped to the §5 ranges), repeats, linked
variants and the per-pattern cap (0.2.1), items per session, main items, the climbing push /
pull balance (0.2.1), weekly coverage, volume caps (§6 `volume_limit`) and the time budget (§4
reduction order). Every change is recorded. The validator runs afterwards; if the plan still
fails, the RulePlanner plans the week instead.

When an item must be added, the repair prefers an exercise not used yet this week, a session
whose title / focus doesn't contradict the pattern (no push work added to "Pull strength" when
another session fits), and never a linked variant of an item already in that session.

`fill_time` (0.2.1 `time_fill`, soft) adds work to sessions far below the time the user gave.
"""

import math
import re
from dataclasses import dataclass, field

from app.exercises.models import Exercise
from app.planner.base import PlanContext
from app.planner.llm_convert import base_reasons, finisher_item, refresh_estimates
from app.planner.rule_planner import _Pick, _Run
from app.plans.schema import Candidate, LoadHint, PlanDraft, PlanItem, Reason
from app.rules.models import GoalMode, Pattern, Role, Slot
from app.validator.rules_math import (
    achievable_loads,
    dose_for,
    exclusion,
    linked,
    push_pull_sets,
    rir_range,
    session_seconds,
    sets_range,
    trims_of,
    volume_maximum,
    weekly_volume,
)

STRUCTURAL = {"main": "main", "secondary": "secondary"}  # other model roles are accessories
RANK = {"accessory": 0, "secondary": 1, "main": 2}
FILL = ["core_ext", "core_rot", "shoulder", "lunge", "squat", "hinge",
        "h_pull", "v_pull", "h_push", "v_push"]  # fmt: skip

# Title / focus words that contradict a pattern: don't add the pattern to such a session when
# another one fits (TASK-011b, the owner's "Pull strength" session that got two push-ups).
CONTRADICTS = {
    "h_push": {"pull", "lower", "leg", "legs"},
    "v_push": {"pull", "lower", "leg", "legs"},
    "h_pull": {"push", "lower", "leg", "legs"},
    "v_pull": {"push", "lower", "leg", "legs"},
    "squat": {"upper", "push", "pull"},
    "lunge": {"upper", "push", "pull"},
    "hinge": {"upper", "push", "pull"},
}


def _words(text: str | None) -> set[str]:
    return set(re.findall(r"[a-z]+", (text or "").lower()))


def model_role_for_pattern(pattern: str) -> str:
    if pattern.startswith("core"):
        return "core"
    return "shoulder" if pattern == "shoulder" else "accessory"


@dataclass
class Repair:
    ctx: PlanContext
    run: _Run
    titles: dict[int, str] = field(default_factory=dict)  # session index -> "title focus"
    actions: list[str] = field(default_factory=list)

    @property
    def rctx(self):
        return self.run.rctx

    @property
    def s(self):
        return self.ctx.rules.structure.llm_structure

    # --- candidates (the RulePlanner's ranking) ----------------------------------------------

    def model_role_of(self, it: PlanItem) -> str:
        for name, mapping in self.s.roles.items():
            if (
                mapping.role.value == it.role
                and self.s.dosing_for(self.rctx.goal_mode, name, it.pattern) == it.dosing_profile
            ):
                return name
        return {"main": "main", "secondary": "secondary"}.get(it.role, "accessory")

    def ranked(self, pattern: str, model_role: str, exclude: set[str]) -> list[Exercise]:
        """Eligible exercises of a pattern for a model role, best first (RulePlanner scoring)."""
        mapping = self.s.roles[model_role]
        profile = self.s.dosing_for(self.rctx.goal_mode, model_role, pattern)
        dose = dose_for(self.rctx, profile) if profile else None
        try:
            slot = Slot(id="R1", pattern=Pattern(pattern), role=Role(mapping.role.value),
                        dosing=profile)  # fmt: skip
        except ValueError:
            return []
        pick = _Pick(template="R", slot=slot, slot_index=0)
        history = self.run._history("R1")
        out = []
        for ex in self.ctx.catalogue.exercises:
            if ex.id in exclude or ex.pattern != pattern or ex.id in self.run.avoid:
                continue  # strategist: avoided exercises are never added (TASK-012)
            if exclusion(ex, pattern, self.rctx, dose) is not None:
                continue
            if self.ctx.prefs.get(ex.id) == "dislike":
                continue
            _parts, score = self.run._score(pick, ex, history)
            out.append((score, ex))
        out.sort(key=lambda t: (-t[0], t[1].id))
        return [ex for _, ex in out]

    def candidates_for(self, it: PlanItem) -> list[Candidate]:
        """Top three for the swap sheet: the chosen exercise first."""
        if it.role == "finisher":
            return []
        role = self.model_role_of(it)
        ranked = self.ranked(it.pattern, role, set())
        ids = [it.exercise_id, *[e.id for e in ranked if e.id != it.exercise_id]][:3]
        return [Candidate(exercise_id=i, score=0.0) for i in ids]

    # --- building items ------------------------------------------------------------------------

    def new_item(self, ex: Exercise, model_role: str, like: PlanItem | None, order: int,
                 slot_id: str) -> PlanItem:  # fmt: skip
        mapping = self.s.roles[model_role]
        profile = self.s.dosing_for(self.rctx.goal_mode, model_role, ex.pattern)
        loads = achievable_loads(self.ctx.capabilities, ex.load)
        item = PlanItem(
            block="main" if mapping.role.value in ("main", "secondary") else "accessory",
            order=order,
            slot_id=slot_id,
            slot_pattern=ex.pattern,
            pattern=ex.pattern,
            role=mapping.role.value,
            dosing_profile=profile,
            exercise_id=ex.id,
            sets=like.sets if like else 1,
            rest_sec=like.rest_sec if like else 0,
            load_hint=LoadHint(load_type=ex.load, loads_kg=list(loads)) if loads else None,
            reasons=base_reasons(ex.pattern, self.ctx, self.rctx, self.run.modifier),
        )
        return self.clamp(item, quiet=True)

    def clamp(self, it: PlanItem, quiet: bool = False) -> PlanItem:
        """Dose into the §5 ranges of its role (scaled by the week's modifier)."""
        if it.role == "finisher" or not it.dosing_profile:
            return it
        dose = dose_for(self.rctx, it.dosing_profile)
        ex = self.ctx.catalogue.get(it.exercise_id)
        if dose is None or ex is None:
            return it
        mod = self.run.modifier
        sets = sets_range(dose, it.role, mod, trims_of(it.reasons))
        rir = rir_range(dose, mod)
        update: dict = {
            "sets": min(max(it.sets, sets.min), sets.max),
            "rest_sec": min(max(it.rest_sec, dose.rest.min), dose.rest.max),
        }
        if ex.measure == "seconds" and dose.seconds is not None:
            update |= {"seconds_min": dose.seconds.min, "seconds_max": dose.seconds.max,
                       "reps_min": None, "reps_max": None}  # fmt: skip
        elif dose.reps is not None:
            update |= {"reps_min": dose.reps.min, "reps_max": dose.reps.max,
                       "seconds_min": None, "seconds_max": None}  # fmt: skip
        lo = it.rir_min if it.rir_min is not None else rir.min
        hi = it.rir_max if it.rir_max is not None else rir.max
        lo, hi = min(max(lo, rir.min), rir.max), min(max(hi, rir.min), rir.max)
        update |= {"rir_min": min(lo, hi), "rir_max": max(lo, hi)}
        new = it.model_copy(update=update)
        if not quiet and new != it:
            self.actions.append(f"dose clamped: {it.slot_id} {it.exercise_id}")
        return new

    # --- the repair ----------------------------------------------------------------------------

    def repair(self, draft: PlanDraft) -> PlanDraft:
        sessions = [list(s.items) for s in draft.sessions]
        self._items(sessions)
        self._repeats(sessions)
        self._variants(sessions)
        self._pattern_cap(sessions)
        self._counts(sessions)
        self._climbing_balance(sessions)
        self._coverage(sessions)
        self._counts(sessions)
        out = self._rebuild(draft, sessions)
        out = self._volume(out)
        out = self._time(out)
        return refresh_estimates(out, self.ctx, self.rctx)

    def _rebuild(self, draft: PlanDraft, sessions: list[list[PlanItem]]) -> PlanDraft:
        new = []
        for s, items in zip(draft.sessions, sessions, strict=True):
            fixed = [it.model_copy(update={"order": k}) for k, it in enumerate(items)]
            new.append(s.model_copy(update={"items": fixed}))
        return draft.model_copy(update={"sessions": new})

    def _used(self, items: list[PlanItem]) -> set[str]:
        return {it.exercise_id for it in items}

    def _items(self, sessions: list[list[PlanItem]]) -> None:
        finisher_off = self.ctx.profile.finisher == "off"
        fin = self.ctx.rules.session.finisher
        interval = fin.formats.intervals.work + fin.formats.intervals.rest
        for si, items in enumerate(sessions):
            out: list[PlanItem] = []
            for it in items:
                ex = self.ctx.catalogue.get(it.exercise_id)
                if it.role == "finisher":
                    if finisher_off:
                        self.actions.append(f"finisher removed (profile: off): {it.slot_id}")
                        continue
                    if (
                        ex is None
                        or ex.pattern != "conditioning"
                        or exclusion(ex, "conditioning", self.rctx) is not None
                    ):
                        repl = self.ranked("conditioning", "accessory", self._used(out))
                        if not repl:
                            self.actions.append(f"finisher removed: {it.slot_id}")
                            continue
                        self.actions.append(f"finisher {it.exercise_id} -> {repl[0].id}")
                        it = finisher_item(repl[0].id, it.sets, si, it.order, self.ctx)
                    lo = math.ceil(fin.duration.min / interval)
                    hi = fin.duration.max // interval
                    if not lo <= it.sets <= hi:
                        self.actions.append(f"finisher rounds clamped: {it.slot_id}")
                        it = it.model_copy(update={"sets": min(max(it.sets, lo), hi)})
                    out.append(it)
                    continue
                if ex is None:
                    self.actions.append(f"unknown exercise removed: {it.slot_id} {it.exercise_id}")
                    continue
                dose = dose_for(self.rctx, it.dosing_profile) if it.dosing_profile else None
                if exclusion(ex, it.pattern, self.rctx, dose) is not None:
                    role = self.model_role_of(it)
                    repl = self.ranked(it.pattern, role, self._used(out) | self._used(items))
                    if not repl:
                        self.actions.append(f"ineligible exercise removed: {it.slot_id} {ex.id}")
                        continue
                    self.actions.append(f"exercise replaced: {it.slot_id} {ex.id} -> {repl[0].id}")
                    it = self.new_item(repl[0], role, it, it.order, it.slot_id)
                out.append(self.clamp(it))
            sessions[si] = out

    def _repeats(self, sessions: list[list[PlanItem]]) -> None:
        week: dict[str, int] = {}
        limit = self.s.same_exercise.max_per_week
        for si, items in enumerate(sessions):
            seen: set[str] = set()
            for k, it in enumerate(items):
                week[it.exercise_id] = week.get(it.exercise_id, 0) + 1
                if it.exercise_id in seen or week[it.exercise_id] > limit:
                    role = self.model_role_of(it)
                    exclude = self._used(items) | {e for e, n in week.items() if n >= limit}
                    repl = self.ranked(it.pattern, role, exclude) if it.role != "finisher" else []
                    week[it.exercise_id] -= 1
                    if repl:
                        self.actions.append(
                            f"repeat replaced: {it.slot_id} {it.exercise_id} -> {repl[0].id}"
                        )
                        items[k] = self.new_item(repl[0], role, it, it.order, it.slot_id)
                        week[repl[0].id] = week.get(repl[0].id, 0) + 1
                    else:
                        self.actions.append(f"repeat removed: {it.slot_id} {it.exercise_id}")
                        items[k] = None  # type: ignore[call-overload]
                seen.add(items[k].exercise_id if items[k] else it.exercise_id)
            sessions[si] = [it for it in items if it is not None]

    def _counts(self, sessions: list[list[PlanItem]]) -> None:
        rank = {"accessory": 0, "secondary": 1, "main": 2}
        for items in sessions:
            work = [it for it in items if it.role != "finisher"]
            while len(work) > self.s.work_items_per_session.max:
                drop = min(reversed(work), key=lambda it: rank.get(it.role, 0))
                self.actions.append(f"item removed (too many): {drop.slot_id} {drop.exercise_id}")
                items.remove(drop)
                work.remove(drop)
            # Too few work items: add accessory work the session lacks (core and shoulder first).
            si = sessions.index(items)
            while len(work) < self.s.work_items_per_session.min:
                have = {it.pattern for it in work}
                patterns = [p for p in FILL if p not in have] or FILL
                added = False
                for p in patterns:
                    role = model_role_for_pattern(p)
                    if self._add(sessions, [p], role, "too few items", only=si):
                        added = True
                        break
                if not added:
                    break
                work = [it for it in items if it.role != "finisher"]
            if work and not any(it.role == "main" for it in work):
                first = next((it for it in work if it.role == "secondary"), work[0])
                ex = self.ctx.catalogue.get(first.exercise_id)
                if ex is not None:
                    promoted = self.new_item(ex, "main", first, first.order, first.slot_id)
                    items[items.index(first)] = promoted
                    self.actions.append(f"promoted to main: {first.slot_id} {first.exercise_id}")

    def _fits(self, si: int, pattern: str) -> bool:
        """The session's title / focus doesn't contradict the pattern."""
        return not (_words(self.titles.get(si)) & CONTRADICTS.get(pattern, set()))

    def _blocked(self, ex: Exercise, items: list[PlanItem]) -> bool:
        """Adding `ex` would put a linked variant in the session or break the pattern cap."""
        work = [it for it in items if it.role != "finisher"]
        if sum(it.pattern == ex.pattern for it in work) >= self.s.max_items_per_pattern_per_session:
            return True
        if self.s.no_linked_variants_in_session:
            for it in work:
                other = self.ctx.catalogue.get(it.exercise_id)
                if other is not None and linked(ex, other):
                    return True
        return False

    def _pick(self, sessions, si: int, pattern: str, model_role: str,
              ignore: PlanItem | None = None) -> Exercise | None:  # fmt: skip
        """Best exercise for a session: not used this week if possible, never blocked."""
        items = [it for it in sessions[si] if it is not ignore]
        week = {it.exercise_id for s in sessions for it in s if it is not ignore}
        ranked = [ex for ex in self.ranked(pattern, model_role, self._used(items))
                  if not self._blocked(ex, items)]  # fmt: skip
        fresh = [ex for ex in ranked if ex.id not in week]
        return (fresh or ranked or [None])[0]

    def _add(self, sessions, patterns: list[str], model_role: str, why: str,
             only: int | None = None) -> bool:  # fmt: skip
        """Add an item of one of `patterns` (or replace an accessory). Sessions whose title fits
        the pattern first, then the shortest."""
        if only is not None:
            order = [only]
        else:
            order = sorted(range(len(sessions)), key=lambda i: len(sessions[i]))
        for pattern in patterns:
            for si in sorted(order, key=lambda i: not self._fits(i, pattern)):
                items = sessions[si]
                work = [it for it in items if it.role != "finisher"]
                n = len(items)
                if len(work) < self.s.work_items_per_session.max:
                    ex = self._pick(sessions, si, pattern, model_role)
                    if ex is None:
                        continue
                    new = self.new_item(ex, model_role, None, n, f"S{si + 1}X{n + 1}")
                    fin = [i for i, it in enumerate(items) if it.role == "finisher"]
                    items.insert(fin[0] if fin else n, new)
                    self.actions.append(f"{why}: added {ex.id} to session {si + 1}")
                    return True
                acc = [it for it in work if it.role == "accessory"]
                if acc:
                    old = acc[-1]
                    ex = self._pick(sessions, si, pattern, model_role, ignore=old)
                    if ex is None:
                        continue
                    items[items.index(old)] = self.new_item(ex, model_role, None, old.order,
                                                            old.slot_id)  # fmt: skip
                    self.actions.append(f"{why}: {old.exercise_id} -> {ex.id} (session {si + 1})")
                    return True
        return False

    def _variants(self, sessions) -> None:
        """0.2.1: no two linked variants in one session (the lower-role one is replaced)."""
        if not self.s.no_linked_variants_in_session:
            return
        for si, items in enumerate(sessions):
            for _ in range(len(items)):
                it = self._linked_item(items)
                if it is None:
                    break
                role = self.model_role_of(it)
                ex = self._pick(sessions, si, it.pattern, role, ignore=it)
                if ex is not None:
                    self.actions.append(
                        f"variant replaced: {it.slot_id} {it.exercise_id} -> {ex.id}"
                    )
                    items[items.index(it)] = self.new_item(ex, role, it, it.order, it.slot_id)
                    continue
                work = [x for x in items if x.role != "finisher"]
                if len(work) > self.s.work_items_per_session.min:
                    self.actions.append(f"variant removed: {it.slot_id} {it.exercise_id}")
                    items.remove(it)
                    continue
                if not self._swap_pattern(sessions, si, it, "variant"):
                    break

    def _linked_item(self, items: list[PlanItem]) -> PlanItem | None:
        """The item to change in the first linked pair (the lower role, else the later one)."""
        work = [it for it in items if it.role != "finisher"]
        for i, a in enumerate(work):
            ea = self.ctx.catalogue.get(a.exercise_id)
            for b in work[i + 1 :]:
                eb = self.ctx.catalogue.get(b.exercise_id)
                if ea is not None and eb is not None and linked(ea, eb):
                    return b if RANK.get(b.role, 0) <= RANK.get(a.role, 0) else a
        return None

    def _swap_pattern(self, sessions, si: int, it: PlanItem, why: str) -> bool:
        """Replace an item by accessory work of a pattern the session lacks."""
        items = sessions[si]
        have = {x.pattern for x in items if x is not it}
        for p in [p for p in FILL if p not in have]:
            role = model_role_for_pattern(p)
            ex = self._pick(sessions, si, p, role, ignore=it)
            if ex is not None:
                items[items.index(it)] = self.new_item(ex, role, None, it.order, it.slot_id)
                self.actions.append(f"{why}: {it.exercise_id} -> {ex.id} (session {si + 1})")
                return True
        return False

    def _pattern_cap(self, sessions) -> None:
        """0.2.1: at most N work items of one pattern per session (the lowest role goes)."""
        cap = self.s.max_items_per_pattern_per_session
        for si, items in enumerate(sessions):
            for _ in range(len(items)):
                work = [it for it in items if it.role != "finisher"]
                counts: dict[str, list[PlanItem]] = {}
                for it in work:
                    counts.setdefault(it.pattern, []).append(it)
                over = [its for its in counts.values() if len(its) > cap]
                if not over:
                    break
                it = min(reversed(over[0]), key=lambda x: RANK.get(x.role, 0))
                if len(work) > self.s.work_items_per_session.min:
                    self.actions.append(f"pattern cap: removed {it.slot_id} {it.exercise_id}")
                    items.remove(it)
                elif not self._swap_pattern(sessions, si, it, "pattern cap"):
                    break

    def _climbing_balance(self, sessions) -> None:
        """0.2.1 climbing complement: weekly push sets ≥ ratio × pull sets. More sets on push
        items first, then a push item in a fitting session, then fewer pull sets."""
        if self.rctx.goal_mode is not GoalMode.climbing_complement:
            return
        c = self.s.climbing_complement
        push = [p.value for p in c.push_patterns]
        pull = {p.value for p in c.pull_patterns}

        def short() -> bool:
            p, q = push_pull_sets([_S(items) for items in sessions], self.ctx.rules)
            return p < c.min_push_to_pull_ratio * q - 1e-9

        for _ in range(40):
            if not short():
                return
            if self._set_step(sessions, lambda it: it.pattern in push, +1, "climbing push set"):
                continue
            if self._add(sessions, push, "secondary", "climbing push item"):
                continue
            if self._set_step(sessions, lambda it: it.pattern in pull, -1, "climbing pull set"):
                continue
            self.actions.append("climbing balance: nothing left to change")
            return

    def _set_step(self, sessions, which, delta: int, why: str) -> bool:
        """One set more (or less) on the first matching item that stays in its §5 range:
        more sets on the highest role first, fewer sets on the lowest role first."""
        found = [
            (RANK.get(it.role, 0) * (-1 if delta > 0 else 1), si, k, it)
            for si, items in enumerate(sessions)
            for k, it in enumerate(items)
            if it.role != "finisher" and it.dosing_profile and which(it)
        ]
        for _r, si, k, it in sorted(found, key=lambda t: t[:3]):
            dose = dose_for(self.rctx, it.dosing_profile)
            if dose is None:
                continue
            rng = sets_range(dose, it.role, self.run.modifier, trims_of(it.reasons))
            new = it.sets + delta
            if rng.min <= new <= rng.max:
                sessions[si][k] = it.model_copy(update={"sets": new})
                self.actions.append(f"{why} {delta:+d}: {it.slot_id}")
                return True
        return False

    def _coverage(self, sessions) -> None:
        from app.validator.checks import _any_eligible

        for group in self.s.weekly_coverage:
            patterns = [p.value for p in group.patterns]
            if group.use_fallbacks and not _any_eligible(set(patterns), self.rctx):
                chains = self.ctx.rules.selection.slot_fallbacks
                patterns += [c for p in list(patterns) for c in chains.chain(p)]
            hit = any(
                it.pattern in patterns and (group.role == "any" or it.role == group.role)
                for items in sessions for it in items if it.role != "finisher"
            )  # fmt: skip
            if hit:
                continue
            if group.role == "main":
                role = "main"
            elif set(patterns) & {"core_ext", "core_rot"}:
                role = "core"
            elif "shoulder" in patterns:
                role = "shoulder"
            else:
                role = "accessory"
            if not self._add(sessions, patterns, role, f"coverage {group.id}"):
                self.actions.append(f"coverage {group.id}: no eligible exercise")

    def _volume(self, draft: PlanDraft) -> PlanDraft:
        rank = {"accessory": 0, "secondary": 1, "main": 2}
        for _ in range(60):
            volume = weekly_volume(draft.sessions, self.rctx)
            over = sorted(
                ((v - volume_maximum(self.rctx, m), m) for m, v in volume.items()
                 if v > volume_maximum(self.rctx, m) + 1e-9),
                key=lambda t: (-t[0], t[1]),
            )  # fmt: skip
            if not over:
                return draft
            muscle = over[0][1]
            options = []
            for s in draft.sessions:
                for it in s.items:
                    ex = self.ctx.catalogue.get(it.exercise_id)
                    if ex is None or it.role == "finisher" or not it.dosing_profile:
                        continue
                    weight = 1.0 if muscle in ex.muscles.primary else (
                        0.5 if muscle in ex.muscles.secondary else 0.0)  # fmt: skip
                    dose = dose_for(self.rctx, it.dosing_profile)
                    low = sets_range(dose, it.role, self.run.modifier, trims=1).min
                    if weight and it.sets > low:
                        options.append((rank.get(it.role, 0), -weight, s.order, it.order, it))
            if not options:
                # TASK-012 (H1): no set left to trim → remove the lowest-priority item that
                # counts for the muscle (half sets included), never the last main of a session
                removed = self._remove_for(draft, muscle)
                if removed is None:
                    self.actions.append(f"volume over the cap for {muscle}: nothing left to trim")
                    return draft
                draft = removed
                continue
            options.sort(key=lambda t: t[:4])
            target = options[0][4]
            draft = self._replace(draft, target, target.model_copy(update={
                "sets": target.sets - 1,
                "reasons": _with(target.reasons, "volume_limit"),
            }))  # fmt: skip
            self.actions.append(f"sets trimmed for {muscle} volume: {target.slot_id}")
        return draft

    def _remove_for(self, draft: PlanDraft, muscle: str) -> PlanDraft | None:
        rank = {"accessory": 0, "secondary": 1, "main": 2}
        options = []
        for s in draft.sessions:
            mains = sum(1 for it in s.items if it.role == "main")
            for it in s.items:
                ex = self.ctx.catalogue.get(it.exercise_id)
                if ex is None or it.role == "finisher":
                    continue
                weight = 1.0 if muscle in ex.muscles.primary else (
                    0.5 if muscle in ex.muscles.secondary else 0.0)  # fmt: skip
                if not weight or (it.role == "main" and mains <= 1):
                    continue
                options.append((rank.get(it.role, 0), weight * it.sets, s.order, -it.order, it))
        if not options:
            return None
        # lowest role first; within it the item whose removal brings the muscle down the least
        # that still counts (smallest contribution first keeps the week closest to the plan)
        options.sort(key=lambda t: t[:4])
        target = options[0][4]
        sessions = []
        for s in draft.sessions:
            items = [it for it in s.items if it is not target]
            items = [it.model_copy(update={"order": k}) for k, it in enumerate(items)]
            sessions.append(s.model_copy(update={"items": items}))
        self.actions.append(f"removed for {muscle} volume: {target.slot_id} ({target.exercise_id})")
        return draft.model_copy(update={"sessions": sessions})

    def _time(self, draft: PlanDraft) -> PlanDraft:
        budget = self.ctx.request.max_session_min * 60
        for s in list(draft.sessions):
            items = list(s.items)

            def seconds(items=items):
                return session_seconds(items, self.ctx.catalogue, self.ctx.rules)

            for step in self.ctx.rules.session.reduction_order:
                if seconds() <= budget:
                    break
                if self.rctx.goal_mode in step.not_in_modes or step.action == "reject":
                    continue
                for it in list(items):
                    if seconds() <= budget:
                        break
                    hit = (step.role is not None and it.role == step.role.value) or (
                        step.pattern is not None and it.pattern == step.pattern.value
                    )
                    if not hit:
                        continue
                    if step.action == "remove":
                        work = [x for x in items if x.role != "finisher"]
                        if it.role != "finisher" and len(work) <= self.s.work_items_per_session.min:
                            continue
                        items.remove(it)
                        self.actions.append(f"time budget: removed {it.slot_id} {it.exercise_id}")
                        continue
                    dose = dose_for(self.rctx, it.dosing_profile) if it.dosing_profile else None
                    if dose is None:
                        continue
                    idx = items.index(it)
                    if step.action == "rest_to_min" and it.rest_sec > dose.rest.min:
                        trimmed = _with(it.reasons, "time_budget_trim")
                        items[idx] = it.model_copy(
                            update={"rest_sec": dose.rest.min, "reasons": trimmed}
                        )
                        self.actions.append(f"time budget: rest shortened {it.slot_id}")
                    elif step.action == "sets_delta" and step.delta is not None:
                        trims = 1 + ("volume_limit" in {r.code for r in it.reasons})
                        floor = sets_range(dose, it.role, self.run.modifier, trims=trims).min
                        new = max(floor, it.sets + step.delta)
                        if new != it.sets:
                            trimmed = _with(it.reasons, "time_budget_trim")
                            items[idx] = it.model_copy(update={"sets": new, "reasons": trimmed})
                            self.actions.append(f"time budget: one set less {it.slot_id}")
            fixed = [it.model_copy(update={"order": k}) for k, it in enumerate(items)]
            draft = draft.model_copy(update={"sessions": [
                x.model_copy(update={"items": fixed}) if x.order == s.order else x
                for x in draft.sessions
            ]})  # fmt: skip
        return draft

    # --- 0.2.1 time_fill (soft): use the time the user gave ---------------------------------

    def fill_time(self, draft: PlanDraft) -> PlanDraft:
        """Sessions below `below` × max_session_min get work added in the `steps` order until
        `target` × max_session_min, re-estimating after each change. A change that would pass
        the time budget or a §6 volume cap is undone. Changed items get the `time_fill` code."""
        tf = self.s.time_fill
        budget = self.ctx.request.max_session_min * 60
        for idx in range(len(draft.sessions)):
            if self._seconds(draft.sessions[idx].items) >= tf.below * budget:
                continue
            for step in tf.steps:
                draft = getattr(self, f"_fill_{step}")(draft, idx, budget)
                if self._seconds(draft.sessions[idx].items) >= tf.target * budget:
                    break
        return refresh_estimates(draft, self.ctx, self.rctx)

    def _seconds(self, items: list[PlanItem]) -> float:
        return session_seconds(items, self.ctx.catalogue, self.ctx.rules)

    def _fits_caps(self, draft: PlanDraft, idx: int, items: list[PlanItem], budget: int) -> bool:
        if self._seconds(items) > budget:
            return False
        sessions = [
            s.model_copy(update={"items": items}) if i == idx else s
            for i, s in enumerate(draft.sessions)
        ]
        volume = weekly_volume(sessions, self.rctx)
        return all(v <= volume_maximum(self.rctx, m) + 1e-9 for m, v in volume.items())

    def _try(self, draft: PlanDraft, idx: int, items: list[PlanItem], budget: int, what: str):
        """Keep the change if it fits the time budget and the volume caps."""
        if not self._fits_caps(draft, idx, items, budget):
            return draft, False
        fixed = [it.model_copy(update={"order": k}) for k, it in enumerate(items)]
        sessions = [
            s.model_copy(update={"items": fixed}) if i == idx else s
            for i, s in enumerate(draft.sessions)
        ]
        self.actions.append(f"time fill: {what} (session {idx + 1})")
        return draft.model_copy(update={"sessions": sessions}), True

    def _done(self, draft: PlanDraft, idx: int, budget: int) -> bool:
        return self._seconds(draft.sessions[idx].items) >= self.s.time_fill.target * budget

    def _fill_sets(self, draft: PlanDraft, idx: int, budget: int, role: str) -> PlanDraft:
        code = self.s.time_fill.reason_code
        for k in range(len(draft.sessions[idx].items)):
            if self._done(draft, idx, budget):
                break
            it = draft.sessions[idx].items[k]
            if it.role != role or not it.dosing_profile or trims_of(it.reasons):
                continue  # never undo a trim (time budget, volume limit, stall)
            dose = dose_for(self.rctx, it.dosing_profile)
            if dose is None or it.sets + 1 > sets_range(dose, it.role, self.run.modifier).max:
                continue
            items = list(draft.sessions[idx].items)
            items[k] = it.model_copy(update={"sets": it.sets + 1,
                                             "reasons": _with(it.reasons, code)})  # fmt: skip
            draft, _ok = self._try(draft, idx, items, budget, f"+1 set {it.slot_id}")
        return draft

    def _fill_main_sets(self, draft: PlanDraft, idx: int, budget: int) -> PlanDraft:
        return self._fill_sets(draft, idx, budget, "main")

    def _fill_secondary_sets(self, draft: PlanDraft, idx: int, budget: int) -> PlanDraft:
        return self._fill_sets(draft, idx, budget, "secondary")

    def _fill_finisher(self, draft: PlanDraft, idx: int, budget: int) -> PlanDraft:
        if self.ctx.profile.finisher not in ("auto", "always"):
            return draft
        items = list(draft.sessions[idx].items)
        if any(it.role == "finisher" for it in items):
            return draft
        week = {it.exercise_id for s in draft.sessions for it in s.items}
        ranked = self.ranked("conditioning", "accessory", self._used(items))
        fin = self.ctx.rules.session.finisher
        rounds = math.ceil(fin.duration.min / (fin.formats.intervals.work
                                               + fin.formats.intervals.rest))  # fmt: skip
        for ex in [e for e in ranked if e.id not in week] or ranked:
            item = finisher_item(ex.id, rounds, idx, len(items), self.ctx)
            item = item.model_copy(
                update={"reasons": _with(item.reasons, self.s.time_fill.reason_code)}
            )
            draft, ok = self._try(draft, idx, [*items, item], budget, f"finisher {ex.id}")
            if ok or self._seconds([*items, item]) > budget:
                return draft
        return draft

    def _fill_accessory(self, draft: PlanDraft, idx: int, budget: int) -> PlanDraft:
        items = list(draft.sessions[idx].items)
        work = [it for it in items if it.role != "finisher"]
        if len(work) >= self.s.work_items_per_session.max:
            return draft
        have = {it.pattern for it in work}
        sessions = [list(s.items) for s in draft.sessions]
        for pattern in [p.value for p in self.s.time_fill.accessory_patterns]:
            if pattern in have:
                continue
            role = model_role_for_pattern(pattern)
            ex = self._pick(sessions, idx, pattern, role)
            if ex is None:
                continue
            fin = [i for i, it in enumerate(items) if it.role == "finisher"]
            at = fin[0] if fin else len(items)
            new = self.new_item(ex, role, None, at, f"S{idx + 1}X{len(items) + 1}")
            code = self.s.time_fill.reason_code
            new = new.model_copy(update={"reasons": _with(new.reasons, code)})
            draft, ok = self._try(draft, idx, [*items[:at], new, *items[at:]], budget,
                                  f"added {ex.id}")  # fmt: skip
            if ok:
                return draft
        return draft

    def _replace(self, draft: PlanDraft, old: PlanItem, new: PlanItem) -> PlanDraft:
        sessions = []
        for s in draft.sessions:
            items = [new if it is old else it for it in s.items]
            sessions.append(s.model_copy(update={"items": items}))
        return draft.model_copy(update={"sessions": sessions})


@dataclass
class _S:
    """A session-like wrapper for the rules_math helpers (they read `.items`)."""

    items: list[PlanItem]


def _with(reasons: list[Reason], code: str) -> list[Reason]:
    return reasons if any(r.code == code for r in reasons) else [*reasons, Reason(code=code)]


def with_candidates(draft: PlanDraft, repair: Repair) -> PlanDraft:
    """Swap options for every item (the chosen exercise first, then the rules' ranking)."""
    sessions = []
    for s in draft.sessions:
        items = [it.model_copy(update={"candidates": repair.candidates_for(it)}) for it in s.items]
        sessions.append(s.model_copy(update={"items": items}))
    return draft.model_copy(update={"sessions": sessions})
