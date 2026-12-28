"""Time fill (rules §4.2, 0.3.1; strategist plans): use the time the person gave.

A session below `below` × max_session_min first gets one more set at a time on its items, role
by role (`set_roles`: mains, then secondaries, then accessories), within the §5 set ranges,
until `target` × max_session_min. Only when it is still below `below`, and under the item cap,
a new accessory is added (a `new_items` pattern not yet in the session), chosen and dosed by the
RulePlanner like a template slot, with at least `new_item_min_sets` sets: no one-set extras.

Never past the time budget or a §6 volume cap, never undoes a trim (time budget, volume limit,
stall). Changed and added items carry the `time_fill` reason code.
"""

from collections import Counter

from app.planner.base import PlanContext
from app.planner.rule_planner import _dedupe, _Pick, _Run, held_sets
from app.plans.schema import PlanDraft, PlanItem, Reason
from app.rules.models import Match, Role, Slot
from app.validator.emphasis import all_presets, unmet
from app.validator.rules_math import (
    dose_for,
    session_seconds,
    sets_range,
    shown_minutes,
    trims_of,
    volume_lines,
    volume_maximum,
    weekly_volume,
)


def refresh_estimates(draft: PlanDraft, ctx: PlanContext, run: _Run) -> PlanDraft:
    sessions = [
        s.model_copy(
            update={
                "estimated_min": shown_minutes(
                    session_seconds(s.items, ctx.catalogue, ctx.rules, ctx.request.max_session_min),
                    ctx.time_factor,
                )
            }
        )
        for s in draft.sessions
    ]
    return draft.model_copy(
        update={"sessions": sessions, "volume": volume_lines(sessions, run.rctx)}
    )


