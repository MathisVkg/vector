"""Deterministic repair of a model's week (TASK-011 Part D step 4).

When violations remain after the model's repair rounds, the app fixes what it can without the
model, in this order: finishers, unknown / ineligible exercises (→ the RulePlanner's top
candidate for the same pattern and role), doses (clamped to the §5 ranges), repeats, items per
session, main items, climbing push items, weekly coverage, volume caps (§6 `volume_limit`) and
the time budget (§4 reduction order). Every change is recorded. The validator runs afterwards;
if the plan still fails, the RulePlanner plans the week instead.
"""

import math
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
    rir_range,
    session_seconds,
    sets_range,
    trims_of,
    volume_maximum,
    weekly_volume,
)

STRUCTURAL = {"main": "main", "secondary": "secondary"}  # other model roles are accessories


@dataclass
class Repair:
    ctx: PlanContext
    run: _Run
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
            if ex.id in exclude or ex.pattern != pattern:
                continue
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
        self._counts(sessions)
        self._climbing_push(sessions)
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
            fill = ["core_ext", "core_rot", "shoulder", "lunge", "squat", "hinge",
                    "h_pull", "v_pull", "h_push", "v_push"]  # fmt: skip
            si = sessions.index(items)
            while len(work) < self.s.work_items_per_session.min:
                have = {it.pattern for it in work}
                patterns = [p for p in fill if p not in have] or fill
                added = False
                for p in patterns:
                    role = (
                        "core"
                        if p.startswith("core")
                        else "shoulder"
                        if p == "shoulder"
                        else "accessory"
                    )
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

    def _add(self, sessions, patterns: list[str], model_role: str, why: str,
             only: int | None = None) -> bool:  # fmt: skip
        """Add an item of one of `patterns` to the shortest session (or replace an accessory)."""
        order = sorted(range(len(sessions)), key=lambda i: len(sessions[i]))
        if only is not None:
            order = [only]
        for si in order:
            items = sessions[si]
            work = [it for it in items if it.role != "finisher"]
            for pattern in patterns:
                repl = self.ranked(pattern, model_role, self._used(items))
                if not repl:
                    continue
                n = len(items)
                if len(work) < self.s.work_items_per_session.max:
                    new = self.new_item(repl[0], model_role, None, n, f"S{si + 1}X{n + 1}")
                    fin = [i for i, it in enumerate(items) if it.role == "finisher"]
                    items.insert(fin[0] if fin else n, new)
                    self.actions.append(f"{why}: added {repl[0].id} to session {si + 1}")
                    return True
                acc = [it for it in work if it.role == "accessory"]
                if acc:
                    old = acc[-1]
                    items[items.index(old)] = self.new_item(repl[0], model_role, None, old.order,
                                                            old.slot_id)  # fmt: skip
                    self.actions.append(
                        f"{why}: {old.exercise_id} -> {repl[0].id} (session {si + 1})"
                    )
                    return True
        return False

    def _climbing_push(self, sessions) -> None:
        if self.rctx.goal_mode is not GoalMode.climbing_complement:
            return
        push = [p.value for p in self.ctx.rules.templates.climbing_complement.push_patterns]
        need = self.s.climbing_complement.min_push_items_per_session
        for si, items in enumerate(sessions):
            for _ in range(need):
                if sum(it.pattern in push for it in items if it.role != "finisher") >= need:
                    break
                if not self._add(sessions, push, "secondary", "climbing push item", only=si):
                    break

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
                self.actions.append(f"volume over the cap for {muscle}: no set left to trim")
                return draft
            options.sort(key=lambda t: t[:4])
            target = options[0][4]
            draft = self._replace(draft, target, target.model_copy(update={
                "sets": target.sets - 1,
                "reasons": _with(target.reasons, "volume_limit"),
            }))  # fmt: skip
            self.actions.append(f"sets trimmed for {muscle} volume: {target.slot_id}")
        return draft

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

    def _replace(self, draft: PlanDraft, old: PlanItem, new: PlanItem) -> PlanDraft:
        sessions = []
        for s in draft.sessions:
            items = [new if it is old else it for it in s.items]
            sessions.append(s.model_copy(update={"items": items}))
        return draft.model_copy(update={"sessions": sessions})


def _with(reasons: list[Reason], code: str) -> list[Reason]:
    return reasons if any(r.code == code for r in reasons) else [*reasons, Reason(code=code)]


def with_candidates(draft: PlanDraft, repair: Repair) -> PlanDraft:
    """Swap options for every item (the chosen exercise first, then the rules' ranking)."""
    sessions = []
    for s in draft.sessions:
        items = [it.model_copy(update={"candidates": repair.candidates_for(it)}) for it in s.items]
        sessions.append(s.model_copy(update={"items": items}))
    return draft.model_copy(update={"sessions": sessions})
