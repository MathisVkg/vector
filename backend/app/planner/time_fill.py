"""Time fill (rules §4.2, 0.3.1; strategist plans): use the time the person gave.

A session below `below` × max_session_min first gets one more set at a time on its items, role
by role (`set_roles`: mains, then secondaries, then accessories), within the §5 set ranges,
until `target` × max_session_min. Only when it is still below `below`, and under the item cap,
a new accessory is added (a `new_items` pattern not yet in the session), chosen and dosed by the
RulePlanner like a template slot, with at least `new_item_min_sets` sets: no one-set extras.

Never past the time budget or a §6 volume cap, never undoes a trim (time budget, volume limit,
stall). Changed and added items carry the `time_fill` reason code.
"""

from app.planner.base import PlanContext
from app.planner.rule_planner import _dedupe, _Pick, _Run, held_sets
from app.plans.schema import PlanDraft, PlanItem, Reason
from app.rules.models import Match, Role, Slot
from app.validator.rules_math import (
    dose_for,
    session_seconds,
    sets_range,
    trims_of,
    volume_lines,
    volume_maximum,
    weekly_volume,
)


def refresh_estimates(draft: PlanDraft, ctx: PlanContext, run: _Run) -> PlanDraft:
    sessions = [
        s.model_copy(
            update={
                "estimated_min": round(
                    session_seconds(s.items, ctx.catalogue, ctx.rules, ctx.request.max_session_min)
                    / 60,
                    1,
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
        self.cap = ctx.rules.session.max_items_per_session
        self.budget = ctx.request.max_session_min * 60
        self.actions: list[str] = []

    def fill(self, draft: PlanDraft) -> PlanDraft:
        for idx in range(len(draft.sessions)):
            if self._seconds(draft, idx) >= self.tf.below * self.budget:
                draft = self._fill_goal_items(draft, idx)
                continue
            for role in self.tf.set_roles:
                draft = self._fill_sets(draft, idx, role.value)
                if self._seconds(draft, idx) >= self.tf.target * self.budget:
                    break
            while (
                self._seconds(draft, idx) < self.tf.below * self.budget
                and len(draft.sessions[idx].items) < self.cap
            ):
                draft, added = self._add_item(draft, idx)
                if not added:
                    break
            draft = self._fill_goal_items(draft, idx)
        return refresh_estimates(draft, self.ctx, self.run)

    def _fill_goal_items(self, draft: PlanDraft, idx: int) -> PlanDraft:
        """0.5.0: the goal's own items ("when time allows", e.g. wrist work) while the session
        is below `target` (not only below `below`) and under the item cap."""
        while (
            self._goal_items()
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
        return all(v <= volume_maximum(self.run.rctx, m) + 1e-9 for m, v in volume.items())

    def _reasons(self, it: PlanItem) -> list[Reason]:
        return _dedupe([*it.reasons, Reason(code=self.tf.reason_code)])

    # --- 1. sets, role by role ------------------------------------------------------------

    def _fill_sets(self, draft: PlanDraft, idx: int, role: str) -> PlanDraft:
        changed = True
        while changed:  # one set per item per round, until full or nothing fits
            changed = False
            for k in range(len(draft.sessions[idx].items)):
                if self._seconds(draft, idx) >= self.tf.target * self.budget:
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

    # --- 2. a new accessory -----------------------------------------------------------------

    def _add_item(self, draft: PlanDraft, idx: int, options=None) -> tuple[PlanDraft, bool]:
        session = draft.sessions[idx]
        items = list(session.items)
        have = {it.pattern for it in items if it.role != "finisher"}
        taken = {it.slot_id for s in draft.sessions for it in s.items}
        here = {it.exercise_id for it in items}
        if options is None:
            options = [*self._goal_items(), *self.tf.new_items]
        light = self.ctx.rules.recovery.sport_day_light
        light_lower = (
            {p.value for p in light.lower_patterns}
            if light is not None and session.template in self.run.light
            else set()
        )  # 0.5.1: no leg item is added the day before the key sport day
        for option in options:
            pattern = option.pattern.value
            ids = set(getattr(option, "ids", ()))
            if pattern in have or (ids and ids & here) or pattern in light_lower:
                continue
            n = 1
            while f"{session.template}F{n}" in taken:
                n += 1
            slot = Slot(id=f"{session.template}F{n}", pattern=option.pattern, role=Role.accessory,
                        dosing=option.dosing)  # fmt: skip
            item = self._new_item(slot, session.template, len(items), ids)
            if item is None:
                continue
            fin = [i for i, it in enumerate(items) if it.role == "finisher"]
            at = fin[0] if fin else len(items)
            trial = self._with(draft, idx, [*items[:at], item, *items[at:]])
            if self._fits(trial, idx):
                self.actions.append(f"added {item.exercise_id} ({pattern}), session {idx + 1}")
                return trial, True
            self.run.used.pop(item.exercise_id, None)
        return draft, False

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
            if run.modifier is not None:  # a lighter week: no new item rather than one set
                run.used.pop(it.exercise_id, None)
                return None
            it = it.model_copy(update={"sets": self.tf.new_item_min_sets})
        return it.model_copy(update={"order": order, "reasons": self._reasons(it)})
