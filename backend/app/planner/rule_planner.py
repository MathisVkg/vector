"""RulePlanner: a deterministic weekly plan from the rules, the catalogue, the profile and the
active setup (rules §3–§11). No LLM. Every step notes its spec section.

Extension points (not in v0.1, see the TASK-007 report): progression from set logs (§8.1–8.4,
`PlanItem.load_kg`), pain flags from logs (`PlanContext.pain_flagged`), climbing days from
activity logs (§7), the optional climbing forearm accessory (no exercise in the catalogue yet).
"""

import math
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from functools import cached_property

from app.exercises.models import Exercise
from app.planner import progression, scoring
from app.planner.base import PlanContext, PlanRejected, PreviousPlan, check_days, split_order
from app.plans.schema import (
    WEEKDAYS,
    Candidate,
    ItemTempo,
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
from app.rules.models import Dose, GoalMode, Match, Pattern, Role, Slot
from app.validator.emphasis import (
    LOWER_BODY,
    UPPER_BODY,
    Layout,
    active_presets,
    all_presets,
    blocked_sessions,
    light_sessions,
    sport_blocked_sessions,
    strategy_layout,
)
from app.validator.rules_math import (
    RuleContext,
    achievable_loads,
    ctx_min_sets,
    dose_for,
    exclusion,
    minimum_factor,
    scale_sets,
    session_seconds,
    sets_range,
    shown_minutes,
    strategy_variants,
    volume_lines,
    volume_maximum,
    weekly_volume,
)

ROLE_ORDER = {"main": 0, "secondary": 1, "accessory": 2, "finisher": 3}
NO_ONE_SET = 2  # 0.4.0: trims never leave a non-main item at one set (no one-set extras)
BLOCK_OF_ROLE = {"main": "main", "secondary": "main", "accessory": "accessory"}


MAINTENANCE = "maintenance_sets"  # 0.4.1: held at the minimum; no set is added (fill, high)
SPORT_DAY = "sport_day"  # 0.5.0: the day before a team / racket sport day (held too)
SPORT_DAY_LIGHT = "sport_day_light"  # 0.5.1: the day before the match / the long run
HARDER_VARIANT = "harder_variant"  # 0.5.0 strength dosing: light weights, a harder rung
LIGHT_TEMPO = "light_load_tempo"  # 0.5.0 strength dosing: light weights, no harder rung
USER_SWAP = "user_swap"  # 0.5.2: a swap carried over to the rest of the block
GOAL_FINISHER = "goal_finisher"  # 0.4.2: one of the goal's finishers (goals.yaml `finishers`)


def held_sets(it) -> bool:
    """An item kept at its minimum sets on purpose (legs at maintenance, 0.4.1; the day
    before a sport day, 0.5.0)."""
    return any(r.code in (MAINTENANCE, SPORT_DAY, SPORT_DAY_LIGHT) for r in it.reasons)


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
    light: bool = False  # 0.5.0 strength dosing: light weights, no harder rung (tempo note)
    emphasis: bool = False  # strategist: chosen or changed for the strategy (emphasis_swap)
    climbing_blocked: bool = False  # 0.3.1: left out the day before climbing
    kept: str | None = None  # 0.5.2: last block week's exercise, reused in this slot


@dataclass(frozen=True)
class _Rotation:
    """0.8.0 (§10.5): a slot a new block gives another exercise."""

    old: str
    new: str
    equipment: str | None  # the setup's unused equipment it brings in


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
            emphasis=tuple(ctx.strategy.emphasis) if ctx.strategy is not None else (),
            dosing_variants=strategy_variants(ctx.rules, ctx.strategy),
            time_factor=ctx.time_factor,
        )
        self.budget = self.rctx.time_budget  # 0.8.0 (§4.4): estimated seconds per session
        self.rotation: dict[str, _Rotation] = {}  # 0.8.0: slot id -> its new exercise
        self.rotation_notes: list[str] = []
        self.minutes = req.max_session_min
        self.short = ctx.rules.session.is_short(req.max_session_min)  # 0.4.0 short variants
        self.warnings: list[PlanWarning] = []
        self.used: dict[str, str] = {}  # exercise id -> slot id (no duplicates in a week)
        self.finishers: list[str] = []  # 0.4.2: the week's finishers so far (rotation)
        # TASK-016: where the §9 break decision came from (set by `_modifier`)
        self.break_source: dict | None = {"source": ctx.request.days_since_source, "days": None}
        self.slot_template: dict[str, str] = {}  # slot id -> template (0.4.1)
        self.picks: list[_Pick] = []
        self.exercises = sorted(ctx.catalogue.exercises, key=lambda e: e.id)
        # strategist mode (TASK-012, §17); all empty without a strategy
        self.strategy = ctx.strategy
        st = self.strategy
        self.presets = active_presets(self.rules, all_presets(st)) if st is not None else []
        # avoided (the user) and excluded (the goal, 0.4.0): never planned
        self.avoid: set[str] = (
            set(st.avoid_exercises) | set(st.excluded_exercises) if st is not None else set()
        )
        self.ladder_target: dict[str, str] = {}  # rung id -> preferred (target) id, 0.3.1
        self.not_yet: set[str] = set()  # 0.4.0: gated ladders: the target and the rungs above
        self.prefer: set[str] = (
            self._ladder_prefer(st.prefer_exercises) if st is not None else set()
        )
        # 0.4.0 goal profile: favoured ids (ladders on the user's rung) with their bonus,
        # weekly limits, and the difficulty offset for exercises without logs
        self.favour: dict[str, float] = {}
        self.limits: list[tuple[set[str], int]] = []
        self.difficulty_cap: int | None = None
        if st is not None:
            weights = self.rules.goals.favour_weights
            for f in st.favoured:
                ids = self._ladder_prefer([f.id], gate=f.gate) if f.ladder else {f.id}
                for i in ids:
                    self.favour[i] = max(self.favour.get(i, 0.0), weights.get(f.level, 0.0))
            self.limits = [(set(lim.ids), lim.max_per_week) for lim in st.limits]
            if st.difficulty_offset:
                cap = self.rules.selection.difficulty.cap_by_level[self.level]
                self.difficulty_cap = cap + st.difficulty_offset
        self.layout: Layout | None = None
        run_rule = self.rules.recovery.running_day
        self.plyo: set[str] = set(run_rule.plyo_exercises) if run_rule else set()
        self.before_climb: set[str] = set()  # templates the day before a climbing day
        self.before_run: set[str] = set()  # templates the day before a run
        self.before_sport: set[str] = set()  # 0.5.0: the day before a team / racket sport day
        self.light: set[str] = set()  # 0.5.1: templates the day before the key sport day
        self.sport_rule = (
            self.rules.recovery.sport_day(self.strategy.external_activity.type)
            if self.strategy is not None and self.strategy.external_activity is not None
            else None
        )
        self._best_fit = 0.0

    def _isolation_cap(self, picks: list[_Pick]) -> None:
        """0.5.1 (preset `isolation_volume_cap`): an isolation item of a capped muscle (triceps)
        is swapped for another muscle of the rotation (the one with the fewest weekly sets)
        when the week's other items already reach the middle of its §6 target band."""
        if self.layout is None:
            return
        caps = {m for _, p in self.presets for m in p.isolation_volume_cap}
        if not caps:
            return
        rotation = [m for _, p in self.presets for q in p.every_session
                    for r in q.rotate for m in r.muscles]  # fmt: skip
        level = self.rules.volume.levels[self.level]

        def weekly(skip: _Pick | None = None) -> Counter:
            out: Counter = Counter()
            for p in picks:
                if p is skip or p.item is None or p.item.role == "finisher":
                    continue
                ex = self.ctx.catalogue.get(p.item.exercise_id)
                n = p.item.sets * self.multiplicity[p.template]
                for m in ex.muscles.primary:
                    out[m] += n
                for m in ex.muscles.secondary:
                    out[m] += 0.5 * n
            return out

        for p in picks:
            if p.item is None or p.slot.pattern.value != "isolation":
                continue
            ex = self.ctx.catalogue.get(p.item.exercise_id)
            hit = set(ex.muscles.primary) & caps
            if not hit:
                continue
            volume = weekly(skip=p)
            middle = {m: (level.target.min + level.target.max)
                      * minimum_factor(self.rctx, m) // 2 for m in hit}  # fmt: skip
            if not all(volume[m] >= middle[m] for m in hit):
                continue
            others = sorted((m for m in dict.fromkeys(rotation) if m not in caps),
                            key=lambda m: (volume[m], rotation.index(m)))  # fmt: skip
            rules = self.layout.restrict.get(p.slot.id, [])
            old, used, why = p.item, self.used.pop(p.item.exercise_id, None), list(p.reasons)
            for m in others:
                self.layout.restrict[p.slot.id] = [
                    (key, Match(patterns=(Pattern.isolation,), muscles=(m,)))
                    if set(match.muscles) & caps else (key, match)
                    for key, match in rules
                ]  # fmt: skip
                p.item, p.reasons = None, []
                if self._fill(p):
                    self.layout.notes.append(
                        f"isolation_volume_cap: {p.slot.id} {old.exercise_id} -> "
                        f"{p.item.exercise_id} ({', '.join(sorted(hit))} at "
                        f"{max(volume[m] for m in hit):g} sets)"
                    )
                    break
            else:  # nothing else fits: the capped item stays
                self.layout.restrict[p.slot.id] = rules
                p.item, p.reasons = old, why
                if used is not None:
                    self.used[old.exercise_id] = used

    def _light_args(self, days) -> dict:
        """0.5.1: the light / heavy sessions (recovery.yaml sport_day_light)."""
        act = self.strategy.external_activity if self.strategy is not None else None
        sport = act.type if act is not None else None
        dates = self.ctx.running_days if sport == "running" else self.ctx.sport_days
        light, heavy = light_sessions(self.rules, self.ctx.request.week_start, days, dates, sport)
        return {"light": light, "heavy": heavy}

    def _ladder_prefer(self, ids, gate: bool = False) -> set[str]:
        """0.3.1: a preferred exercise with easier rungs is planned on the fitting rung: the
        ladder's last logged rung (§8 moves it up from there), else the hardest rung up to the
        preferred one within `ladder_start_difficulty` for the level. The rung is preferred and
        notes its target (`ladder_target`). `gate` (0.4.0, e.g. first pull-up): without logs
        the rung is below the target, and the target and every rung above the chosen one are
        not planned (`not_yet`) until §8 progression reaches them."""
        cat = self.ctx.catalogue
        cap = self.rules.emphasis.ladder_start_difficulty.get(self.level)
        # a rung links down with `easier`, or the rung below links up with `harder`
        below = {e.harder: e.id for e in self.exercises if e.harder}
        out: set[str] = set()
        for pid in ids:
            target = cat.get(pid)
            chain, seen = [], set()
            ex = target
            while ex is not None and ex.id not in seen:
                seen.add(ex.id)
                chain.append(ex)
                down = ex.easier or below.get(ex.id)
                ex = cat.get(down) if down else None
            usable = [e for e in chain if e.id not in self.avoid
                      and exclusion(e, e.pattern, self.rctx) is None]  # fmt: skip
            if target is None or len(chain) == 1 or not usable:
                out.add(pid)
                continue
            logged = next((e for e in usable if self.ctx.log.last(e.id)), None)
            start = [e for e in usable if e.id != pid] if gate else usable
            fitting = [e for e in start if cap is None or e.difficulty <= cap]
            rung = logged or (fitting[0] if fitting else (start or usable)[-1])
            out.add(rung.id)
            if rung.id != pid:
                self.ladder_target[rung.id] = pid
            if gate:
                k = next(i for i, e in enumerate(chain) if e.id == rung.id)
                self.not_yet |= {e.id for e in chain[:k]}
                up, seen_up = target, set()
                while up is not None and up.harder and up.id not in seen_up:
                    seen_up.add(up.id)
                    up = cat.get(up.harder)
                    if up is not None and rung.id != pid:
                        self.not_yet.add(up.id)
        return out

    # --- 1. template and layout (§3, §7) ---------------------------------------------------

    def build(self) -> PlanDraft:
        req = self.ctx.request
        days = check_days(self.rules, req.sessions_per_week, req.days, req.spacing_sessions)
        layout = self.rules.templates.weekly_layouts[req.sessions_per_week]
        layout_week = self._layout_week(len(layout.weeks))
        order = list(layout.weeks[layout_week])
        asked = self.rules.templates.weekly_layouts.get(req.spacing_sessions or 0)
        if asked is not None and asked.split_rest_days_between is not None:
            order = list(split_order(asked, len(days)))  # 0.7.0: a started split week
        templates = self.rules.templates.resolved(self.mode, short=self.short)
        order = self._climbing_days(order, days, templates)
        if self.strategy is not None:
            self.layout = strategy_layout(
                self.rules,
                self.mode,
                all_presets(self.strategy),
                self.strategy.required_patterns,
                order,
                blocked_sessions(self.rules, self.ctx.request.week_start, days,
                                 self.ctx.log.climbing_days),
                short=self.short,
                every_session=self.strategy.required_every_session,
                sport_blocked=sport_blocked_sessions(
                    self.rules, self.ctx.request.week_start, days, self.ctx.sport_days,
                    self.sport_rule.sport if self.sport_rule else None,
                ),
                **self._light_args(days),
            )  # fmt: skip
            templates = self.layout.templates
            self.light = set(self.layout.light)
            self.before_climb, self.before_run = self._days_before(order, days)
            if self.sport_rule is not None:
                blocked = sport_blocked_sessions(
                    self.rules,
                    self.ctx.request.week_start,
                    days,
                    self.ctx.sport_days,
                    self.sport_rule.sport,
                )
                self.before_sport = {order[i] for i in blocked}
        self.multiplicity = Counter(order)
        self.modifier = self._modifier()

        picks = [
            _Pick(template=name, slot=slot, slot_index=i)
            for name in dict.fromkeys(order)
            for i, slot in enumerate(templates[name])
        ]
        removed: dict[str, list[RemovedSlot]] = {name: [] for name in self.multiplicity}
        self.slot_template = {p.slot.id: p.template for p in picks}  # 0.4.1: no duplicates
        self._release_goal_slots(picks)  # 0.8.0
        self._plan_rotation(picks)

        # 2–7. choose and dose every non-finisher slot, mains first (they matter most)
        for pick in sorted(
            (p for p in picks if p.slot.role is not Role.finisher),
            key=lambda p: (ROLE_ORDER[p.slot.role.value], order.index(p.template), p.slot_index),
        ):
            if self.deload_prev is not None and pick.slot.id not in self.deload_prev.items:
                removed[pick.template].append(  # 0.8.0 (§9): a deload adds no exercise
                    RemovedSlot(slot_id=pick.slot.id, pattern=pick.slot.pattern.value,
                                reason="deload_same")
                )  # fmt: skip
                continue
            if self._already_met(pick, picks):
                removed[pick.template].append(
                    RemovedSlot(slot_id=pick.slot.id, pattern=pick.slot.pattern.value,
                                reason="goal_rule_met")
                )  # fmt: skip
                continue
            if not self._fill(pick):
                reason = "climbing_recovery" if pick.climbing_blocked else "no_candidate"
                removed[pick.template].append(
                    RemovedSlot(
                        slot_id=pick.slot.id, pattern=pick.slot.pattern.value, reason=reason
                    )
                )

        self._isolation_cap(picks)  # 0.5.1: no triceps isolation when pressing covers them

        # 10. weekly volume maximum (§6): trim sets within the §5 ranges
        self.picks = picks
        self._trim_volume(picks, removed)

        # 8–9. finisher and time budget, per template session (§4, §4.1)
        for name in self.multiplicity:
            mine = [p for p in picks if p.template == name]
            self._finisher(name, mine, removed[name])
            self._item_cap(mine, removed[name])
            self._take_sets(mine)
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
            time_factor=self.ctx.time_factor,
        )
        if self.strategy is not None:
            caps_inputs = caps_inputs.model_copy(
                update={
                    "strategy": self.strategy.model_dump(mode="json"),
                    "running_days": sorted(
                        d
                        for d in self.ctx.running_days
                        if req.week_start - timedelta(days=1) <= d <= req.week_start + timedelta(7)
                    ),
                    "sport_days": sorted(
                        d
                        for d in self.ctx.sport_days
                        if req.week_start - timedelta(days=1) <= d <= req.week_start + timedelta(7)
                    ),
                }
            )
        if req.skip_break_rule:
            caps_inputs = caps_inputs.model_copy(update={"test_skip_break": True})
        if req.days_since_source is not None:  # TASK-016: where the §9 decision came from
            caps_inputs = caps_inputs.model_copy(update={"break_source": self.break_source})
        if self.ctx.week_focus is not None:
            wf = self.ctx.week_focus
            caps_inputs = caps_inputs.model_copy(
                update={
                    "week_focus": {
                        "volume_level": wf.volume_level,
                        "deload": wf.deload,
                        "preset": wf.preset,
                    }
                }  # fmt: skip
            )
        return PlanDraft(
            week_start=req.week_start,
            planner="strategist" if self.strategy is not None else RulePlanner.name,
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
                # 0.3.0: an alternative not yet in the week (A / B / C), else the first one
                region = self.rules.templates.region_of(name)
                if region is None:
                    options = [a for a in (alt, *rule.other_alternatives)
                               if a in templates and not avoided(a)]  # fmt: skip
                else:  # 0.7.0 (§3.5): another session of the same region (Upper 2 → Upper 1)
                    options = [a for a in order if a in templates and not avoided(a)
                               and self.rules.templates.region_of(a) == region]  # fmt: skip
                    if not options:
                        continue
                alt = next((a for a in options if a not in out), alt)
                out[i] = alt
                self.warnings.append(
                    PlanWarning(code="climbing_day_session", params={"day": day, "session": alt})
                )
        return out

    def _days_before(self, order: list[str], days) -> tuple[set[str], set[str]]:
        """Templates of sessions the day(s) before a climbing day (grip, 0.3.0) and before a
        run (running_day, 0.3.0)."""
        climb_rule = self.rules.recovery.climbing_day.grip_heavy
        run_rule = self.rules.recovery.running_day
        climb: set[str] = set()
        run: set[str] = set()
        for name, day in zip(order, days, strict=True):
            when = self.ctx.request.week_start + timedelta(days=WEEKDAYS.index(day))
            if climb_rule and any(
                0 < (c - when).days <= climb_rule.days_before for c in self.ctx.log.climbing_days
            ):
                climb.add(name)
            if run_rule and any(
                0 < (r - when).days <= run_rule.days_before for r in self.ctx.running_days
            ):
                run.add(name)
        return climb, run

    def _layout_week(self, weeks: int) -> int:
        """Alternate A/B/A and B/A/B (§3.2) when last week had a plan."""
        prev = self._previous_week()
        return (prev.layout_week + 1) % weeks if prev is not None else 0

    def _previous_week(self):
        week = self.ctx.request.week_start - timedelta(days=7)
        return next((p for p in self.ctx.previous if p.week_start == week), None)

    # --- §9 week modifier ------------------------------------------------------------------

    def _ramp_index(self) -> int:
        """0.4.0: the ramp week of a ramp goal: the block week, else the number of consecutive
        planned weeks of the same goal right before this one."""
        wf = self.ctx.week_focus
        if wf is not None and wf.week_index:
            return wf.week_index - 1
        goal = self.strategy.goal_id if self.strategy is not None else None
        n, week = 0, self.ctx.request.week_start
        for prev in self.ctx.previous:
            if prev.week_start != week - timedelta(days=7) or prev.goal_id != goal:
                break
            n, week = n + 1, prev.week_start
        return n

    def ramp_week(self):
        """The goal's ramp week for this plan (None: not a ramp goal, or the ramp is over)."""
        st = self.strategy
        if st is None or not st.ramp:
            return None
        i = self._ramp_index()
        return st.ramp[i] if i < len(st.ramp) else None

    def _modifier(self) -> WeekModifier | None:
        deload = self.rules.deload
        st = self.strategy
        if st is not None and st.ramp:
            # 0.4.0: a ramp goal replaces the §9 break rule (no stacking)
            w = self.ramp_week()
            if w is not None and w.sets_factor:
                return WeekModifier(
                    kind="goal_ramp",
                    reason_code=self.rules.goals.ramp_reason_code,
                    sets_factor=w.sets_factor,
                    rir_delta=w.rir_delta,
                )
            return self._after_break()
        bands = deload.return_after_break.bands
        reason = deload.return_after_break.reason_code or "return_from_break"
        req = self.ctx.request
        prev_week = self._previous_week()
        days = req.days_since_last_session
        if req.skip_break_rule:
            days = 0  # admin test toggle: plan as if trained recently (no §9 break modifier)
        if days is None:
            if not self.ctx.previous:
                band_index = len(bands) - 1  # unknown on the very first plan: > 20 days
                days_known = None
                self.break_source = {"source": "unknown", "days": None}
            elif prev_week is not None:
                band_index, days_known = 0, 0  # trained last week: normal
                self.break_source = {"source": "previous_plan", "days": None}
            else:
                newest = self.ctx.previous[0]
                first_day = req.week_start + timedelta(days=WEEKDAYS.index(req.days[0]))
                days_known = (first_day - newest.last_session_date).days
                band_index = _band_for(bands, days_known)
                self.break_source = {"source": "previous_plan", "days": days_known}
        else:
            band_index = _band_for(bands, days)
            self.break_source = {"source": req.days_since_source or "entered", "days": days}
        week_index = 0
        # Continue a multi-week return (e.g. week 2 at -20 %) when last week started one.
        if (
            bands[band_index].weeks == ()
            and prev_week
            and prev_week.modifier is not None
            and not req.skip_break_rule
        ):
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
        return self._after_break()

    def _after_break(self) -> WeekModifier | None:
        """The modifiers after the §9 break rule: deloads and the block's light week."""
        deload = self.rules.deload
        # Strategist blocks: the outline's deload week, then its light week (§17)
        wf = self.ctx.week_focus
        if wf is not None and wf.deload:
            return WeekModifier(
                kind="deload_week",
                reason_code=deload.scheduled.reason_code or "deload_week",
                sets_factor=deload.scheduled.sets_factor,
                rir_fixed=deload.scheduled.rir,
            )
        # Reactive deload (§8.4 high effort → §9): effort ≥ 9 on 2 sessions in the last week.
        if self._high_effort_week():
            return WeekModifier(
                kind="deload_week",
                reason_code=deload.reactive.reason_code or "deload_week",
                sets_factor=deload.scheduled.sets_factor,  # reactive: same_as scheduled
                rir_fixed=deload.scheduled.rir,
            )
        # Scheduled deload: the n-th week in a row without a deload.
        if self._weeks_since_deload() + 1 >= deload.scheduled.every_n_weeks:
            return WeekModifier(
                kind="deload_week",
                reason_code=deload.scheduled.reason_code or "deload_week",
                sets_factor=deload.scheduled.sets_factor,
                rir_fixed=deload.scheduled.rir,
            )
        if wf is not None and wf.volume_level == "low":
            level = self.rules.emphasis.week_levels.get("low")
            if level is not None and level.sets_factor:
                return WeekModifier(
                    kind="light_week",
                    reason_code=level.reason_code or "block_light_week",
                    sets_factor=level.sets_factor,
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

    def _weeks_since_deload(self) -> int:
        """§9 (0.8.1): the weeks in a row right before this one since the last deload week (a
        block's own or a scheduled one) or since a gap without training."""
        since = self._trained_since()
        count, week = 0, self.ctx.request.week_start
        for prev in self.ctx.previous:
            if prev.week_start != week - timedelta(days=7) or prev.is_deload:
                break
            if since is not None and prev.week_start + timedelta(days=6) < since:
                break
            count, week = count + 1, prev.week_start
        return count

    def _trained_since(self) -> date | None:
        """The first logged session after the last gap of `reset_gap_days` days without one (the
        planned week's first day after a gap that is still open). None: nothing logged, so the
        planned weeks count."""
        req = self.ctx.request
        first_day = req.week_start + timedelta(days=WEEKDAYS.index(req.days[0]))
        dates = sorted({d for d, _ in self.ctx.log.efforts if d < first_day}, reverse=True)
        if not dates:
            return None
        gap = self.rules.deload.scheduled.reset_gap_days
        since = first_day
        for d in dates:
            if (since - d).days - 1 >= gap:
                break
            since = d
        return since

    # --- 2–7. candidates, fallback, scoring, dose ------------------------------------------

    def _already_met(self, pick: _Pick, picks: list[_Pick]) -> bool:
        """0.4.1: a goal rule's backup slot (the grip item) when another item already meets it
        (a hanging core item)."""
        match = self.layout.optional.get(pick.slot.id) if self.layout is not None else None
        if match is None:
            return False
        return any(
            q.item is not None and match.matches(self.ctx.catalogue.get(q.item.exercise_id))
            for q in picks
        )

    def _fill(self, pick: _Pick) -> bool:
        slot = pick.slot
        pick.kept = None
        dose = dose_for(self.rctx, slot.dosing, slot.pattern.value) if slot.dosing else None
        if dose is None:
            raise PlanRejected("no_dose", "error.no_dose", {"slot": slot.id})
        patterns = [
            slot.pattern.value,
            *self.rules.selection.slot_fallbacks.chain(slot.pattern.value),
        ]
        first = self._deload_pattern(pick, patterns)
        grip = self.rules.recovery.climbing_day.grip_heavy
        blocked = (
            {p.value for p in grip.patterns}
            if grip is not None and pick.template in self.before_climb
            else set()
        )
        # 0.4.1: an exercise used elsewhere in the week only as a last resort, after every
        # fallback pattern, and never twice in one session
        tries = [(i, p, dup) for dup in (False, True) for i, p in enumerate(patterns)]
        if first is not None:  # 0.8.0: the deload keeps an exercise of a fallback pattern
            tries.sort(key=lambda t: (t[2], t[1] != first))
        for i, pattern, dup in tries:
            if pattern in blocked:
                pick.climbing_blocked = True
                continue
            ranked, joints = self._rank(pick, pattern, dose, allow_dup=dup)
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
            if pick.kept is None:  # 0.5.2: a kept exercise stays (no rung drift without logs)
                best_ex, ranked = self._strength_fit(pick, best_ex, pattern, dose, ranked)
            else:
                pick.light = self._light_without_rung(pick, best_ex)
            old = self._last_exercise(pick)
            if old is not None and old != best_ex.id:
                reason = self._change_reason(pick, old, best_ex)
                if reason not in pick.reasons:
                    pick.reasons.append(reason)
            elif (
                old is not None
                and self.block_prev is not None  # 0.8.0: a new block starts without the mark
                and slot.id in self.block_prev.swapped
            ):
                if Reason(code=USER_SWAP) not in pick.reasons:
                    pick.reasons.append(Reason(code=USER_SWAP))  # the swap stays for the block
            if pick.climbing_blocked:
                code = self.rules.recovery.climbing_day.reason_code or "climbing_recovery"
                pick.reasons.append(Reason(code=code))
            if i > 0:
                pick.reasons.append(
                    Reason(
                        code=self.rules.selection.slot_fallbacks.reason_code or "pattern_fallback",
                        params={"from": slot.pattern.value, "to": pattern},
                    )
                )
            for joint in sorted(joints):
                pick.reasons.append(Reason(code="joint_friendly", params={"joint": joint}))
            if self.layout is not None and (pick.emphasis or slot.id in self.layout.changed):
                code = self.rules.emphasis.reason_code
                if pick.emphasis and best_ex.id in self.favour:
                    code = self.rules.goals.reason_code  # 0.4.0: the goal favours it
                pick.reasons.append(Reason(code=code))
            pick.item = self._item(pick, best_ex, pattern, dose, ranked)
            self.used[best_ex.id] = slot.id
            return True
        if not pick.climbing_blocked:
            self.warnings.append(
                PlanWarning(
                    code="no_candidate", params={"slot": slot.id, "pattern": slot.pattern.value}
                )
            )
        return False

    def _rank(self, pick: _Pick, pattern: str, dose: Dose, allow_dup: bool = False):
        """Candidates passing the §10.1 filters, best first, and the joints whose limitation
        removed otherwise possible candidates. 0.4.1: exercises not used elsewhere in the week,
        if needed at the user's own level (the goal's difficulty offset left too few); with
        `allow_dup`, an exercise of another session (`duplicate_exercise`), never this one."""
        passing: list[Exercise] = []
        joints: set[str] = set()
        for ex in self.exercises:
            why = exclusion(ex, pattern, self.rctx, dose)
            if why is None:
                passing.append(ex)
            elif why.startswith("joint:"):
                joints.add(why.split(":", 1)[1])
        base = passing
        if self.strategy is not None:
            passing = self._strategy_filter(pick, passing)
        if self.deload_prev is not None:  # 0.8.0 (§9): last week's exercise while it fits
            passing = self._deload_only(pick, base) or passing
        if not passing:
            return [], joints

        def unused(exs: list[Exercise]) -> list[Exercise]:
            return [e for e in exs if self.used.get(e.id, pick.slot.id) == pick.slot.id]

        free = unused(passing)
        if not free and self.strategy is not None and self.difficulty_cap is not None:
            free = unused(self._strategy_filter(pick, base, own_level=True))
        if free:
            passing = free
        elif not allow_dup:
            return [], joints  # the next fallback pattern first
        else:
            here = pick.template
            where = self.slot_template
            passing = [e for e in passing if where.get(self.used.get(e.id, ""), here) != here]
            if not passing:
                return [], joints
            asked = self.layout.restrict.get(pick.slot.id, []) if self.layout else []
            if not any(m.ids and {e.id for e in passing} <= set(m.ids) for _, m in asked):
                # 0.5.0: no warning when a rule asks for this exercise (wall sit twice a week)
                self.warnings.append(
                    PlanWarning(code="duplicate_exercise", params={"slot": pick.slot.id})
                )
        liked = [e for e in passing if self.ctx.prefs.get(e.id) != "dislike"]
        if liked:
            passing = liked
        else:
            self.warnings.append(PlanWarning(code="disliked_used", params={"slot": pick.slot.id}))
        keep = self._block_keep(pick)
        if self.kept_prev is not None and keep not in {e.id for e in passing}:
            # 0.8.0: a new or changed slot never takes the exercise another slot keeps
            others = self._reserved - {keep}
            passing = [e for e in passing if e.id not in others] or passing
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
        if self.strategy is not None:
            role = pick.slot.role.value
            self._best_fit = max(
                scoring.load_fit(e, role, self.level, self.ctx.capabilities, self.rules)
                for e in passing
            )
        scored = [(ex, *self._score(pick, ex, history)) for ex in passing]
        scored.sort(key=lambda t: (-t[2], t[0].id))
        if self.strategy is not None and scored:
            # the strategy's bonuses changed the choice → emphasis_swap
            base = min(scored, key=lambda t: (-scoring.weighted(t[1], self.rules), t[0].id))
            if base[0].id != scored[0][0].id:
                pick.emphasis = True
        keep = self._block_keep(pick)
        at = next((i for i, t in enumerate(scored) if t[0].id == keep), None) if keep else None
        if at is not None:
            # 0.5.2: last block week's exercise wins where it is still valid
            kept = scored.pop(at)
            scored.insert(0, kept)
            pick.kept = keep
            parts = kept[1]
            pick.emphasis = bool(
                parts.get("emphasis") or parts.get("prefer") or parts.get("favoured")
            )
        elif keep and self._lost_equipment(keep):  # 0.8.0: another setup: the closest one
            old_ex = self.ctx.catalogue.get(keep)
            scored.sort(key=lambda t: (-_closeness(old_ex, t[0]), -t[2], t[0].id))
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
        score = scoring.weighted(parts, self.rules)
        if self.strategy is not None:
            e = self.rules.emphasis
            parts["emphasis"] = (
                1.0 if any(p.bonus is not None and p.bonus.matches(ex) for _, p in self.presets)
                else 0.0
            )  # fmt: skip
            gap_ok = role != "main" or parts["load_fit"] >= self._best_fit - (
                e.prefer_max_load_fit_gap
            )
            parts["prefer"] = 1.0 if ex.id in self.prefer and gap_ok else 0.0
            # 0.4.0: the goal's favoured exercises (strong / normal bonus), same load-fit gap
            parts["favoured"] = self.favour.get(ex.id, 0.0) if gap_ok else 0.0
            bonus = max(e.prefer_weight * parts["prefer"], parts["favoured"])
            score = round(score + e.bonus_weight * parts["emphasis"] + bonus, 4)
        penalty = self.rules.selection.scoring.same_family_penalty
        if penalty and self._same_family(ex, pick.slot.id):
            parts["same_family"] = 1.0  # 0.4.2: its ladder neighbour is already in the week
            score = round(score - penalty, 4)
        return parts, score

    def _same_family(self, ex: Exercise, slot_id: str) -> bool:
        """0.4.2: a direct ladder neighbour (easier / harder) of `ex` is used in another slot
        of the week (e.g. lateral lunge and goblet lateral lunge)."""
        return any(
            k is not None and self.used.get(k, slot_id) != slot_id for k in (ex.easier, ex.harder)
        )

    def _strategy_filter(
        self, pick: _Pick, passing: list[Exercise], own_level: bool = False
    ) -> list[Exercise]:
        """Strategist filters (§17): avoided exercises (hard), the day before a run (no
        single-leg main, no plyometrics) and a climbing day (no grip-heavy item), the weekly
        plyometric limit, then the preset's `restrict` rules (soft: ignored when nothing
        matches; the minimum then becomes a warning)."""
        # avoided / excluded, and gated ladder rungs not reached yet (0.4.0): hard
        out = [e for e in passing if e.id not in self.avoid and e.id not in self.not_yet]
        # 0.4.0 goal limits: at most N items of these ids a week (hard)
        for ids, most in self.limits:
            if sum(1 for eid in self.used if eid in ids) >= most:
                out = [e for e in out if e.id not in ids]
        if not out:
            return out
        slot = pick.slot

        def keep(filtered: list[Exercise]) -> None:
            nonlocal out
            if filtered:  # a recovery filter never empties the slot
                out = filtered

        run_rule = self.rules.recovery.running_day
        if run_rule is not None and pick.template in self.before_run:
            pats = {p.value for p in run_rule.single_leg_main_patterns}
            if slot.role is Role.main and slot.pattern.value in pats:
                keep([e for e in out if not e.unilateral])
            keep([e for e in out if e.id not in self.plyo])
        grip = self.rules.recovery.climbing_day.grip_heavy
        if grip is not None and pick.template in self.before_climb:
            keep([e for e in out if not set(e.muscles.primary) & set(grip.primary_muscles)])
        if (
            self.sport_rule is not None
            and self.sport_rule.no_plyometrics
            and pick.template in self.before_sport
        ):
            out = [e for e in out if e.id not in self.plyo]  # 0.5.0: hard (no jumps)
            if not out:
                return out
        light = self.rules.recovery.sport_day_light
        if light is not None and pick.template in self.light:  # 0.5.1: hard
            avoid = set(light.avoid_primary_muscles)
            out = [e for e in out
                   if not (light.no_plyometrics and e.id in self.plyo)
                   and not set(e.muscles.primary) & avoid]  # fmt: skip
            if not out:
                return out
        limit = min(
            (p.max_plyo_items for _, p in self.presets if p.max_plyo_items is not None),
            default=None,
        )
        if limit is not None:
            used = sum(1 for eid in self.used if eid in self.plyo)
            if used >= limit:
                keep([e for e in out if e.id not in self.plyo])
        if self.difficulty_cap is not None and not own_level:  # 0.4.0: simpler starts (soft)
            keep([e for e in out
                  if e.difficulty <= self.difficulty_cap or self.ctx.log.last(e.id)])  # fmt: skip
        rules = self.layout.restrict.get(slot.id, []) if self.layout else []
        if rules:
            matching = [e for e in out if all(m.matches(e) for _, m in rules)]
            if matching:
                if len(matching) < len(out):
                    pick.emphasis = True
                out = matching
        return out

    def _strength_variant(self, pattern: str):
        """0.5.0: the strength variant dosing this slot (`prefer_harder_when_light`), if any."""
        for name in self.rctx.dosing_variants:
            v = self.rules.dosing.variants.get(name)
            if v is None or (v.patterns and pattern not in {p.value for p in v.patterns}):
                continue
            return v if v.prefer_harder_when_light else None
        return None

    def _strength_fit(self, pick: _Pick, ex: Exercise, pattern: str, dose: Dose, ranked):
        """0.5.0 strength dosing: a loaded main / secondary whose load fit is below 1 (the
        weights are light for strength reps) and without logs moves to the next harder rung
        of its ladder (reason harder_variant); without one, the item gets the variant's tempo
        note (`_item`, reason light_load_tempo)."""
        pick.light = False
        role = pick.slot.role.value
        variant = self._strength_variant(pick.slot.pattern.value)
        if variant is None or role not in ("main", "secondary") or self.ctx.log.last(ex.id):
            return ex, ranked
        fit = scoring.load_fit(ex, role, self.level, self.ctx.capabilities, self.rules)
        if ex.load not in scoring.LOADED or fit >= 1.0:
            return ex, ranked
        harder = self._harder(ex, pattern, dose)
        if harder is not None and self.ctx.prefs.get(harder.id) != "dislike":
            pick.reasons.append(Reason(code=HARDER_VARIANT))
            pick.prescription = self._prescribe(harder, pattern, dose)
            if all(e.id != harder.id for e, _ in ranked):
                ranked = [(harder, self._candidate(pick, harder)), *ranked[:-1]]
            return harder, ranked
        pick.light = variant.light_tempo is not None
        return ex, ranked

    def _light_without_rung(self, pick: _Pick, ex: Exercise) -> bool:
        """0.5.2: a kept exercise with light weights gets the tempo note but stays on its rung."""
        variant = self._strength_variant(pick.slot.pattern.value)
        if variant is None or variant.light_tempo is None:
            return False
        if pick.slot.role.value not in ("main", "secondary") or self.ctx.log.last(ex.id):
            return False
        fit = scoring.load_fit(ex, pick.slot.role.value, self.level, self.ctx.capabilities,
                               self.rules)  # fmt: skip
        return ex.load in scoring.LOADED and fit < 1.0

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
        if self.kept_prev is not None:
            recent = frozenset()  # 0.5.2: variety within the week only (the `used` check)
        return scoring.SlotHistory(previous_exercise, streak, recent)

    # --- 0.5.2 block stability (TASK-020) ---------------------------------------------------

    @property
    def block_prev(self):
        """The previous week when this week is week 2+ of a block of the same goal and the
        rules keep last week's exercises (selection.yaml `block_stability`), else None."""
        if not self.rules.selection.scoring.block_stability:
            return None
        wf = self.ctx.week_focus
        if wf is None or not wf.week_index or wf.week_index < 2:
            return None
        prev = self._previous_week()
        if prev is None:
            return None
        goal = self.strategy.goal_id if self.strategy is not None else None
        if prev.goal_id is not None and goal is not None and prev.goal_id != goal:
            return None
        return prev

    def _block_keep(self, pick: _Pick) -> str | None:
        """The exercise planned for the slot before scoring: last block week's; 0.8.0: in a new
        block the last block's, or the slot's new one when it rotates."""
        turn = self.rotation.get(pick.slot.id)
        return turn.new if turn is not None else self._last_exercise(pick)

    def _last_exercise(self, pick: _Pick) -> str | None:
        prev = self.kept_prev
        return prev.slots.get(pick.slot.id) if prev is not None else None

    # --- 0.8.0 the deload week (§9) and a new block (§10.5) (TASK-026) -------------------------

    @property
    def kept_prev(self) -> PreviousPlan | None:
        """The week whose exercises this one keeps: last block week, or the last block's."""
        return self.block_prev or self.new_block_prev

    @property
    def deload_prev(self) -> PreviousPlan | None:
        """Last week's plan in a block's deload week: its exercises stay, none is added."""
        if not self.rules.deload.scheduled.same_exercises:
            return None
        mod = getattr(self, "modifier", None)
        if mod is None or mod.kind != "deload_week":
            return None
        prev = self.block_prev
        return prev if prev is not None and prev.items else None

    def _deload_pattern(self, pick: _Pick, patterns: list[str]) -> str | None:
        """The pattern of the exercise a deload week keeps (it may be a fallback pattern)."""
        prev = self.deload_prev
        old = prev.items.get(pick.slot.id) if prev is not None else None
        return old.pattern if old is not None and old.pattern in patterns else None

    def _deload_only(self, pick: _Pick, passing: list[Exercise]) -> list[Exercise]:
        """Last week's exercise alone while it passes the hard filters and isn't disliked."""
        old = self.deload_prev.slots.get(pick.slot.id)
        mine = [e for e in passing if e.id == old and self.ctx.prefs.get(e.id) != "dislike"]
        return self._strategy_filter(pick, mine) if mine and self.strategy is not None else mine

    def _last_blocks(self) -> list[list[PreviousPlan]]:
        """The weeks of the earlier blocks, newest block and week first."""
        out: dict[int, list[PreviousPlan]] = {}
        for p in self.ctx.previous:
            if p.block_id is not None:
                out.setdefault(p.block_id, []).append(p)
        return list(out.values())

    @cached_property
    def new_block_prev(self) -> PreviousPlan | None:
        """In week 1 of a block: the last block of the same goal as one week – its newest week
        that isn't a deload, with the slots only its earlier weeks had and the user's last swaps."""
        wf = self.ctx.week_focus
        if self.rules.selection.block_rotation is None or wf is None or wf.week_index != 1:
            return None
        blocks = self._last_blocks()
        goal = self.strategy.goal_id if self.strategy is not None else None
        if not blocks or blocks[0][0].goal_id != goal:
            return None
        weeks = blocks[0]
        full = [p for p in weeks if not p.is_deload] or weeks[:1]
        slots, items = dict(full[0].slots), dict(full[0].items)
        for p in full[1:]:
            for sid, it in p.items.items():
                slots.setdefault(sid, it.exercise_id)
                items.setdefault(sid, it)
        for sid in {s for p in weeks for s in p.swapped}:  # the newest week with the slot wins
            newest = next(p for p in weeks if sid in p.slots)
            slots[sid], items[sid] = newest.slots[sid], newest.items.get(sid, items.get(sid))
        swapped = frozenset(s for p in weeks for s in p.swapped)
        return replace(weeks[0], slots=slots, swapped=swapped,
                       items={k: v for k, v in items.items() if v is not None})  # fmt: skip

    @cached_property
    def _reserved(self) -> set[str]:
        """The exercises the slots of the week keep (or rotate to)."""
        prev = self.kept_prev
        if prev is None:
            return set()
        kept = {e for sid, e in prev.slots.items() if sid not in self.rotation}
        return kept | {r.new for r in self.rotation.values()}

    def _lost_equipment(self, exercise_id: str) -> bool:
        """A new block's setup can't do the last block's exercise (equipment or loads)."""
        ex = self.ctx.catalogue.get(exercise_id)
        if self.new_block_prev is None or ex is None:
            return False
        return exclusion(ex, ex.pattern, self.rctx) in ("equipment", "load")

    def _release_goal_slots(self, picks: list[_Pick]) -> None:
        """0.8.0: a goal rule that names exercises (climbing_grip: a hang) restricts a core slot
        only while no other slot has one. When the rule's own slot (the dead hang, every week)
        had it last week, the core slot is free again: before, no other front-core exercise (the
        ab wheel) could ever be planned for that goal."""
        prev, lay = self.kept_prev, self.layout
        if prev is None or lay is None:
            return
        cat, here = self.ctx.catalogue, {p.slot.id for p in picks}

        def holds(sid: str, match: Match) -> bool:
            rules = lay.restrict.get(sid, [])
            ex = cat.get(prev.slots.get(sid, ""))
            return (
                sid in here
                and any(m.ids and set(m.ids) < set(match.ids) for _k, m in rules)
                and ex is not None
                and match.matches(ex)
            )

        for sid, rules in list(lay.restrict.items()):
            left = [
                (key, m) for key, m in rules
                if not (_names_exercises(m) and any(holds(o, m) for o in here - {sid}))
            ]  # fmt: skip
            if len(left) == len(rules):
                continue
            if left:
                lay.restrict[sid] = left
            else:
                del lay.restrict[sid]
                lay.keep.discard(sid)

    def _plan_rotation(self, picks: list[_Pick]) -> None:
        """§10.5: which accessory and core slots of a new block get another exercise, and which."""
        prev, cfg = self.new_block_prev, self.rules.selection.block_rotation
        if prev is None or cfg is None:
            return
        cat, lay = self.ctx.catalogue, self.layout
        goal = self.rules.goals.get(getattr(self.strategy, "goal_id", None) or "")
        goal_fill = {i for f in (goal.fill_items if goal is not None else ()) for i in f.ids}
        known = {p.slot.id for p in picks}
        slots = [p for p in picks if p.slot.role is Role.accessory and p.slot.id in prev.items]
        for sid, it in prev.items.items():  # accessories the time fill added (CF1)
            template = sid.rsplit("F", 1)[0]
            if sid not in known and it.role == "accessory" and template in self.multiplicity:
                slot = Slot(id=sid, pattern=it.slot_pattern, role=Role.accessory,
                            dosing=it.dosing_profile)  # fmt: skip
                slots.append(_Pick(template=template, slot=slot, slot_index=99))
        if not slots:
            return
        blocks = self._last_blocks()
        last_used = {e for p in blocks[0] for e in (*p.exercises, *p.slots.values())}
        available = set(self.ctx.capabilities.equipment) - set(cfg.ignore_equipment)
        used_equipment = {
            item
            for p in (w for b in blocks[: cfg.unused_equipment_blocks] for w in b)
            for e in p.exercises
            for group in (cat.get(e).equipment if cat.get(e) else ())
            for item in group
        }

        def unused_equipment(ex: Exercise) -> str | None:
            for group in ex.equipment:
                have = sorted(set(group) & available)
                if have and not set(group) & used_equipment:
                    return have[0]
            return None

        # what a goal rule asks for by name (a dead hang, a wrist curl) stays, in any slot
        restrictions = lay.restrict.values() if lay is not None else ()
        named = [m for rules in restrictions for _key, m in rules if _names_exercises(m)]

        def fixed(p: _Pick) -> bool:
            old = prev.slots[p.slot.id]
            return (
                p.slot.id in prev.swapped
                or old in goal_fill
                or any(m.matches(cat.get(old)) for m in named if cat.get(old) is not None)
            )

        want = max(cfg.min_slots, math.ceil(cfg.share * len(slots) - 1e-9))
        want -= sum(1 for p in slots if self._lost_equipment(prev.slots[p.slot.id]))
        open_slots = [p for p in slots if not fixed(p)
                      and not self._lost_equipment(prev.slots[p.slot.id])]  # fmt: skip
        taken: set[str] = set()
        while want > 0 and open_slots:
            ranked = []
            for p in open_slots:
                options = self._rotation_options(p, prev.items[p.slot.id], last_used | taken)
                if not options:
                    continue
                best = min(options, key=lambda t: (unused_equipment(t[0]) is None, -t[1], t[0].id))
                extra = unused_equipment(best[0])
                level = getattr(cat.get(prev.slots[p.slot.id]), "difficulty", best[0].difficulty)
                easier = {t[0].id: t for t in options}
                while (  # a never trained exercise starts no harder than the one it replaces
                    best[0].difficulty > level
                    and best[0].easier in easier
                    and (extra is None or unused_equipment(easier[best[0].easier][0]) == extra)
                    and not self.ctx.log.last(best[0].id)
                ):
                    best = easier[best[0].easier]
                key = (-self._tenure(p.slot.id), extra is None, p.slot_index, p.template)
                ranked.append((key, p, best[0], extra))
            if not ranked:
                break
            _key, p, ex, extra = min(ranked, key=lambda t: t[0])
            old = prev.slots[p.slot.id]
            self.rotation[p.slot.id] = _Rotation(old=old, new=ex.id, equipment=extra)
            self.rotation_notes.append(
                f"{p.slot.id} {old} -> {ex.id}" + (f" (unused {extra})" if extra else "")
            )
            taken.add(ex.id)
            used_equipment |= {i for group in ex.equipment for i in group}
            open_slots.remove(p)
            want -= 1

    def _rotation_options(self, pick: _Pick, old, exclude: set[str]) -> list:
        """(exercise, score) of the exercises that can take a rotated slot: the same pattern, the
        slot's rules, not used in the last block, not disliked."""
        dose = dose_for(self.rctx, pick.slot.dosing, pick.slot.pattern.value)
        out = [
            e for e in self.exercises
            if e.id not in exclude
            and self.ctx.prefs.get(e.id) != "dislike"
            and exclusion(e, old.pattern, self.rctx, dose) is None
        ]  # fmt: skip
        trial = _Pick(template=pick.template, slot=pick.slot, slot_index=pick.slot_index)
        rules = self.layout.restrict.get(pick.slot.id, []) if self.layout is not None else []
        if out and self.strategy is not None:
            out = self._strategy_filter(trial, out)
        out = [e for e in out if all(m.matches(e) for _k, m in rules)]
        penalty = self.rules.selection.scoring.same_family_penalty
        history = self._history(pick.slot.id)
        return [
            (e, self._score(trial, e, history)[1]
             - (penalty if {e.easier, e.harder} & exclude else 0.0))
            for e in out
        ]  # fmt: skip

    def _tenure(self, slot_id: str) -> int:
        """Weeks in a row (newest first) the slot has had its exercise; weeks without the slot
        don't count."""
        current, n = self.new_block_prev.slots.get(slot_id), 0
        for p in self.ctx.previous:
            if slot_id not in p.slots:
                continue
            if p.slots[slot_id] != current:
                break
            n += 1
        return n

    def _ladder_dir(self, old: str, new: str) -> str | None:
        """ "up" / "down" when `new` is on `old`'s ladder (harder / easier rungs)."""
        cat = self.ctx.catalogue
        for direction, attr in (("up", "harder"), ("down", "easier")):
            seen: set[str] = {old}
            cur = cat.get(old)
            while cur is not None and getattr(cur, attr):
                nxt = getattr(cur, attr)
                if nxt == new:
                    return direction
                if nxt in seen:
                    break
                seen.add(nxt)
                cur = cat.get(nxt)
        return None

    def _change_reason(self, pick: _Pick, old: str, new: Exercise) -> Reason:
        """Why the slot's exercise changed: 0.8.0 a new block's rotation or setup, else a code."""
        cfg, turn = self.rules.selection.block_rotation, self.rotation.get(pick.slot.id)
        old_ex = self.ctx.catalogue.get(old)
        name = old_ex.name if old_ex is not None else old
        if turn is not None:
            why = "rotation"
            if turn.equipment and new.id == turn.new:
                why = "rotation, unused equipment"
            return Reason(code=cfg.reason_code, params={"from": name, "why": why})
        prev = self.new_block_prev
        if prev is not None and prev.setup_id != self.ctx.setup_id and old_ex is not None:
            if self._lost_equipment(old) or old_ex.pattern != pick.slot.pattern.value:
                return Reason(code=cfg.setup_reason_code, params={"from": name})
        return Reason(code=self._change_code(pick, old, new))

    def _change_code(self, pick: _Pick, old: str, new: Exercise) -> str:
        """Why a block week changed last week's exercise in this slot (0.5.2). A ladder move
        only when last week's exercise was still a candidate (kept): when it no longer fits
        (a dislike, equipment, a goal rule), that is the reason, even if its rung replaces it."""
        if pick.kept is not None:
            direction = self._ladder_dir(old, new.id)
            if direction is not None:
                return "ladder_up" if direction == "up" else "ladder_down"
        old_ex = self.ctx.catalogue.get(old)
        if old_ex is None:
            return "not_eligible"
        rules = self.layout.restrict.get(pick.slot.id, []) if self.layout else []
        goal_rules = set(self.strategy.goal_rules) if self.strategy is not None else set()
        for name, match in rules:
            if not match.matches(old_ex):
                return "goal_rule" if name in goal_rules else "week_focus_change"
        if self.layout is not None and pick.slot.id in self.layout.changed:
            return "week_focus_change"
        return "not_eligible"

    def _item(self, pick: _Pick, ex: Exercise, pattern: str, dose: Dose, ranked) -> PlanItem:
        role = pick.slot.role.value
        # 6. fixed picks within the §5 ranges: top of the set range for main and secondary,
        # bottom for accessories; the rep / second range as given; rest = lower bound.
        sets = dose.sets.max if role in ("main", "secondary") else dose.sets.min
        upper_min = [p for _, p in self.presets if p.upper_body_sets == "minimum"]
        if pattern in UPPER_BODY and upper_min:
            sets = dose.sets.min  # running_support: upper body at the minimum (§17)
        held = (
            role == "secondary"
            and pattern in LOWER_BODY
            and any(p.lower_body_secondary_sets == "minimum" for _, p in self.presets)
        ) or (  # 0.5.0: upper body held at maintenance (team sports, skiing)
            pattern in UPPER_BODY
            and role != "finisher"
            and any(p.hold_upper_body for p in upper_min)
        )
        sport_legs = (
            self.sport_rule is not None
            and self.sport_rule.lower_body_main_sets == "minimum"
            and pick.template in self.before_sport
            and role == "main"
            and pattern in LOWER_BODY
        )
        if sport_legs:
            sets = dose.sets.min  # 0.5.0: no heavy legs the day before a team-sport day
        if held:
            sets = dose.sets.min  # 0.4.1: legs at maintenance (preparing for climbing)
            upper_sets = [p.upper_main_sets for p in upper_min
                          if p.hold_upper_body and p.upper_main_sets]  # fmt: skip
            if pattern in UPPER_BODY and role == "main" and upper_sets:
                sets = min(sets, min(upper_sets))  # 0.5.1: maintenance for real (2 sets)
        core_sets = [p.core_sets for _, p in self.presets if p.core_sets]
        if core_sets and role == "accessory" and pattern in ("core_ext", "core_rot"):
            sets = max(sets, min(max(core_sets), dose.sets.max))  # 0.5.2: trunk core volume
        mod = self.modifier
        if mod is not None:
            sets = scale_sets(sets, mod.sets_factor, role)
        light_rule = self.rules.recovery.sport_day_light
        light_legs = (
            light_rule is not None
            and pick.template in self.light
            and role != "finisher"
            and pattern in {p.value for p in light_rule.lower_patterns}
        )
        if light_legs:
            sets = min(sets, light_rule.lower_sets)  # 0.5.1: one light leg item, 2 sets
        rir = _rir(dose, mod)
        seconds = ex.measure == "seconds"
        loads = achievable_loads(self.ctx.capabilities, ex.load)
        history = self._history(pick.slot.id)
        reasons = [Reason(code="fits_equipment"), *pick.reasons]
        chosen = next((c for e, c in ranked if e.id == ex.id), None)
        if role == "main" and chosen is not None and chosen.parts.get("continuity", 0) > 0:
            reasons.append(Reason(code="continuity_block"))
        if (
            role == "accessory"
            and history.previous_exercise not in (None, ex.id)
            and self.kept_prev is None  # 0.5.2: a block week says why it changed instead
        ):
            reasons.append(Reason(code="variety_rotation"))
        reasons += self._mode_reasons(pick.slot)
        if held:
            reasons.append(Reason(code=MAINTENANCE))
        if sport_legs:
            reasons.append(Reason(code=self.sport_rule.reason_code or SPORT_DAY))
        tempo = dose.tempo
        if getattr(pick, "light", False) and not light_legs:
            variant = self._strength_variant(pick.slot.pattern.value)
            tempo = variant.light_tempo if variant is not None else tempo
            reasons.append(Reason(code=LIGHT_TEMPO))
        if light_legs:
            if light_rule.no_tempo:
                tempo = None
            reasons.append(Reason(code=light_rule.reason_code or SPORT_DAY_LIGHT))
        target = self.ladder_target.get(ex.id)
        if target is not None and self.rules.emphasis.ladder_reason_code:
            name = self.ctx.catalogue.get(target).name
            reasons.append(Reason(code=self.rules.emphasis.ladder_reason_code,
                                  params={"target": name}))  # fmt: skip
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
            tempo=ItemTempo(eccentric=tempo.eccentric, pause=tempo.pause)
            if tempo is not None and not seconds
            else None,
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

    def _protected(self, p: _Pick, soft: bool = True, for_keep: bool = False) -> bool:
        """0.4.0: a trim (the time budget, the §6 cap) never drops a pattern a preset protects,
        the last item of a pattern the strategy requires in the week, or of an every-session
        pattern in its session. 0.4.1 (`for_keep`): to make room for a goal rule's item (grip,
        core), a preset's pattern is protected only as its last item in the week and the
        every-session preset patterns not at all."""
        mine = {p.slot.pattern.value, p.item.pattern if p.item else ""}
        lay = self.layout
        if lay is not None and p.slot.id in lay.soft:
            # 0.5.0: "when time allows"; 0.5.1: unless it is the week's last item of a pattern
            # the strategy requires (a leg slot moved off the day before the match)
            if self.strategy is None:
                return False
            week = {
                x
                for q in self.picks
                if q is not p and q.item is not None
                for x in (q.slot.pattern.value, q.item.pattern)
            }
            return bool(mine & set(self.strategy.required_patterns) - week)
        if lay is not None and p.slot.id in lay.keep:
            return True  # 0.4.1: a goal rule's slot (grip, core) is kept too
        st = self.strategy
        if lay is not None and mine & lay.protect:
            if not for_keep:
                return True
            week = {
                x
                for q in self.picks
                if q is not p and q.item is not None
                for x in (q.slot.pattern.value, q.item.pattern)
            }
            if mine & lay.protect - week:
                return True
        if st is None:
            return False
        if for_keep:
            soft = False

        def others(same_session: bool) -> set[str]:
            return {
                x
                for q in self.picks
                if q is not p and q.item is not None
                and (not same_session or q.template == p.template)
                for x in (q.slot.pattern.value, q.item.pattern)
            }  # fmt: skip

        every = set(st.required_every_session)
        if soft:  # a preset's every-session pattern too (pull_priority: a row each session)
            every |= {
                pat.value
                for _n, preset in active_presets(self.rules, all_presets(st))
                for req in preset.every_session
                if not req.optional
                for pat in req.match.patterns
            }
        if mine & every - others(True):
            return True
        return bool(mine & set(st.required_patterns) - others(False))

    def _trim_volume(self, picks: list[_Pick], removed: dict[str, list[RemovedSlot]]) -> None:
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
                # within the range first; one set below it at most (reason volume_limit);
                # 0.4.0: never down to one set for a non-main item (no one-set extras)
                low = sets_range(p.dose, p.item.role, self.modifier, trims=1).min
                if p.item.role != "main":
                    low = max(low, min(NO_ONE_SET, p.item.sets))
                if weight and p.item.sets > low:
                    options.append((ROLE_ORDER[p.item.role], weight, p))
            drop: list[_Pick] = []
            if not options or all(p.item.role == "main" for _r, _w, p in options):
                # 0.4.0: drop an accessory of the muscle before a main loses a set (not the
                # last item of a required pattern, not a protected one)
                drop = [
                    p for p in picks
                    if p.item is not None and p.item.role == "accessory" and p.dose is not None
                    and not self._protected(p)
                    and muscle in self.ctx.catalogue.get(p.item.exercise_id).muscles.primary
                ]  # fmt: skip
                if not drop and not options:  # last: a preset's every-session extra (a warning)
                    drop = [
                        p for p in picks
                        if p.item is not None and p.item.role == "accessory"
                        and p.dose is not None and not self._protected(p, soft=False)
                        and muscle in self.ctx.catalogue.get(p.item.exercise_id).muscles.primary
                    ]  # fmt: skip
                if not drop and not options:
                    raise PlanRejected("volume", "error.volume_over_maximum", {"muscle": muscle})
            if not options or (drop and all(p.item.role == "main" for _r, _w, p in options)):
                p = max(drop, key=lambda q: (q.slot_index, q.template))
                removed[p.template].append(
                    RemovedSlot(
                        slot_id=p.slot.id, pattern=p.slot.pattern.value, reason="volume_limit"
                    )
                )
                self.used.pop(p.item.exercise_id, None)
                p.item = None
                continue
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
        remaining = self.budget - self._seconds(picks)
        if setting == "auto" and remaining < fin.auto_min_remaining:
            removed.append(
                RemovedSlot(slot_id=slot.id, pattern=slot.pattern.value, reason="finisher_no_time")
            )
            return
        fmt = fin.formats.intervals
        interval = fmt.work + fmt.rest
        duration = min(fin.duration.max, max(fin.duration.min, remaining))
        fit = int(max(fin.duration.min // interval, duration // interval))
        reasons = [Reason(code="fits_equipment")]
        goal_pick = self._goal_finisher(template, picks)
        if goal_pick is not None:  # 0.4.2: the goal's finishers (hangs, core holds)
            ex = goal_pick
            ranked = [(ex, self._candidate(slot_pick, ex))]
            reasons.append(Reason(code=GOAL_FINISHER))
        else:
            ranked, _ = self._rank(slot_pick, slot.pattern.value, dose=None)
            if not ranked:
                removed.append(
                    RemovedSlot(slot_id=slot.id, pattern=slot.pattern.value, reason="no_candidate")
                )
                return
            ex = ranked[0][0]
        rounds = fit if fin.rounds is None else min(fit, self._finisher_rounds(ex.id, slot.id))
        if self.modifier is not None and self.modifier.kind == "deload_week":
            reasons.append(Reason(code=self.modifier.reason_code))
        self.finishers.append(ex.id)
        self.used.setdefault(ex.id, slot.id)
        slot_pick.item = PlanItem(
            block="finisher",
            order=slot_pick.slot_index,
            slot_id=slot.id,
            slot_pattern=slot.pattern.value,
            pattern=ex.pattern if goal_pick is not None else slot.pattern.value,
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

    def _finisher_logs(self, exercise_id: str | None = None) -> list:
        """Finisher logs, newest first (one exercise's or all), without the deload weeks'."""
        log = self.ctx.log
        logs = log.last(exercise_id) if exercise_id else [
            x for rows in log.by_exercise.values() for x in rows
        ]  # fmt: skip
        light = {self.rules.deload.scheduled.reason_code, self.rules.deload.reactive.reason_code}
        out = [
            x for x in logs
            if x.sets and x.prescribed is not None and x.prescribed.role == "finisher"
            and not light & {r.code for r in x.prescribed.reasons}
        ]  # fmt: skip
        return sorted(out, key=lambda x: x.date, reverse=True)

    def _finisher_rounds(self, exercise_id: str, slot_id: str) -> int:
        """§4.1 (0.8.0): the rounds from the logs. All of them completed last time: one more (not
        in a lighter week); fewer: the logged number again. A new block starts one below the
        last completed rounds. Not logged yet in this block: as planned last week."""
        cfg = self.rules.session.finisher.rounds
        start = cfg.start[self.level]
        wf, mod = self.ctx.week_focus, self.modifier
        n = wf.week_index if wf is not None else None
        logs = self._finisher_logs(exercise_id)
        if n == 1:
            logs = logs or self._finisher_logs()
            rounds = max(start, len(logs[0].sets) + cfg.new_block_delta) if logs else start
        else:
            since = self.ctx.request.week_start - timedelta(weeks=n - 1) if n else None
            if logs and (since is None or logs[0].date >= since):
                done = len(logs[0].sets)
                full = done >= logs[0].prescribed.sets
                rounds = done + cfg.step if full and mod is None else done
            else:
                old = self.block_prev.items.get(slot_id) if self.block_prev is not None else None
                planned = old is not None and old.role == "finisher"
                rounds = old.sets if planned and not self.block_prev.is_deload else start
        rounds = max(cfg.min, min(cfg.max, rounds))
        if mod is not None and mod.kind == "deload_week":
            rounds = max(cfg.min, int(rounds * cfg.deload_factor + 0.5))
        return rounds

    def _goal_finisher(self, template: str, picks: list[_Pick]) -> Exercise | None:
        """0.4.2: the first of the goal's `finishers` that passes the §10.1 filters for its own
        pattern, is not in this session already and (§7) is not grip-heavy before a climbing
        day; one not yet used as a finisher this week first. None: the conditioning slot."""
        goal = self.ctx.rules.goals.get(getattr(self.strategy, "goal_id", None))
        if goal is None or not goal.finishers:
            return None
        here = {p.item.exercise_id for p in picks if p.item is not None}
        grip = self.rules.recovery.climbing_day.grip_heavy
        slot = next((p.slot.id for p in picks if p.slot.role is Role.finisher), "")
        last = self.kept_prev.slots.get(slot) if self.kept_prev is not None else None
        options = []
        for i, eid in enumerate(goal.finishers):
            ex = self.ctx.catalogue.get(eid)
            if ex is None or ex.id in here or ex.measure != "seconds":
                continue
            if not self.rules.templates.allows(template, ex.pattern):
                continue  # 0.7.0 (§3.5): a hang in an upper session, a wall sit in a lower one
            if exclusion(ex, ex.pattern, self.rctx, None) is not None or ex.id in self.avoid:
                continue
            if (
                grip is not None
                and template in self.before_climb
                and (set(ex.muscles.primary) & set(grip.primary_muscles))
            ):
                continue
            # 0.8.0: a block (and the next one) keeps the slot's finisher, so its rounds progress
            options.append((ex.id != last, ex.id in self.finishers, i, ex))
        return min(options, key=lambda t: t[:3])[3] if options else None

    def _item_cap(self, picks: list[_Pick], removed: list[RemovedSlot]) -> None:
        """0.3.1: at most `max_items_per_session` items, the finisher included. Over it (preset
        slots), the finisher goes first, then accessories from the last one, keeping protected
        patterns and required patterns while others are left (removed slot `item_cap`)."""
        cap = self.rules.session.max_items_per_session
        required = (
            set(self.strategy.required_patterns) | set(self.strategy.required_every_session)
            if self.strategy is not None
            else set()
        )
        protect = self.layout.protect if self.layout is not None else set()
        keep = self.layout.keep if self.layout is not None else set()

        soft = self.layout.soft if self.layout is not None else set()

        def rank(p: _Pick) -> tuple:
            pat = p.slot.pattern.value
            if p.slot.id in soft:
                return (-1, -p.slot_index)  # 0.5.0: "when time allows" items go first
            if p.slot.role is Role.finisher:
                return (0, 0)
            # 0.4.1: a goal rule's slot (grip, core) replaces a lower-value accessory
            return (1 + (pat in protect) + (pat in required) + 3 * (p.slot.id in keep),
                    -p.slot_index)  # fmt: skip

        while True:
            live = [p for p in picks if p.item is not None]
            if len(live) <= cap:
                return
            options = [p for p in live if p.slot.role in (Role.finisher, Role.accessory)]
            if not options:
                return
            p = min(options, key=rank)
            removed.append(
                RemovedSlot(slot_id=p.slot.id, pattern=p.slot.pattern.value, reason="item_cap")
            )
            self.used.pop(p.item.exercise_id, None)
            p.item = None

    def _seconds_items(self, items) -> int:
        return session_seconds(items, self.ctx.catalogue, self.rules, self.minutes)

    def _seconds(self, picks: list[_Pick]) -> int:
        return session_seconds(
            (p.item for p in picks if p.item is not None),
            self.ctx.catalogue,
            self.rules,
            self.minutes,
        )

    # --- 9. time budget (§4 reduction order) ----------------------------------------------

    def _take_sets(self, picks: list[_Pick]) -> None:
        """0.5.2 (`take_set_from`): a goal rule's added item takes one set from an item of the
        given role and pattern in its session (racket: the wrist item, hip thrust 3 → 2), within
        that item's set range. Reason `goal_item_room`."""
        lay = self.layout
        if lay is None or not lay.take_set:
            return
        for q in picks:
            if q.item is None or q.slot.id not in lay.take_set:
                continue
            role, patterns = lay.take_set[q.slot.id]
            for p in picks:
                it = p.item
                if it is None or p is q or it.role != role or not p.dose:
                    continue
                if not {p.slot.pattern.value, it.pattern} & patterns:
                    continue
                floor = sets_range(p.dose, it.role, self.modifier).min
                if it.sets - 1 < floor:
                    continue
                p.item = it.model_copy(update={
                    "sets": it.sets - 1,
                    "reasons": _dedupe([*it.reasons, Reason(code="goal_item_room")]),
                })  # fmt: skip
                break

    def _room_for_goal_rules(self, picks: list[_Pick], budget: float, removed) -> bool:
        """0.4.1: before rejecting a session that holds a goal rule's item (grip, core), that
        item replaces a preset's accessory whose pattern the week still has in another session
        (each pattern gives way once a week, the last item first). True when it then fits."""
        keep = self.layout.keep if self.layout is not None else set()
        if not any(p.item is not None and p.slot.id in keep for p in picks):
            return False
        yielded: set[str] = self.__dict__.setdefault("_yielded", set())
        for p in sorted(picks, key=lambda q: -q.slot_index):
            if self._seconds(picks) <= budget:
                break
            if p.item is None or p.item.role != "accessory":
                continue
            mine = {p.slot.pattern.value, p.item.pattern}
            if mine & yielded or self._protected(p, for_keep=True):
                continue
            yielded |= mine
            removed.append(
                RemovedSlot(slot_id=p.slot.id, pattern=p.slot.pattern.value,
                            reason="time_budget_trim")
            )  # fmt: skip
            self.used.pop(p.item.exercise_id, None)
            p.item = None
        return self._seconds(picks) <= budget

    def _time_budget(self, template: str, picks: list[_Pick], removed: list[RemovedSlot]) -> None:
        budget = self.budget
        soft = self.layout.soft if self.layout is not None else set()
        for p in sorted(picks, key=lambda q: -q.slot_index):  # 0.5.0: "when time allows" first
            if self._seconds(picks) <= budget:
                break
            if p.item is None or p.slot.id not in soft:
                continue
            if self._protected(p):  # 0.5.1: the week's last item of a required pattern
                continue
            removed.append(
                RemovedSlot(slot_id=p.slot.id, pattern=p.slot.pattern.value,
                            reason="time_budget_trim")
            )  # fmt: skip
            self.used.pop(p.item.exercise_id, None)
            p.item = None
        for step in self.rules.session.reduction_order:
            if self._seconds(picks) <= budget:
                return
            variant = bool(set(step.also_variants) & set(self.rctx.dosing_variants))
            if self.mode in step.not_in_modes or (
                step.only_short and not self.short and not variant
            ):
                continue
            if step.only_variants and not set(step.only_variants) & set(self.rctx.dosing_variants):
                continue
            action = step.action
            if action == "reject":
                if self._room_for_goal_rules(picks, budget, removed):
                    return
                raise PlanRejected(
                    "time_budget",
                    step.message_key or "error.time_budget_too_short",
                    {
                        "template": template,
                        "max_session_min": str(self.ctx.request.max_session_min),
                    },
                )
            if action == "remove_one":
                # 0.4.0: drop items one at a time, the last one first, until the session fits
                # (instead of leaving one-set extras); required / protected patterns stay.
                for p in sorted(picks, key=lambda q: -q.slot_index):
                    if self._seconds(picks) <= budget:
                        break
                    if p.item is None or step.role is None or p.item.role != step.role.value:
                        continue
                    if self._protected(p):
                        continue
                    removed.append(
                        RemovedSlot(
                            slot_id=p.slot.id,
                            pattern=p.slot.pattern.value,
                            reason=step.reason_code or "time_budget_trim",
                        )
                    )
                    self.used.pop(p.item.exercise_id, None)
                    p.item = None
                continue
            for p in picks:
                if p.item is None:
                    continue
                hit = (step.role is not None and p.item.role == step.role.value) or (
                    step.pattern is not None and p.item.slot_pattern == step.pattern.value
                )
                if not hit:
                    continue
                if (step.only_variants or (variant and not self.short)) and (
                    self._seconds(picks) <= budget
                ):
                    break  # 0.5.0: a step run for a dosing variant takes only what it needs
                if action == "remove":
                    if self.layout is not None and p.slot.pattern.value in self.layout.protect:
                        continue  # a preset protects this pattern (e.g. shoulder_health)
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
                    if step.min_sets:  # 0.4.0: no one-set extras
                        floor = max(floor, min(step.min_sets, p.item.sets))
                    core = [q.core_sets for _, q in self.presets if q.core_sets]
                    if (
                        core
                        and p.item.role == "accessory"
                        and p.item.pattern in ("core_ext", "core_rot")
                    ):
                        floor = max(floor, min(max(core), p.item.sets))  # 0.5.2: trunk core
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
                    estimated_min=shown_minutes(
                        session_seconds(items, self.ctx.catalogue, self.rules, self.minutes),
                        self.ctx.time_factor,
                    ),
                    items=[it.model_copy() for it in items],
                    removed=list(removed[name]),
                )
            )
        return sessions

    def _volume(self, sessions: list[PlanSession]) -> dict[str, VolumeLine]:
        self.warnings.extend(self.volume_warnings(sessions))
        return volume_lines(sessions, self.rctx)

    def volume_warnings(self, sessions, lighter: bool = False) -> list[PlanWarning]:
        """§6 minimums (0.3.1: scaled, see `minimum_factor`) of the trained muscles: one
        warning for one muscle, one grouped warning for several. None in a modifier week;
        0.4.1 `lighter` (strategist): computed in a lighter week too, marked suppressed.
        0.4.2: the muscles of the active presets' `quiet_volume_muscles` (legs at maintenance)
        get their own warning, marked suppressed. 0.5.1: the goal's `quiet_volume_muscles` too."""
        if self.modifier is not None and not lighter:
            return []
        low = below_minimum(sessions, self)
        quiet = self.quiet_muscles
        out = self._volume_warnings(sessions, low - quiet)
        if lighter:
            out = [w.model_copy(update={"suppressed": True}) for w in out]
        held = self._volume_warnings(sessions, low & quiet)
        return out + [w.model_copy(update={"suppressed": True}) for w in held]

    @property
    def quiet_muscles(self) -> set[str]:
        """0.4.2: the active presets' `quiet_volume_muscles`; 0.5.1: and the goal's (muscles
        lighter on purpose: their §6 minimum warnings are kept but suppressed)."""
        quiet = {m for _, p in self.presets for m in p.quiet_volume_muscles}
        goal = self.rules.goals.get(getattr(self.strategy, "goal_id", None) or "")
        return quiet | set(goal.quiet_volume_muscles if goal is not None else ())

    def _volume_warnings(self, sessions, low: set[str]) -> list[PlanWarning]:
        if not low:
            return []
        lines = volume_lines(sessions, self.rctx)
        if len(low) == 1:
            m = next(iter(low))
            return [
                PlanWarning(
                    code="volume_below_minimum",
                    params={
                        "muscle": m,
                        "sets": f"{lines[m].sets:g}",
                        "minimum": str(lines[m].minimum),
                    },
                )
            ]
        order = sorted(low, key=lambda m: (lines[m].sets - lines[m].minimum, m))
        return [
            PlanWarning(
                code="volume_below_minimum_group",
                params={"count": str(len(order)), "muscles": ",".join(order)},
            )
        ]


def below_minimum(sessions, run: "_Run") -> set[str]:
    """Trained muscles (primary of a work item) below their scaled §6 minimum. Muscles under a
    mode cap are low on purpose (e.g. climbing lats)."""
    lines = volume_lines(sessions, run.rctx)
    trained = {
        m
        for s in sessions
        for it in s.items
        if it.role != "finisher"
        for m in run.ctx.catalogue.get(it.exercise_id).muscles.primary
    }
    caps = run.rules.volume.mode_caps.get(run.mode, ())
    return {
        m
        for m, line in lines.items()
        if m in trained and line.sets < line.minimum and not any(m in cap.muscles for cap in caps)
    }


def _names_exercises(match: Match) -> bool:
    """0.8.0: a rule that asks for these very exercises (a dead hang), not for a kind of them."""
    return bool(match.ids) and not match.patterns


def _closeness(old: Exercise, new: Exercise) -> float:
    """0.8.0 (§10.5): how close `new` is to an exercise another setup can't do: a listed
    substitute or ladder neighbour, the same main muscles, sides, difficulty and load type."""
    a, b = set(old.muscles.primary), set(new.muscles.primary)
    linked = new.id in {*old.substitutes, old.easier, old.harder} or old.id in new.substitutes
    return (
        2.0 * linked
        + len(a & b) / max(1, len(a | b))
        + 0.5 * (old.unilateral == new.unilateral)
        + 0.5 * (old.load == new.load)
        - 0.25 * abs(old.difficulty - new.difficulty)
    )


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
