"""RulePlanner: a deterministic weekly plan from the rules, the catalogue, the profile and the
active setup (rules §3–§11). No LLM. Every step notes its spec section.

Extension points (not in v0.1, see the TASK-007 report): progression from set logs (§8.1–8.4,
`PlanItem.load_kg`), pain flags from logs (`PlanContext.pain_flagged`), climbing days from
activity logs (§7), the optional climbing forearm accessory (no exercise in the catalogue yet).
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta

from app.exercises.models import Exercise
from app.planner import progression, scoring
from app.planner.base import PlanContext, PlanRejected, check_days
from app.plans.schema import (
    WEEKDAYS,
    Candidate,
    LoadHint,
    PlanDraft,
    PlanInputs,
    PlanItem,
    PlanSession,
    PlanWarning,
    Reason,
    RemovedSlot,
    VolumeLine,
    WeekModifier,
)
from app.rules.models import Dose, GoalMode, Role, Slot
from app.validator.rules_math import (
    RuleContext,
    achievable_loads,
    ctx_min_sets,
    dose_for,
    exclusion,
    scale_sets,
    session_seconds,
    sets_range,
    volume_lines,
    volume_maximum,
    weekly_volume,
)

ROLE_ORDER = {"main": 0, "secondary": 1, "accessory": 2, "finisher": 3}
BLOCK_OF_ROLE = {"main": "main", "secondary": "main", "accessory": "accessory"}
FINISHER_INTERVAL = "intervals"  # session.yaml finisher.formats: 30 s work / 30 s rest


@dataclass
class _Pick:
    """A slot being planned (one per template session and slot id)."""

    template: str
    slot: Slot
    slot_index: int
    item: PlanItem | None = None
    dose: Dose | None = None
    trimmed: bool = False  # §4 reduction order touched it
    reasons: list[Reason] = field(default_factory=list)
    prescription: "progression.Prescription | None" = None  # §8 from the logs


class RulePlanner:
    name = "rule"

    def plan_week(self, ctx: PlanContext) -> PlanDraft:
        return _Run(ctx).build()


class _Run:
    def __init__(self, ctx: PlanContext) -> None:
        self.ctx = ctx
        self.rules = ctx.rules
        req = ctx.request
        self.mode = GoalMode(req.goal_mode)
        self.level = ctx.profile.level
        self.rctx = RuleContext(
            rules=ctx.rules,
            catalogue=ctx.catalogue,
            goal_mode=self.mode,
            level=self.level,
            sessions_per_week=req.sessions_per_week,
            max_session_min=req.max_session_min,
            capabilities=ctx.capabilities,
            limitations=dict(ctx.limitations),
            pain_flagged=ctx.pain_flagged,
        )
        self.warnings: list[PlanWarning] = []
        self.used: dict[str, str] = {}  # exercise id -> slot id (no duplicates in a week)
        self.exercises = sorted(ctx.catalogue.exercises, key=lambda e: e.id)

    # --- 1. template and layout (§3, §7) ---------------------------------------------------

    def build(self) -> PlanDraft:
        req = self.ctx.request
        days = check_days(self.rules, req.sessions_per_week, req.days)
        layout = self.rules.templates.weekly_layouts[req.sessions_per_week]
        layout_week = self._layout_week(len(layout.weeks))
        order = list(layout.weeks[layout_week])
        templates = self.rules.templates.resolved(self.mode)
        order = self._climbing_days(order, days, templates)
        self.multiplicity = Counter(order)
        self.modifier = self._modifier()

        picks = [
            _Pick(template=name, slot=slot, slot_index=i)
            for name in dict.fromkeys(order)
            for i, slot in enumerate(templates[name])
        ]
        removed: dict[str, list[RemovedSlot]] = {name: [] for name in self.multiplicity}

        # 2–7. choose and dose every non-finisher slot, mains first (they matter most)
        for pick in sorted(
            (p for p in picks if p.slot.role is not Role.finisher),
            key=lambda p: (ROLE_ORDER[p.slot.role.value], order.index(p.template), p.slot_index),
        ):
            if not self._fill(pick):
                removed[pick.template].append(
                    RemovedSlot(
                        slot_id=pick.slot.id, pattern=pick.slot.pattern.value, reason="no_candidate"
                    )
                )

        # 10. weekly volume maximum (§6): trim sets within the §5 ranges
        self._trim_volume(picks)

        # 8–9. finisher and time budget, per template session (§4, §4.1)
        for name in self.multiplicity:
            mine = [p for p in picks if p.template == name]
            self._finisher(name, mine, removed[name])
            self._time_budget(name, mine, removed[name])

        sessions = self._sessions(order, days, picks, removed)
        volume = self._volume(sessions)
        caps_inputs = PlanInputs(
            goal_mode=self.mode.value,
            level=self.level.value,
            sessions_per_week=req.sessions_per_week,
            max_session_min=req.max_session_min,
            finisher=self.ctx.profile.finisher,
            days=list(days),
            layout_week=layout_week,
            days_since_last_session=req.days_since_last_session,
            limitations=dict(sorted(self.ctx.limitations.items())),
            prefs=dict(sorted(self.ctx.prefs.items())),
            pain_flagged=sorted(self.ctx.pain_flagged),
            climbing_days=sorted(
                c
                for c in self.ctx.log.climbing_days
                if req.week_start - timedelta(days=1) <= c <= req.week_start + timedelta(days=7)
            ),
            setup_id=self.ctx.setup_id,
            capabilities=self.ctx.capabilities,
        )
        return PlanDraft(
            week_start=req.week_start,
            planner=RulePlanner.name,
            rules_version=self.rules.version,
            rules_hash=self.rules.content_hash,
            catalogue_hash=self.ctx.catalogue.content_hash,
            inputs=caps_inputs,
            modifier=self.modifier,
            sessions=sessions,
            volume=volume,
            warnings=self.warnings,
        )

    def _climbing_days(self, order: list[str], days, templates) -> list[str]:
        """§7: a climbing day (logged or planned) the day before, of or after a session whose
        template has a `v_pull` main → that session uses Session B (no `v_pull`)."""
        rule = self.rules.recovery.climbing_day
        climbing = self.ctx.log.climbing_days
        alt = rule.alternative_session
        if not climbing or alt not in templates:
            return order

        def avoided(name: str) -> bool:
            return any(
                s.pattern == rule.avoid.pattern and s.role == rule.avoid.role
                for s in templates[name]
            )

        if avoided(alt):
            return order
        out = list(order)
        for i, (name, day) in enumerate(zip(order, days, strict=True)):
            when = self.ctx.request.week_start + timedelta(days=WEEKDAYS.index(day))
            near = any(abs((c - when).days) <= rule.days_around for c in climbing)
            if near and avoided(name):
                out[i] = alt
                self.warnings.append(
                    PlanWarning(code="climbing_day_session", params={"day": day, "session": alt})
                )
        return out

    def _layout_week(self, weeks: int) -> int:
        """Alternate A/B/A and B/A/B (§3.2) when last week had a plan."""
        prev = self._previous_week()
        return (prev.layout_week + 1) % weeks if prev is not None else 0

    def _previous_week(self):
        week = self.ctx.request.week_start - timedelta(days=7)
        return next((p for p in self.ctx.previous if p.week_start == week), None)

    # --- §9 week modifier ------------------------------------------------------------------

    def _modifier(self) -> WeekModifier | None:
        deload = self.rules.deload
        bands = deload.return_after_break.bands
        reason = deload.return_after_break.reason_code or "return_from_break"
        req = self.ctx.request
        prev_week = self._previous_week()
        days = req.days_since_last_session
        if days is None:
            if not self.ctx.previous:
                band_index = len(bands) - 1  # unknown on the very first plan: > 20 days
                days_known = None
            elif prev_week is not None:
                band_index, days_known = 0, 0  # trained last week: normal
            else:
                newest = self.ctx.previous[0]
                first_day = req.week_start + timedelta(days=WEEKDAYS.index(req.days[0]))
                days_known = (first_day - newest.last_session_date).days
                band_index = _band_for(bands, days_known)
        else:
            band_index = _band_for(bands, days)
        week_index = 0
        # Continue a multi-week return (e.g. week 2 at -20 %) when last week started one.
        if bands[band_index].weeks == () and prev_week and prev_week.modifier is not None:
            pm = prev_week.modifier
            if pm.kind == "return_from_break" and pm.break_band is not None:
                nxt = (pm.break_week or 0) + 1
                if nxt < len(bands[pm.break_band].weeks):
                    band_index, week_index = pm.break_band, nxt
        weeks = bands[band_index].weeks
        if week_index < len(weeks):
            w = weeks[week_index]
            return WeekModifier(
                kind="return_from_break",
                reason_code=reason,
                sets_factor=w.sets_factor,
                rir_delta=w.rir_delta,
                break_band=band_index,
                break_week=week_index,
            )
        # Reactive deload (§8.4 high effort → §9): effort ≥ 9 on 2 sessions in the last week.
        if self._high_effort_week():
            return WeekModifier(
                kind="deload_week",
                reason_code=deload.reactive.reason_code or "deload_week",
                sets_factor=deload.scheduled.sets_factor,  # reactive: same_as scheduled
                rir_fixed=deload.scheduled.rir,
            )
        # Scheduled deload: every n-th consecutive planned week.
        streak = self._streak_of_weeks()
        if (streak + 1) % deload.scheduled.every_n_weeks == 0:
            return WeekModifier(
                kind="deload_week",
                reason_code=deload.scheduled.reason_code or "deload_week",
                sets_factor=deload.scheduled.sets_factor,
                rir_fixed=deload.scheduled.rir,
            )
        return None

    def _high_effort_week(self) -> bool:
        """progression.yaml stall `high_effort`: effort ≥ N logged on M sessions of the week
        before this plan."""
        trigger = next(
            (s.trigger for s in self.rules.progression.stalls if s.trigger.effort_at_least),
            None,
        )
        if trigger is None or not self.ctx.log.efforts:
            return False
        start = self.ctx.request.week_start - timedelta(days=7)
        hard = [
            d
            for d, effort in self.ctx.log.efforts
            if start <= d < self.ctx.request.week_start
            and effort is not None
            and effort >= trigger.effort_at_least
        ]
        return len(hard) >= (trigger.sessions_in_week or 1)

    def _streak_of_weeks(self) -> int:
        """Consecutive weeks with an active plan right before this one."""
        streak, week = 0, self.ctx.request.week_start
        for prev in self.ctx.previous:
            if prev.week_start != week - timedelta(days=7):
                break
            streak, week = streak + 1, prev.week_start
        return streak

    # --- 2–7. candidates, fallback, scoring, dose ------------------------------------------

    def _fill(self, pick: _Pick) -> bool:
        slot = pick.slot
        dose = dose_for(self.rctx, slot.dosing) if slot.dosing else None
        if dose is None:
            raise PlanRejected("no_dose", "error.no_dose", {"slot": slot.id})
        patterns = [
            slot.pattern.value,
            *self.rules.selection.slot_fallbacks.chain(slot.pattern.value),
        ]
        for i, pattern in enumerate(patterns):
            ranked, joints = self._rank(pick, pattern, dose)
            if not ranked:
                continue
            best_ex, _ = ranked[0]
            pick.dose = dose
            # §8 progression from the logs (may move up the ladder to a harder variant)
            pick.prescription = self._prescribe(best_ex, pattern, dose)
            if pick.prescription.exercise.id != best_ex.id:
                best_ex = pick.prescription.exercise
                if all(e.id != best_ex.id for e, _ in ranked):
                    ranked = [(best_ex, self._candidate(pick, best_ex)), *ranked[:-1]]
            if i > 0:
                pick.reasons.append(
                    Reason(
                        code=self.rules.selection.slot_fallbacks.reason_code or "pattern_fallback",
                        params={"from": slot.pattern.value, "to": pattern},
                    )
                )
            for joint in sorted(joints):
                pick.reasons.append(Reason(code="joint_friendly", params={"joint": joint}))
            pick.item = self._item(pick, best_ex, pattern, dose, ranked)
            self.used[best_ex.id] = slot.id
            return True
        self.warnings.append(
            PlanWarning(
                code="no_candidate", params={"slot": slot.id, "pattern": slot.pattern.value}
            )
        )
        return False

    def _rank(self, pick: _Pick, pattern: str, dose: Dose):
        """Candidates passing the §10.1 filters, best first, and the joints whose limitation
        removed otherwise possible candidates."""
        passing: list[Exercise] = []
        joints: set[str] = set()
        for ex in self.exercises:
            why = exclusion(ex, pattern, self.rctx, dose)
            if why is None:
                passing.append(ex)
            elif why.startswith("joint:"):
                joints.add(why.split(":", 1)[1])
        if not passing:
            return [], joints
        free = [e for e in passing if self.used.get(e.id, pick.slot.id) == pick.slot.id]
        if free:
            passing = free
        else:
            self.warnings.append(
                PlanWarning(code="duplicate_exercise", params={"slot": pick.slot.id})
            )
        liked = [e for e in passing if self.ctx.prefs.get(e.id) != "dislike"]
        if liked:
            passing = liked
        else:
            self.warnings.append(PlanWarning(code="disliked_used", params={"slot": pick.slot.id}))
        history = self._history(pick.slot.id)
        # §7 pain flag: the slot's last exercise hurt → a substitute with lower joint stress
        flagged = history.previous_exercise
        if flagged in self.ctx.pain_flagged and (old := self.ctx.catalogue.get(flagged)):
            gentler = [e for e in passing if _stress(e) < _stress(old)]
            if gentler:
                passing = gentler
            code = self.rules.recovery.pain_flag.reason_code or "pain_substitute"
            if Reason(code=code) not in pick.reasons:
                pick.reasons.append(Reason(code=code))
        scored = [(ex, *self._score(pick, ex, history)) for ex in passing]
        scored.sort(key=lambda t: (-t[2], t[0].id))
        top = self.rules.selection.scoring.candidates_per_slot
        ranked = [
            (
                ex,
                Candidate(exercise_id=ex.id, score=s, parts={k: round(v, 3) for k, v in p.items()}),
            )
            for ex, p, s in scored[:top]
        ]
        return ranked, joints

    def _score(self, pick: _Pick, ex: Exercise, history: scoring.SlotHistory):
        role = pick.slot.role.value
        block_max = self.rules.progression.blocks.main_exercise_weeks.max
        parts = {
            "load_fit": scoring.load_fit(ex, role, self.level, self.ctx.capabilities, self.rules),
            "continuity": scoring.continuity(ex, role, history, block_max),
            "variety": scoring.variety(ex, role, history),
            "preference": scoring.preference(ex, self.ctx.prefs),
            "time_cost": scoring.time_cost(ex, self.ctx.request.max_session_min),
        }
        return parts, scoring.weighted(parts, self.rules)

    def _candidate(self, pick: _Pick, ex: Exercise) -> Candidate:
        parts, score = self._score(pick, ex, self._history(pick.slot.id))
        return Candidate(
            exercise_id=ex.id, score=score, parts={k: round(v, 3) for k, v in parts.items()}
        )

    # --- §8 progression from logs ---------------------------------------------------------

    def _prescribe(self, ex: Exercise, pattern: str, dose: Dose) -> progression.Prescription:
        return progression.prescribe(
            ex,
            dose.reps,
            self.ctx.log.last(ex.id),
            achievable_loads(self.ctx.capabilities, ex.load),
            self.rules,
            self.modifier,
            harder=lambda cur: self._harder(cur, pattern, dose),
            load_steps_delta=self._break_load_steps(),
        )

    def _harder(self, ex: Exercise, pattern: str, dose: Dose) -> Exercise | None:
        """§8.2 skip rule: the next harder rung the setup allows (status, equipment, support,
        level cap, limitations, pain, not used in another slot); a jump of more than
        `max_difficulty_jump` means staying on the current exercise's rungs."""
        skip = self.rules.progression.ladder_skip
        seen: set[str] = {ex.id}
        nxt = self.ctx.catalogue.get(ex.harder) if ex.harder else None
        while nxt is not None and nxt.id not in seen:
            seen.add(nxt.id)
            possible = exclusion(nxt, pattern, self.rctx, dose) is None and self.used.get(
                nxt.id
            ) in (None,)
            if possible:
                return nxt if nxt.difficulty <= ex.difficulty + skip.max_difficulty_jump else None
            if not skip.skip_unavailable:
                return None
            nxt = self.ctx.catalogue.get(nxt.harder) if nxt.harder else None
        return None

    def _break_load_steps(self) -> int:
        """§9: the first week back after a long break is one load step lighter."""
        mod = self.modifier
        if mod is None or mod.kind != "return_from_break" or mod.break_band is None:
            return 0
        weeks = self.rules.deload.return_after_break.bands[mod.break_band].weeks
        week = mod.break_week or 0
        return weeks[week].load_increment_delta if week < len(weeks) else 0

    def _history(self, slot_id: str) -> scoring.SlotHistory:
        prev = self.ctx.previous
        previous_exercise = prev[0].slots.get(slot_id) if prev else None
        streak = 0
        for p in prev:
            if previous_exercise is not None and p.slots.get(slot_id) == previous_exercise:
                streak += 1
            else:
                break
        lookback = self.rules.selection.scoring.variety_lookback_weeks
        since = self.ctx.request.week_start - timedelta(weeks=lookback)
        recent = frozenset(e for p in prev if p.week_start >= since for e in p.exercises)
        return scoring.SlotHistory(previous_exercise, streak, recent)

    def _item(self, pick: _Pick, ex: Exercise, pattern: str, dose: Dose, ranked) -> PlanItem:
        role = pick.slot.role.value
        # 6. fixed picks within the §5 ranges: top of the set range for main and secondary,
        # bottom for accessories; the rep / second range as given; rest = lower bound.
        sets = dose.sets.max if role in ("main", "secondary") else dose.sets.min
        mod = self.modifier
        if mod is not None:
            sets = scale_sets(sets, mod.sets_factor, role)
        rir = _rir(dose, mod)
        seconds = ex.measure == "seconds"
        loads = achievable_loads(self.ctx.capabilities, ex.load)
        history = self._history(pick.slot.id)
        reasons = [Reason(code="fits_equipment"), *pick.reasons]
        chosen = next((c for e, c in ranked if e.id == ex.id), None)
        if role == "main" and chosen is not None and chosen.parts.get("continuity", 0) > 0:
            reasons.append(Reason(code="continuity_block"))
        if role == "accessory" and history.previous_exercise not in (None, ex.id):
            reasons.append(Reason(code="variety_rotation"))
        reasons += self._mode_reasons(pick.slot)
        if mod is not None:
            reasons.append(Reason(code=mod.reason_code))
        # §8 progression from the logs: rep range (ladder rungs), load, target, stall set
        rx = (
            pick.prescription
            if pick.prescription and pick.prescription.exercise.id == ex.id
            else None
        )
        reps = dose.reps
        load_kg = None
        state = None
        if rx is not None:
            reps = rx.reps or dose.reps
            load_kg = rx.load_kg
            state = rx.progression
            if rx.sets_delta:
                sets = max(ctx_min_sets(role), sets + rx.sets_delta)
            reasons += rx.reasons
        return PlanItem(
            block=BLOCK_OF_ROLE[role],
            order=pick.slot_index,
            slot_id=pick.slot.id,
            slot_pattern=pick.slot.pattern.value,
            pattern=pattern,
            role=role,
            dosing_profile=pick.slot.dosing,
            exercise_id=ex.id,
            sets=sets,
            reps_min=None if seconds else reps.min,
            reps_max=None if seconds else reps.max,
            seconds_min=dose.seconds.min if seconds else None,
            seconds_max=dose.seconds.max if seconds else None,
            rir_min=rir[0],
            rir_max=rir[1],
            rest_sec=dose.rest.min,
            load_kg=load_kg,
            load_hint=LoadHint(load_type=ex.load, loads_kg=list(loads)) if loads else None,
            progression=state,
            reasons=_dedupe(reasons),
            candidates=[c for _, c in ranked],
        )

    def _mode_reasons(self, slot: Slot) -> list[Reason]:
        if self.mode is not GoalMode.climbing_complement:
            return []
        mods = self.rules.templates.climbing_complement
        out = [
            Reason(code=c.reason_code)
            for c in mods.slot_changes
            if c.slot == slot.id and c.reason_code
        ]
        out += [
            Reason(code=a.reason_code)
            for a in mods.added_slots
            if a.slot.id == slot.id and a.reason_code
        ]
        if slot.pattern.value == "shoulder" or slot.pattern in mods.push_patterns:
            out.append(Reason(code="climbing_antagonist"))
        return out

    # --- 10. volume maximum ----------------------------------------------------------------

    def _expanded(self, picks: list[_Pick]) -> list[PlanSession]:
        """Pseudo-sessions with the week's multiplicity, for volume counting."""
        out = []
        for name, n in self.multiplicity.items():
            items = [p.item for p in picks if p.template == name and p.item is not None]
            for _ in range(n):
                out.append(
                    PlanSession(
                        order=0,
                        date=self.ctx.request.week_start,
                        weekday="mon",
                        template=name,
                        estimated_min=0,
                        items=items,
                    )
                )
        return out

    def _trim_volume(self, picks: list[_Pick]) -> None:
        while True:
            volume = weekly_volume(self._expanded(picks), self.rctx)
            over = sorted(
                (
                    (v - volume_maximum(self.rctx, m), m)
                    for m, v in volume.items()
                    if v > volume_maximum(self.rctx, m) + 1e-9
                ),
                key=lambda t: (-t[0], t[1]),
            )
            if not over:
                return
            muscle = over[0][1]
            options = []
            for p in picks:
                if p.item is None or p.dose is None:
                    continue
                ex = self.ctx.catalogue.get(p.item.exercise_id)
                weight = (
                    1.0
                    if muscle in ex.muscles.primary
                    else (0.5 if muscle in ex.muscles.secondary else 0.0)
                )
                # within the range first; one set below it at most (reason volume_limit)
                low = sets_range(p.dose, p.item.role, self.modifier, trims=1).min
                if weight and p.item.sets > low:
                    options.append((ROLE_ORDER[p.item.role], weight, p))
            if not options:
                raise PlanRejected("volume", "error.volume_over_maximum", {"muscle": muscle})
            # accessories first, then secondary, mains last; the biggest contributor first
            options.sort(key=lambda t: (-t[0], -t[1], t[2].template, t[2].slot_index))
            p = options[0][2]
            p.item = p.item.model_copy(
                update={
                    "sets": p.item.sets - 1,
                    "reasons": _dedupe([*p.item.reasons, Reason(code="volume_limit")]),
                }
            )

    # --- 8. finisher (§4.1) ----------------------------------------------------------------

    def _finisher(self, template: str, picks: list[_Pick], removed: list[RemovedSlot]) -> None:
        slot_pick = next((p for p in picks if p.slot.role is Role.finisher), None)
        if slot_pick is None:
            return
        fin = self.rules.session.finisher
        setting = self.ctx.profile.finisher
        if setting == "auto":
            setting = fin.default_by_mode[self.mode].value
        slot = slot_pick.slot
        if setting == "off":
            removed.append(
                RemovedSlot(slot_id=slot.id, pattern=slot.pattern.value, reason="finisher_off")
            )
            return
        budget = self.ctx.request.max_session_min * 60
        used = self._seconds(picks)
        remaining = budget - used
        if setting == "auto" and remaining < fin.auto_min_remaining:
            removed.append(
                RemovedSlot(slot_id=slot.id, pattern=slot.pattern.value, reason="finisher_no_time")
            )
            return
        fmt = fin.formats.intervals
        interval = fmt.work + fmt.rest
        duration = min(fin.duration.max, max(fin.duration.min, remaining))
        rounds = max(fin.duration.min // interval, duration // interval)
        ranked, _ = self._rank(slot_pick, slot.pattern.value, dose=None)
        if not ranked:
            removed.append(
                RemovedSlot(slot_id=slot.id, pattern=slot.pattern.value, reason="no_candidate")
            )
            return
        ex = ranked[0][0]
        self.used[ex.id] = slot.id
        reasons = [Reason(code="fits_equipment")]
        slot_pick.item = PlanItem(
            block="finisher",
            order=slot_pick.slot_index,
            slot_id=slot.id,
            slot_pattern=slot.pattern.value,
            pattern=slot.pattern.value,
            role="finisher",
            dosing_profile=None,
            exercise_id=ex.id,
            sets=rounds,
            seconds_min=fmt.work,
            seconds_max=fmt.work,
            rest_sec=fmt.rest,
            load_hint=(
                LoadHint(load_type=ex.load, loads_kg=list(loads))
                if (loads := achievable_loads(self.ctx.capabilities, ex.load))
                else None
            ),
            reasons=reasons,
            candidates=[c for _, c in ranked],
        )

    def _seconds(self, picks: list[_Pick]) -> int:
        return session_seconds(
            (p.item for p in picks if p.item is not None), self.ctx.catalogue, self.rules
        )

    # --- 9. time budget (§4 reduction order) ----------------------------------------------

    def _time_budget(self, template: str, picks: list[_Pick], removed: list[RemovedSlot]) -> None:
        budget = self.ctx.request.max_session_min * 60
        for step in self.rules.session.reduction_order:
            if self._seconds(picks) <= budget:
                return
            if self.mode in step.not_in_modes:
                continue
            action = step.action
            if action == "reject":
                raise PlanRejected(
                    "time_budget",
                    step.message_key or "error.time_budget_too_short",
                    {
                        "template": template,
                        "max_session_min": str(self.ctx.request.max_session_min),
                    },
                )
            for p in picks:
                if p.item is None:
                    continue
                hit = (step.role is not None and p.item.role == step.role.value) or (
                    step.pattern is not None and p.item.slot_pattern == step.pattern.value
                )
                if not hit:
                    continue
                if action == "remove":
                    removed.append(
                        RemovedSlot(
                            slot_id=p.slot.id,
                            pattern=p.slot.pattern.value,
                            reason="time_budget_trim",
                        )
                    )
                    p.item = None
                    continue
                update: dict = {}
                if action == "rest_to_min" and p.dose and p.item.rest_sec > p.dose.rest.min:
                    update["rest_sec"] = p.dose.rest.min
                if action == "sets_delta" and step.delta is not None and p.dose:
                    trims = 1 + ("volume_limit" in {r.code for r in p.item.reasons})
                    floor = sets_range(p.dose, p.item.role, self.modifier, trims=trims).min
                    new = max(floor, p.item.sets + step.delta)
                    if new != p.item.sets:
                        update["sets"] = new
                if update:
                    p.trimmed = True
                    reason = step.reason_code or "time_budget_trim"
                    update["reasons"] = _dedupe([*p.item.reasons, Reason(code=reason)])
                    p.item = p.item.model_copy(update=update)
        if self._seconds(picks) > budget:  # the rules always end with reject; safety net
            raise PlanRejected("time_budget", "error.time_budget_too_short", {"template": template})

    # --- assembly --------------------------------------------------------------------------

    def _sessions(self, order, days, picks, removed) -> list[PlanSession]:
        sessions = []
        for i, (name, day) in enumerate(zip(order, days, strict=True)):
            items = sorted(
                (p.item for p in picks if p.template == name and p.item is not None),
                key=lambda it: it.order,
            )
            sessions.append(
                PlanSession(
                    order=i,
                    date=self.ctx.request.week_start + timedelta(days=WEEKDAYS.index(day)),
                    weekday=day,
                    template=name,
                    estimated_min=round(
                        session_seconds(items, self.ctx.catalogue, self.rules) / 60, 1
                    ),
                    items=[it.model_copy() for it in items],
                    removed=list(removed[name]),
                )
            )
        return sessions

    def _volume(self, sessions: list[PlanSession]) -> dict[str, VolumeLine]:
        lines = volume_lines(sessions, self.rctx)
        trained = {
            m
            for s in sessions
            for it in s.items
            if it.role != "finisher"
            for m in self.ctx.catalogue.get(it.exercise_id).muscles.primary
        }
        caps = self.rules.volume.mode_caps.get(self.mode, ())
        for muscle, line in lines.items():
            # muscles under a mode cap are low on purpose (e.g. climbing lats)
            capped = any(muscle in cap.muscles for cap in caps)
            if (
                muscle in trained
                and line.sets < line.minimum
                and self.modifier is None
                and not capped
            ):
                self.warnings.append(
                    PlanWarning(
                        code="volume_below_minimum",
                        params={
                            "muscle": muscle,
                            "sets": f"{line.sets:g}",
                            "minimum": str(line.minimum),
                        },
                    )
                )
        return lines


def _stress(ex: Exercise) -> int:
    """Total joint stress (§7 pain substitute: "lower joint stress")."""
    return sum(ex.joint_stress.values())


def _band_for(bands, days: int) -> int:
    for i, band in enumerate(bands):
        if days >= band.min_days and (band.max_days is None or days <= band.max_days):
            return i
    return len(bands) - 1


def _rir(dose: Dose, mod: WeekModifier | None) -> tuple[int, int]:
    if mod is not None and mod.rir_fixed is not None:
        return mod.rir_fixed, mod.rir_fixed
    delta = mod.rir_delta if mod else 0
    return dose.rir.min + delta, dose.rir.max + delta


def _dedupe(reasons: list[Reason]) -> list[Reason]:
    seen, out = set(), []
    for r in reasons:
        key = (r.code, tuple(sorted(r.params.items())))
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out