class TimeFill:
    def __init__(self, ctx: PlanContext, run: _Run) -> None:
        self.ctx = ctx
        self.run = run
        self.tf = ctx.rules.session.time_fill
        self.cap = ctx.rules.session.item_cap(ctx.request.max_session_min)  # 0.7.0
        self.budget = run.budget  # 0.8.0 (§4.4): in the user's own pace
        self.actions: list[str] = []
        self.presets = all_presets(ctx.strategy)
        self.unmet_before: set[tuple[str, str]] = set()

    def _unmet(self, draft: PlanDraft) -> set[tuple[str, str]]:
        """0.7.0: the week's unmet emphasis rules (a fill never adds one: skiing's legs-over-
        upper balance, a maintenance cap)."""
        if not self.presets:
            return set()
        return set(unmet(draft.sessions, self.ctx.rules, self.ctx.catalogue, self.run.rctx,
                         self.presets, self.ctx.profile.finisher))  # fmt: skip

    def fill(self, draft: PlanDraft) -> PlanDraft:
        self.unmet_before = self._unmet(draft)
        if self.run.deload_prev is not None:
            draft = self._keep_added(draft)
        for idx in range(len(draft.sessions)):
            below, target = self._limits(draft, idx)
            if self._seconds(draft, idx) >= below * self.budget:
                draft = self._fill_goal_items(draft, idx)
                continue
            for role in self.tf.set_roles:
                draft = self._fill_sets(draft, idx, role.value, target * self.budget)
                if self._seconds(draft, idx) >= target * self.budget:
                    break
            while (
                self.run.deload_prev is None  # 0.8.0: a deload adds nothing new
                and self._seconds(draft, idx) < below * self.budget
                and len(draft.sessions[idx].items) < self.cap
            ):
                draft, added = self._add_item(draft, idx)
                if not added:
                    break
            draft = self._fill_goal_items(draft, idx)
        if self._long():
            for idx in range(len(draft.sessions)):
                draft = self._fill_long(draft, idx)
        return refresh_estimates(draft, self.ctx, self.run)

    def _limits(self, draft: PlanDraft, idx: int) -> tuple[float, float]:
        """(below, target): 0.7.0 (§3.5) a split session fills while below `split_below`."""
        split = self.tf.split_below
        template = draft.sessions[idx].template
        if split is not None and self.ctx.rules.templates.region_of(template) is not None:
            return split, max(split, self.tf.target)
        return self.tf.below, self.tf.target

    # --- 0.7.0: long sessions -------------------------------------------------------------

    def _long(self):
        """The long-session rules when they apply to this plan, else None."""
        rules = self.ctx.rules.session
        if not rules.is_long(self.ctx.request.max_session_min) or self.run.modifier is not None:
            return None
        st = self.ctx.strategy
        if getattr(st, "goal_id", None) in rules.long_sessions.skip_goals:
            return None
        return rules.long_sessions

    def _fill_long(self, draft: PlanDraft, idx: int) -> PlanDraft:
        long = self._long()
        target = long.target * self.budget
        if self._seconds(draft, idx) >= target:
            return draft
        # 1. longer rests (the top of the dose's range), mains first
        for role in long.rest_roles:
            for k, it in enumerate(draft.sessions[idx].items):
                if self._seconds(draft, idx) >= target:
                    return draft
                if it.role != role.value or not it.dosing_profile:
                    continue
                dose = dose_for(self.run.rctx, it.dosing_profile, it.slot_pattern)
                if dose is None or it.rest_sec >= dose.rest.max:
                    continue
                items = list(draft.sessions[idx].items)
                items[k] = it.model_copy(update={"rest_sec": dose.rest.max,
                                                 "reasons": self._reasons(it)})  # fmt: skip
                trial = self._with(draft, idx, items)
                if self._fits(trial, idx):
                    draft = trial
                    self.actions.append(
                        f"longer rest {it.slot_id} ({dose.rest.max} s), session {idx + 1}"
                    )
        # 2. a longer conditioning finisher (up to its maximum)
        fin = self.ctx.rules.session.finisher
        interval = fin.formats.intervals.work + fin.formats.intervals.rest
        while long.longer_finisher and self._seconds(draft, idx) < target:
            items = list(draft.sessions[idx].items)
            k = next((i for i, it in enumerate(items) if it.role == "finisher"
                      and it.dosing_profile is None), None)  # fmt: skip
            if k is None or (items[k].sets + 1) * interval > fin.duration.max:
                break
            items[k] = items[k].model_copy(update={"sets": items[k].sets + 1})
            trial = self._with(draft, idx, items)
            if not self._fits(trial, idx):
                break
            draft = trial
            self.actions.append(f"finisher +1 round, session {idx + 1}")
        # 3. one more accessory (over the usual cap), then its sets
        options = [*self._goal_items(), *long.new_items, *self.tf.new_items]
        if self.ctx.rules.templates.region_of(draft.sessions[idx].template) is not None:
            options += list(self.tf.split_new_items)  # 0.7.0 (§3.5)
        while self._seconds(draft, idx) < target and len(draft.sessions[idx].items) < self.cap:
            draft, added = self._add_item(draft, idx, options)
            if not added:
                break
            for role in self.tf.set_roles:
                draft = self._fill_sets(draft, idx, role.value, target)
        return draft

    def _fill_goal_items(self, draft: PlanDraft, idx: int) -> PlanDraft:
        """0.5.0: the goal's own items ("when time allows", e.g. wrist work) while the session
        is below `target` (not only below `below`) and under the item cap."""
        while (
            self.run.deload_prev is None
            and self._goal_items()
            and self._seconds(draft, idx) < self.tf.target * self.budget
            and len(draft.sessions[idx].items) < self.cap
        ):
            draft, added = self._add_item(draft, idx, self._goal_items())
            if not added:
                break
        return draft

    # --- helpers --------------------------------------------------------------------------

    def _seconds(self, draft: PlanDraft, idx: int) -> float:
        return session_seconds(
            draft.sessions[idx].items,
            self.ctx.catalogue,
            self.ctx.rules,
            self.ctx.request.max_session_min,
        )

    def _with(self, draft: PlanDraft, idx: int, items: list[PlanItem]) -> PlanDraft:
        fixed = [it.model_copy(update={"order": k}) for k, it in enumerate(items)]
        return draft.model_copy(update={"sessions": [
            s.model_copy(update={"items": fixed}) if i == idx else s
            for i, s in enumerate(draft.sessions)
        ]})  # fmt: skip

    def _fits(self, draft: PlanDraft, idx: int) -> bool:
        if self._seconds(draft, idx) > self.budget:
            return False
        volume = weekly_volume(draft.sessions, self.run.rctx)
        if not all(v <= volume_maximum(self.run.rctx, m) + 1e-9 for m, v in volume.items()):
            return False
        return self._unmet(draft) <= self.unmet_before

    def _reasons(self, it: PlanItem) -> list[Reason]:
        return _dedupe([*it.reasons, Reason(code=self.tf.reason_code)])

    # --- 1. sets, role by role ------------------------------------------------------------

    def _fill_sets(
        self, draft: PlanDraft, idx: int, role: str, target: float | None = None
    ) -> PlanDraft:
        target = self.tf.target * self.budget if target is None else target
        changed = True
        while changed:  # one set per item per round, until full or nothing fits
            changed = False
            for k in range(len(draft.sessions[idx].items)):
                if self._seconds(draft, idx) >= target:
                    return draft
                it = draft.sessions[idx].items[k]
                if it.role != role or not it.dosing_profile or trims_of(it.reasons):
                    continue
                if held_sets(it):
                    continue  # 0.4.1: kept at maintenance on purpose
                dose = dose_for(self.run.rctx, it.dosing_profile, it.slot_pattern)
                if dose is None or it.sets + 1 > sets_range(dose, it.role, self.run.modifier).max:
                    continue
                items = list(draft.sessions[idx].items)
                items[k] = it.model_copy(update={"sets": it.sets + 1, "reasons": self._reasons(it)})
                trial = self._with(draft, idx, items)
                if self._fits(trial, idx):
                    draft, changed = trial, True
                    self.actions.append(
                        f"+1 set {it.slot_id} ({it.exercise_id}), session {idx + 1}"
                    )
        return draft

    def _keep_added(self, draft: PlanDraft) -> PlanDraft:
        """0.8.0 (§9): the accessories the fill added last week stay in the block's deload week
        with their sets scaled like the others; nothing new is added."""
        prev = self.run.deload_prev
        for idx in range(len(draft.sessions)):
            session = draft.sessions[idx]
            mark = f"{session.template}F"
            for sid, old in prev.items.items():
                added = sid.startswith(mark) and sid[len(mark) :].isdigit()
                if not added or old.role != "accessory" or old.dosing_profile is None:
                    continue
                items = list(draft.sessions[idx].items)
                if len(items) >= self.cap or old.exercise_id in {it.exercise_id for it in items}:
                    continue
                slot = Slot(id=sid, pattern=old.slot_pattern, role=Role.accessory,
                            dosing=old.dosing_profile)  # fmt: skip
                item = self._new_item(slot, session.template, len(items), {old.exercise_id})
                if item is None:
                    continue
                fin = next((i for i, it in enumerate(items) if it.role == "finisher"), len(items))
                trial = self._with(draft, idx, [*items[:fin], item, *items[fin:]])
                if self._fits(trial, idx):
                    draft = trial
                    self.actions.append(f"kept {item.exercise_id}, session {idx + 1}")
                else:
                    self.run.used.pop(item.exercise_id, None)
        return draft

    # --- 2. a new accessory -----------------------------------------------------------------

    def _add_item(self, draft: PlanDraft, idx: int, options=None) -> tuple[PlanDraft, bool]:
        session = draft.sessions[idx]
        items = list(session.items)
        have = {it.pattern for it in items if it.role != "finisher"}
        taken = {it.slot_id for s in draft.sessions for it in s.items}
        here = {it.exercise_id for it in items}
        if options is None:
            options = [*self._goal_items(), *self.tf.new_items]
            if self.ctx.rules.templates.region_of(session.template) is not None:
                options += list(self.tf.split_new_items)  # 0.7.0 (§3.5)
        light = self.ctx.rules.recovery.sport_day_light
        light_lower = (
            {p.value for p in light.lower_patterns}
            if light is not None and session.template in self.run.light
            else set()
        )  # 0.5.1: no leg item is added the day before the key sport day
        count = Counter(it.pattern for it in items if it.role != "finisher")
        for option in options:
            pattern = option.pattern.value
            ids = set(getattr(option, "ids", ()))
            again = getattr(option, "repeat", False) and count[pattern] < 2  # 0.7.0
            if (pattern in have and not again) or (ids and ids & here) or pattern in light_lower:
                continue
            if not self.ctx.rules.templates.allows(session.template, pattern):
                continue  # 0.7.0 (§3.5): an upper session takes no core, a lower no shoulder
            sid = self._added_id(session.template, pattern, taken)
            slot = Slot(id=sid, pattern=option.pattern, role=Role.accessory, dosing=option.dosing)
            item = self._new_item(slot, session.template, len(items), ids)
            if item is None:
                continue
            if item.exercise_id in here:  # a repeat is another exercise of the pattern
                self.run.used.pop(item.exercise_id, None)
                continue
            fin = [i for i, it in enumerate(items) if it.role == "finisher"]
            at = fin[0] if fin else len(items)
            trial = self._with(draft, idx, [*items[:at], item, *items[at:]])
            if self._fits(trial, idx):
                self.actions.append(f"added {item.exercise_id} ({pattern}), session {idx + 1}")
                return trial, True
            self.run.used.pop(item.exercise_id, None)
        return draft, False

    def _added_id(self, template: str, pattern: str, taken: set[str]) -> str:
        """The added slot's id: the one that had this pattern last week (0.8.0: so its exercise
        stays and progresses), else the next free number not used for another pattern then."""
        prev = self.run.kept_prev
        last = prev.items if prev is not None else {}
        n = 1
        free: str | None = None
        while free is None or f"{template}F{n}" in last:
            sid = f"{template}F{n}"
            if sid not in taken:
                if sid in last and last[sid].slot_pattern == pattern:
                    return sid
                if sid not in last and free is None:
                    free = sid
            n += 1
        return free

    def _goal_items(self) -> list:
        """0.5.0: the goal's own time-fill items (goals.yaml `fill_items`), tried first."""
        st = self.ctx.strategy
        goal = self.ctx.rules.goals.get(getattr(st, "goal_id", None)) if st else None
        return list(goal.fill_items) if goal is not None else []

    def _new_item(
        self, slot: Slot, template: str, order: int, ids: set[str] | None = None
    ) -> PlanItem | None:
        """Chosen and dosed like a template slot (§10 filters, the strategy's filters, the
        climbing / running day rules, progression from the logs). 0.5.0 `ids`: only these
        exercises (a goal's fill item), never a grip-heavy one the day before a climbing day."""
        run = self.run
        warnings = len(run.warnings)
        if dose_for(run.rctx, slot.dosing, slot.pattern.value) is None:
            return None
        if ids and run.layout is not None:
            run.layout.restrict[slot.id] = [("goal.fill_items", Match(ids=tuple(sorted(ids))))]
        pick = _Pick(template=template, slot=slot, slot_index=order)
        ok = run._fill(pick)
        del run.warnings[warnings:]  # a fill that finds nothing is not a plan warning
        if not ok or pick.item is None:
            return None
        it = pick.item
        grip = self.ctx.rules.recovery.climbing_day.grip_heavy
        ex = self.ctx.catalogue.get(it.exercise_id)
        if ids and (
            it.exercise_id not in ids
            or (
                grip is not None
                and template in run.before_climb
                and set(ex.muscles.primary) & set(grip.primary_muscles)
            )
        ):
            run.used.pop(it.exercise_id, None)
            return None
        if it.sets < self.tf.new_item_min_sets:
            dose = dose_for(run.rctx, it.dosing_profile, it.slot_pattern)
            top = sets_range(dose, it.role, run.modifier).max
            if run.modifier is not None and run.deload_prev is None:
                # a lighter week: no new item rather than one set
                run.used.pop(it.exercise_id, None)
                return None
            sets = min(top, self.tf.new_item_min_sets)  # 0.8.0: one in a block's deload week
            it = it.model_copy(update={"sets": max(it.sets, sets)})
        return it.model_copy(update={"order": order, "reasons": self._reasons(it)})
