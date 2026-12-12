"""Strategy layouts and emphasis minimums (rules §17, emphasis.yaml; TASK-012).

Shared by the strategist planner and the validator, so both derive the same session layout from
the same inputs: the goal mode, the strategy's presets and required patterns, the order of the
sessions and the sessions next to a climbing day.

- `active_presets` – the presets that apply (known, at most `max_presets`, conflicts dropped)
- `strategy_layout` – the templates with the preset slot changes (swaps, promotions, added
  slots), plus the pick-level restrictions (`restrict` fixes) for the planner
- `unmet` – the emphasis minimums a finished week does not meet (they become warnings)
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta

from app.exercises.models import Catalogue
from app.plans.schema import WEEKDAYS, PlanItem
from app.rules.models import GoalMode, Match, Pattern, Preset, Role, RuleSet, Slot
from app.validator.rules_math import RuleContext, weekly_volume

UPPER_BODY = frozenset({"h_push", "v_push", "h_pull", "v_pull"})
LOWER_BODY = frozenset({"squat", "lunge", "hinge"})


@dataclass
class Layout:
    templates: dict[str, tuple[Slot, ...]]
    restrict: dict[str, list[tuple[str, Match]]] = field(default_factory=dict)  # slot -> rules
    changed: set[str] = field(default_factory=set)  # slot ids changed or added (emphasis_swap)
    protect: set[str] = field(default_factory=set)  # patterns the time budget must not remove
    keep: set[str] = field(default_factory=set)  # 0.4.1: slots of goal rules (never trimmed)
    # 0.4.1: added slots filled only when the week has no item of the match yet
    optional: dict[str, Match] = field(default_factory=dict)
    # 0.5.0: slots of `optional` requirements ("when time allows"): never protected
    soft: set[str] = field(default_factory=set)
    # 0.5.1: templates the day before the week's key sport day (recovery.yaml sport_day_light)
    light: set[str] = field(default_factory=set)
    # 0.5.2: added slot -> (role, patterns) of the item in its session that gives it a set
    take_set: dict[str, tuple[str, frozenset[str]]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def active_presets(rules: RuleSet, names: Iterable[str]) -> list[tuple[str, Preset]]:
    """Known presets in the given order, at most `max_presets` focus presets (0.4.1: goal
    rules, `internal`, are not counted); a preset that conflicts with an earlier one is dropped
    (the first listed wins)."""
    e = rules.emphasis
    out: list[tuple[str, Preset]] = []
    focus = 0
    for name in names:
        preset = e.presets.get(name)
        if preset is None or any(n == name for n, _ in out):
            continue
        if any(name in p.conflicts or n in preset.conflicts for n, p in out):
            continue
        if not preset.internal:
            if focus >= e.max_presets:
                continue
            focus += 1
        out.append((name, preset))
    return out


def all_presets(strategy) -> list[str]:
    """The focus presets and the goal rules (0.4.1) of a strategy or its stored dict."""
    if strategy is None:
        return []
    if isinstance(strategy, dict):
        return [*strategy.get("emphasis", []), *strategy.get("goal_rules", [])]
    return [*strategy.emphasis, *strategy.goal_rules]


def skipped_balances(rules: RuleSet, mode: GoalMode, names: Iterable[str]) -> set[tuple[str, str]]:
    """(preset, balance id) not applied in this mode (emphasis.yaml compatibility, 0.3.1)."""
    names = list(names)
    out: set[tuple[str, str]] = set()
    for c in rules.emphasis.compatibility:
        if c.skip_balances and c.applies(mode, names):
            out |= {(p, b) for p in c.presets for b in c.skip_balances}
    return out


def dropped_presets(rules: RuleSet, names: Iterable[str]) -> list[str]:
    kept = {n for n, _ in active_presets(rules, names)}
    return [n for n in names if n not in kept]


def rule_patterns(q) -> set[str]:
    """0.7.0 (§3.5): the patterns a per-session rule is about (its match, the slots it may
    restrict, what it adds). Empty: no pattern (it applies to every session)."""
    out = {p.value for p in q.match.patterns} | {p.value for p in q.restrict_patterns}
    if getattr(q, "add", None) is not None:
        out |= {p.value for p in q.add.patterns}
    return out


def takes(rules: RuleSet, template: str | None, patterns: Iterable[str]) -> bool:
    """0.7.0 (§3.5): whether a session of `template` takes a rule about `patterns`: a full-body
    session always, a split session when its region has one of them."""
    patterns = set(patterns)
    if template is None or not patterns:
        return True
    return any(rules.templates.allows(template, p) for p in patterns)


def accessory_dosing(pattern: str) -> str:
    if pattern.startswith("core"):
        return "core"
    return "shoulder" if pattern == "shoulder" else "accessory"


def strategy_layout(
    rules: RuleSet,
    mode: GoalMode,
    emphasis: Sequence[str],
    required: Sequence[str],
    order: Sequence[str],
    blocked: Iterable[int] = (),
    short: bool = False,
    every_session: Sequence[str] = (),
    sport_blocked: Iterable[int] = (),
    light: Iterable[int] = (),
    heavy: int | None = None,
) -> Layout:
    """The week's templates after the preset changes. `order` is the template of every session
    in week order; `blocked` the session indexes next to a climbing day (no `v_pull` main is
    swapped into their template, §7). `short`: the short template variants (0.4.0).
    `every_session`: patterns the goal needs in every session (goals.yaml, 0.4.0).
    `sport_blocked` (0.5.0): session indexes the day before an other-sport day with no jumps
    (recovery.yaml sport_days): a `not_before_sport` add never goes there.
    `light` / `heavy` (0.5.1): session indexes the day before the week's key sport day and the
    session furthest from the next sport day (`light_sessions`): the light templates keep at
    most `max_lower_items` lower-body slots; the others move to the heavy template."""
    base = rules.templates.resolved(mode, short=short)
    names = list(dict.fromkeys(order))
    slots: dict[str, list[Slot]] = {n: list(base[n]) for n in names}
    lay = Layout(templates={})
    avoid = rules.recovery.climbing_day.avoid
    blocked_names = {order[i] for i in blocked if 0 <= i < len(order)}
    no_jump_names = {order[i] for i in sport_blocked if 0 <= i < len(order)}
    occurrences = {n: sum(1 for o in order if o == n) for n in names}
    counter = {"n": 0}

    def add_slot(name: str, pattern: str, role: str, dosing: str, why: str,
                 keep: bool = False, soft: bool = False) -> Slot:  # fmt: skip
        counter["n"] += 1
        sid = f"{name}E{counter['n']}"
        slot = Slot(id=sid, pattern=Pattern(pattern), role=Role(role), dosing=dosing)
        items = slots[name]
        fin = next((i for i, s in enumerate(items) if s.role is Role.finisher), len(items))
        items.insert(fin, slot)
        lay.changed.add(sid)
        if keep:
            lay.keep.add(sid)
        if soft:
            lay.soft.add(sid)
        lay.notes.append(f"{why}: added {pattern} to session {name}")
        return slot

    def replace(name: str, idx: int, why: str, **update) -> Slot:
        new = slots[name][idx].model_copy(update=update)
        slots[name][idx] = new
        lay.changed.add(new.id)
        lay.notes.append(f"{why}: slot {new.id} -> {new.pattern.value} {new.role.value}")
        return new

    def has_main(name: str, pattern: str) -> bool:
        return any(s.pattern.value == pattern and s.role is Role.main for s in slots[name])

    def pattern_slots(name: str, patterns: set[str], role: str = "any") -> list[int]:
        idx = [
            i
            for i, s in enumerate(slots[name])
            if s.pattern.value in patterns and s.role is not Role.finisher
        ]
        if role == "main":
            return [i for i in idx if slots[name][i].role is Role.main]
        rank = {Role.secondary: 0, Role.accessory: 1, Role.main: 2}
        return sorted(idx, key=lambda i: (rank.get(slots[name][i].role, 3), i))

    def restricted(slot_id: str) -> bool:
        return slot_id in lay.restrict

    def serves(slot_id: str, match: Match) -> bool:
        """0.5.1: a restricted slot still takes a weekly restriction whose match implies each
        of its restrictions (a split squat is also the session's single-leg item)."""
        return all(_implies(match, m) for _k, m in lay.restrict.get(slot_id, []))

    def add_target(add, among: Sequence[str] | None = None) -> str:
        """0.4.2: where a weekly add goes: the last template, or the one with the fewest slots
        (the session with the most time left; ties: the later one). 0.5.0: `among` limits the
        templates (spread adds, sport days)."""
        pool = list(among) if among else names
        fit = [n for n in pool if takes(rules, n, {p.value for p in add.patterns})]
        pool = fit or pool  # 0.7.0 (§3.5): a session of the add's region
        if add.take_set_from is not None:  # 0.5.2: a session with the item that gives a set
            t = add.take_set_from
            pats = {x.value for x in t.patterns}
            with_item = [
                n for n in pool
                if any(s.role.value == t.role and s.pattern.value in pats for s in slots[n])
            ]  # fmt: skip
            pool = with_item or pool
        if add.session == "fewest_items":
            return min(reversed(pool), key=lambda n: len(slots[n]))
        return pool[-1]

    for pname, preset in active_presets(rules, emphasis):
        # 0.3.1: preset slot changes (e.g. posterior_chain: C4 → hinge), before the requirements
        for c in preset.slot_changes:
            for n in names:
                for i, s in enumerate(slots[n]):
                    if s.id == c.slot and s.pattern != c.replace_pattern:
                        replace(n, i, f"{pname}.slot_changes", pattern=c.replace_pattern)
    for pname, preset in active_presets(rules, emphasis):
        lay.protect |= {p.value for p in preset.protect}
        # main_sessions: swaps and promotions
        for m in preset.main_sessions:
            pattern = m.pattern.value
            fit = [o for o in order if rules.templates.allows(o, pattern)]  # 0.7.0: its region
            need = len(fit) if m.min == "all" else min(m.min, len(fit))
            have = sum(occurrences[n] for n in names if has_main(n, pattern))
            for n in names:
                if have >= need:
                    break
                if has_main(n, pattern) or not rules.templates.allows(n, pattern):
                    continue
                if (
                    n in blocked_names
                    and pattern == avoid.pattern.value
                    and avoid.role is Role.main
                ):
                    continue  # §7: no v_pull main next to a climbing day
                done = False
                if m.promote:
                    for i, s in enumerate(slots[n]):
                        if s.pattern.value == pattern and s.role is Role.secondary:
                            replace(n, i, f"{pname}.{m.id}", role=Role.main, dosing="main")
                            done = True
                            break
                if not done and m.swap_from:
                    froms = {p.value for p in m.swap_from}
                    for i, s in enumerate(slots[n]):
                        if s.role is Role.main and s.pattern.value in froms:
                            replace(n, i, f"{pname}.{m.id}", pattern=m.pattern)
                            done = True
                            break
                if done:
                    have += occurrences[n]
        # 0.5.0: at most `max` sessions with a main of the pattern (later ones swapped)
        for mx in preset.max_main_sessions:
            have = 0
            for n in names:
                idx = [i for i, s in enumerate(slots[n])
                       if s.role is Role.main and s.pattern == mx.pattern]  # fmt: skip
                if not idx:
                    continue
                if have + occurrences[n] <= mx.max:
                    have += occurrences[n]
                    continue
                for i in idx:
                    replace(n, i, f"{pname}.{mx.id}", pattern=mx.swap_to)
        # every_session requirements
        for q in preset.every_session:
            key = f"{pname}.{q.id}"
            patterns = {p.value for p in q.match.patterns}
            pick_level = bool(q.match.ids or q.match.muscles or q.match.unilateral is not None)
            for si, n in enumerate(names):
                if not takes(rules, n, rule_patterns(q)):
                    continue  # 0.7.0 (§3.5): a lower session has no shoulder rule (and back)
                # 0.5.1: `rotate` – this session's own match (arms: biceps, side delts, triceps)
                here = q.rotate[si % len(q.rotate)] if q.rotate else q.match
                if not pick_level:
                    count = len(pattern_slots(n, patterns, q.role))
                    if "restrict" in q.fix and q.restrict_patterns and q.add is not None:
                        # 0.5.0: the session's own slot of `restrict_patterns` becomes the
                        # pattern (rotation_core: the front core slot becomes rotation)
                        convert = {p.value for p in q.restrict_patterns}
                        for i in pattern_slots(n, convert, q.role):
                            if count >= q.min:
                                break
                            if slots[n][i].role is not Role(q.add.role):
                                continue
                            replace(n, i, key, pattern=q.add.patterns[0])
                            count += 1
                    if preset.internal:  # 0.4.1: the template's own slot serves the goal rule
                        lay.keep.update(
                            slots[n][i].id for i in pattern_slots(n, patterns, q.role)[: q.min]
                        )
                    for _ in range(max(0, q.min - count)):
                        if "add" in q.fix and q.add is not None:
                            pat = (
                                q.add.patterns[si % len(q.add.patterns)].value
                                if q.add.alternate
                                else _add_pattern(q.add.patterns, slots[n], rules, n)
                            )
                            add_slot(n, pat, q.add.role, q.add.dosing, key,
                                     keep=preset.internal, soft=q.optional)  # fmt: skip
                    continue
                found = 0
                if "restrict" in q.fix:
                    for i in pattern_slots(n, patterns, q.role):
                        if found >= q.min:
                            break
                        sid = slots[n][i].id
                        if restricted(sid) and not preset.internal:  # goal rules stack (soft)
                            # 0.5.0: a slot restricted by the same rule of another preset
                            # serves both (single-leg work of leg_endurance and single_leg)
                            if any(m == q.match for _k, m in lay.restrict[sid]):
                                found += 1
                            continue
                        lay.restrict.setdefault(sid, []).append((key, here))
                        if preset.internal:
                            lay.keep.add(sid)
                        found += 1
                    # 0.4.1: a goal rule turns the session's own slot of `restrict_patterns`
                    # (its front core item) into the add pattern (side core), instead of adding
                    convert = {p.value for p in q.restrict_patterns}
                    for i in pattern_slots(n, convert, q.role) if q.add is not None else []:
                        if found >= q.min:
                            break
                        if slots[n][i].role is not Role(q.add.role):
                            continue
                        s = replace(n, i, key, pattern=q.add.patterns[0])
                        lay.restrict.setdefault(s.id, []).append((key, q.match))
                        lay.keep.add(s.id)
                        found += 1
                while found < q.min and "add" in q.fix and q.add is not None:
                    pat = (
                        q.add.patterns[si % len(q.add.patterns)].value
                        if q.add.alternate  # 0.5.0: lateral_power, a lunge / squat in turn
                        else _add_pattern(q.add.patterns, slots[n], rules, n)
                    )
                    s = add_slot(n, pat, q.add.role, q.add.dosing, key,
                                 keep=preset.internal, soft=q.optional)  # fmt: skip
                    lay.restrict.setdefault(s.id, []).append((key, here))
                    found += 1
        # weekly requirements
        for q in preset.weekly:
            key = f"{pname}.{q.id}"
            patterns = {p.value for p in q.match.patterns}
            pick_level = bool(q.match.ids or q.match.muscles or q.match.unilateral is not None)
            if not pick_level:
                count = sum(occurrences[n] * len(pattern_slots(n, patterns, q.role)) for n in names)
                if preset.internal:
                    lay.keep.update(
                        slots[n][i].id for n in names for i in pattern_slots(n, patterns, q.role)
                    )
                if count < q.min and "add" in q.fix and q.add is not None:
                    n = add_target(q.add)
                    for _ in range(q.min - count):
                        add_slot(n, _add_pattern(q.add.patterns, slots[n], rules, n), q.add.role,
                                 q.add.dosing, key, keep=preset.internal)  # fmt: skip
                continue
            found = 0
            if "restrict" in q.fix:
                # one slot per template first (spread over the week), then more
                for _round in range(2):
                    for n in names:
                        if found >= q.min:
                            break
                        where = {p.value for p in q.restrict_patterns} or patterns or LOWER_BODY
                        if not takes(rules, n, where):
                            continue  # 0.7.0 (§3.5)
                        free = [
                            i for i in pattern_slots(n, where, q.role)
                            if not restricted(slots[n][i].id)
                        ] or [  # 0.5.1: then a slot it serves too
                            i for i in pattern_slots(n, where, q.role)
                            if q.match.ids and serves(slots[n][i].id, q.match)
                        ]  # fmt: skip
                        if free:
                            sid = slots[n][free[0]].id
                            lay.restrict.setdefault(sid, []).append((key, q.match))
                            if preset.internal:
                                lay.keep.add(sid)
                            found += occurrences[n]
            backup = bool(q.restrict_patterns) and found >= q.min  # the restrict may not fit
            if (found < q.min or backup) and "add" in q.fix and q.add is not None:
                # 0.5.0: `min - found` slots, each in another session (wall sit twice a week);
                # a plyometric add never the day before an other-sport day
                need = 1 if backup else q.min - found
                pool = [n for n in names if not (q.not_before_sport and n in no_jump_names)]
                done: list[str] = []
                for _ in range(need):
                    free = [n for n in pool if n not in done] or pool
                    if not free:
                        break
                    n = add_target(q.add, free)
                    done.append(n)
                    s = add_slot(n, _add_pattern(q.add.patterns, slots[n], rules, n), q.add.role,
                                 q.add.dosing, key, keep=preset.internal,
                                 soft=q.optional)  # fmt: skip
                    lay.restrict.setdefault(s.id, []).append((key, q.match))
                    if (t := q.add.take_set_from) is not None:
                        lay.take_set[s.id] = (t.role, frozenset(x.value for x in t.patterns))
                    if backup:
                        lay.optional[s.id] = q.match
    # 0.4.0: the goal's patterns of every session (e.g. first pull-up: v_pull)
    for p in every_session:
        if p not in {x.value for x in Pattern} or p == "conditioning":
            continue
        for n in names:
            if not rules.templates.allows(n, p):
                continue  # 0.7.0 (§3.5): the goal's upper pattern in the upper sessions
            if not any(s.pattern.value == p for s in slots[n]):
                add_slot(n, p, "accessory", accessory_dosing(p), f"goal.every_session.{p}")
    # required patterns: an item of each somewhere in the week
    for p in required:
        if p not in {x.value for x in Pattern} or p == "conditioning":
            continue
        if any(s.pattern.value == p for n in names for s in slots[n]):
            continue
        where = [n for n in names if rules.templates.allows(n, p)] or names  # 0.7.0
        add_slot(where[-1], p, "accessory", accessory_dosing(p), f"required.{p}")
    _light_pass(rules, order, light, heavy, slots, lay, add_slot, required)
    lay.templates = {n: tuple(s) for n, s in slots.items()}
    return lay


def _light_pass(
    rules: RuleSet, order, light, heavy, slots, lay: Layout, add_slot, required=()
) -> None:
    """0.5.1 (recovery.yaml sport_day_light): a light template keeps at most `max_lower_items`
    lower-body slots (first a required pattern the heavy template lacks, then mains); the
    others move to the heavy template (mains become
    secondaries), with their restrictions, as "when time allows" slots."""
    rule = rules.recovery.sport_day_light
    light_names = {order[i] for i in light if 0 <= i < len(order)}
    if rule is None or not light_names:
        return
    heavy_name = order[heavy] if heavy is not None and 0 <= heavy < len(order) else None
    if heavy_name in light_names:
        heavy_name = None
    lower_all = [p.value for p in rule.lower_patterns]
    if heavy_name is not None and not all(rules.templates.allows(heavy_name, p) for p in lower_all):
        # 0.7.0 (§3.5): the legs move to a lower session, never to an upper one
        lowers = [n for n in dict.fromkeys(order) if n not in light_names
                  and all(rules.templates.allows(n, p) for p in lower_all)]  # fmt: skip
        heavy_name = lowers[-1] if lowers else None
    lay.light |= light_names
    lower = {p.value for p in rule.lower_patterns}
    rank = {Role.main: 0, Role.secondary: 1, Role.accessory: 2}
    for n in dict.fromkeys(order):
        if n not in light_names:
            continue
        idx = [i for i, s in enumerate(slots[n])
               if s.pattern.value in lower and s.role is not Role.finisher]  # fmt: skip
        there = {s.pattern.value for s in slots.get(heavy_name, ())} if heavy_name else set()
        need = set(required) - there

        here = slots[n]
        ranked = sorted(
            idx, key=lambda i: (here[i].pattern.value not in need, rank.get(here[i].role, 3), i)
        )
        keep = set(ranked[: rule.max_lower_items])
        moved = [slots[n][i] for i in idx if i not in keep]
        slots[n] = [s for i, s in enumerate(slots[n]) if i in keep or i not in idx]
        for s in moved:
            restrict = lay.restrict.pop(s.id, [])
            optional = lay.optional.pop(s.id, None)
            was_keep = s.id in lay.keep
            lay.keep.discard(s.id)
            lay.soft.discard(s.id)
            if heavy_name is None:
                lay.notes.append(f"sport_day_light: left out {s.id} ({s.pattern.value})")
                continue
            role, dosing = (
                (Role.secondary.value, "secondary") if s.role is Role.main
                else (s.role.value, s.dosing)
            )  # fmt: skip
            # "when time allows" in the heavy session (its own slots come first)
            new = add_slot(heavy_name, s.pattern.value, role, dosing, "sport_day_light",
                           keep=was_keep, soft=True)  # fmt: skip
            if restrict:
                lay.restrict[new.id] = restrict
            if optional is not None:
                lay.optional[new.id] = optional


def _implies(a: Match, b: Match) -> bool:
    """Every exercise matching `a` matches `b` (by the fields alone: `a` names ids, all of
    them allowed by `b`; its patterns within `b`'s; the same unilateral; `b` without muscles)."""
    if not a.ids or b.muscles:
        return False
    if b.ids and not set(a.ids) <= set(b.ids):
        return False
    if b.patterns and not (a.patterns and set(a.patterns) <= set(b.patterns)):
        return False
    return b.unilateral is None or a.unilateral == b.unilateral


def light_sessions(
    rules: RuleSet, week_start: date, days, sport_dates, sport: str | None
) -> tuple[set[int], int | None]:
    """0.5.1: (session indexes the day before the week's key sport day, the session furthest
    from the next sport day). The key day is the last day of the sport in its week (the match,
    the long run)."""
    rule = rules.recovery.sport_day_light
    if rule is None or not rule.applies(sport) or not sport_dates:
        return set(), None
    last: dict[date, date] = {}
    for d in sport_dates:
        monday = d - timedelta(days=d.weekday())
        last[monday] = max(last.get(monday, d), d)
    keys = set(last.values())
    light: set[int] = set()
    gap: dict[int, int] = {}
    for i, day in enumerate(days):
        when = week_start + timedelta(days=WEEKDAYS.index(day))
        if any(0 < (k - when).days <= rule.days_before for k in keys):
            light.add(i)
        gap[i] = min(((d - when).days for d in sport_dates if (d - when).days > 0), default=99)
    others = [i for i in range(len(days)) if i not in light]
    heavy = max(others, key=lambda i: (gap[i], -i)) if light and others else None
    return light, heavy


def _add_pattern(
    patterns: Sequence[Pattern], slots: list[Slot], rules: RuleSet | None = None, name: str = ""
) -> str:
    """The first pattern the session lacks; 0.7.0: of the session's region."""
    if rules is not None:
        patterns = [p for p in patterns if rules.templates.allows(name, p.value)] or patterns
    have = {s.pattern for s in slots}
    for p in patterns:
        if p not in have:
            return p.value
    return patterns[0].value


def blocked_sessions(rules: RuleSet, week_start: date, days, climbing_days) -> set[int]:
    """Session indexes within `days_around` of a climbing day (§7)."""
    rule = rules.recovery.climbing_day
    out: set[int] = set()
    for i, day in enumerate(days):
        when = week_start + timedelta(days=WEEKDAYS.index(day))
        if any(abs((c - when).days) <= rule.days_around for c in climbing_days):
            out.add(i)
    return out


def sport_blocked_sessions(rules: RuleSet, week_start: date, days, sport_days, sport) -> set[int]:
    """0.5.0: session indexes the day(s) before an other-sport day whose rule has no jumps
    (recovery.yaml sport_days)."""
    rule = rules.recovery.sport_day(sport)
    if rule is None or not rule.no_plyometrics or not sport_days:
        return set()
    out: set[int] = set()
    for i, day in enumerate(days):
        when = week_start + timedelta(days=WEEKDAYS.index(day))
        if any(0 < (d - when).days <= rule.days_before for d in sport_days):
            out.add(i)
    return out


def plan_layout(plan, rules: RuleSet, mode: GoalMode) -> Layout | None:
    """The layout a strategist plan was built from (None for other plans)."""
    st = plan.inputs.strategy
    if plan.planner != "strategist" or not st:
        return None
    sessions = sorted(plan.sessions, key=lambda s: s.order)
    return strategy_layout(
        rules,
        mode,
        all_presets(st),
        st.get("required_patterns", []),
        [s.template for s in sessions],
        blocked_sessions(rules, plan.week_start, [s.weekday for s in sessions],
                         plan.inputs.climbing_days),
        short=rules.session.is_short(plan.inputs.max_session_min),
        every_session=st.get("required_every_session", []),
        sport_blocked=sport_blocked_sessions(
            rules, plan.week_start, [s.weekday for s in sessions], plan.inputs.sport_days,
            (st.get("external_activity") or {}).get("type"),
        ),
        **_light_args(rules, plan, sessions, st),
    )  # fmt: skip


def _light_args(rules: RuleSet, plan, sessions, st) -> dict:
    sport = (st.get("external_activity") or {}).get("type")
    dates = plan.inputs.running_days if sport == "running" else plan.inputs.sport_days
    light, heavy = light_sessions(rules, plan.week_start, [s.weekday for s in sessions],
                                  dates, sport)  # fmt: skip
    return {"light": light, "heavy": heavy}


# --- minimums ------------------------------------------------------------------------------


def _work(items: Iterable[PlanItem]) -> list[PlanItem]:
    return [it for it in items if it.role != "finisher"]


def _matches(it: PlanItem, match: Match, catalogue: Catalogue) -> bool:
    ex = catalogue.get(it.exercise_id)
    return ex is not None and match.matches(ex)


def unmet(
    sessions: Sequence,
    rules: RuleSet,
    catalogue: Catalogue,
    rctx: RuleContext,
    emphasis: Sequence[str],
    finisher: str,
) -> list[tuple[str, str]]:
    """(preset, rule id) of every emphasis minimum the week does not meet. `sessions` are plan
    sessions (anything with `.items`); `finisher` the effective setting (auto/always/off)."""
    out: list[tuple[str, str]] = []
    plyo = set(rules.recovery.running_day.plyo_exercises) if rules.recovery.running_day else set()
    skipped = skipped_balances(rules, rctx.goal_mode, emphasis)
    for pname, preset in active_presets(rules, emphasis):
        for m in preset.main_sessions:
            fit = [s for s in sessions
                   if takes(rules, getattr(s, "template", None), {m.pattern.value})]  # fmt: skip
            need = len(fit) if m.min == "all" else min(m.min, len(fit))
            have = sum(
                1
                for s in fit
                if any(it.role == "main" and it.pattern == m.pattern.value for it in s.items)
            )
            if have < need:
                out.append((pname, m.id))
        for q in preset.every_session:
            if q.optional:
                continue  # 0.5.0: when time allows, no warning
            ok = True
            prev: set[str] | None = None
            legs = _lower_match(q.match, rules, catalogue)
            for s in sessions:
                if not takes(rules, getattr(s, "template", None), rule_patterns(q)):
                    continue  # 0.7.0 (§3.5)
                if legs and _is_light(s, rules):
                    continue  # 0.5.1: the day before the key sport day keeps its legs light
                hits = [
                    it
                    for it in _work(s.items)
                    if _matches(it, q.match, catalogue) and (q.role == "any" or it.role == "main")
                ]
                if len(hits) < q.min:
                    ok = False
                ids = {it.exercise_id for it in hits}
                if q.distinct_consecutive and prev is not None and ids and ids <= prev:
                    ok = False
                prev = ids
            if not ok:
                out.append((pname, q.id))
        for q in preset.weekly:
            if q.optional:
                continue
            hits = sum(
                1
                for s in sessions
                for it in _work(s.items)
                if _matches(it, q.match, catalogue) and (q.role == "any" or it.role == "main")
            )
            if hits < q.min:
                out.append((pname, q.id))
        for b in preset.balance:
            if (pname, b.id) in skipped:
                continue
            num, den = _balance(sessions, b.by, b.numerator, b.denominator, rctx, b.roles)
            if den > 0 and num + 1e-9 < b.min * den:
                out.append((pname, b.id))
        if preset.max_plyo_items is not None:
            count = sum(1 for s in sessions for it in s.items if it.exercise_id in plyo)
            if count > preset.max_plyo_items:
                out.append((pname, "max_plyo_items"))
        if preset.finisher == "always" and finisher == "always":
            if any(not any(it.role == "finisher" for it in s.items) for s in sessions):
                out.append((pname, "finisher_every_session"))
        if preset.finisher == "off" and finisher == "off":
            if any(it.role == "finisher" for s in sessions for it in s.items):
                out.append((pname, "finisher_off"))
    return out


def _is_light(session, rules: RuleSet) -> bool:
    rule = rules.recovery.sport_day_light
    code = rule.reason_code if rule is not None else None
    return code is not None and any(
        r.code == code for it in session.items for r in getattr(it, "reasons", ())
    )


def _lower_match(match: Match, rules: RuleSet, catalogue: Catalogue) -> bool:
    """0.5.1: a requirement only lower-body items meet (single-leg work, lateral lunges)."""
    rule = rules.recovery.sport_day_light
    if rule is None:
        return False
    lower = {p.value for p in rule.lower_patterns}
    if match.patterns:
        return {p.value for p in match.patterns} <= lower
    pats = {catalogue.get(i).pattern for i in match.ids if catalogue.get(i) is not None}
    return bool(pats) and pats <= lower


def _balance(
    sessions, by: str, numerator, denominator, rctx: RuleContext, roles=()
) -> tuple[float, float]:
    """(numerator, denominator) sets; `roles` (0.4.0): only items of these roles count."""
    if by == "muscles":
        volume = weekly_volume(sessions, rctx)
        return (
            sum(volume.get(m, 0.0) for m in numerator),
            sum(volume.get(m, 0.0) for m in denominator),
        )
    num = den = 0.0
    for s in sessions:
        for it in _work(s.items):
            if roles and it.role not in roles:
                continue
            if it.pattern in numerator:
                num += it.sets
            if it.pattern in denominator:
                den += it.sets
    return num, den


def effective_finisher(
    rules: RuleSet, strategy_finisher: str | None, emphasis, profile: str
) -> str:
    """auto / always / off: an explicit strategy setting wins, then the first preset with a
    finisher rule, then the profile."""
    if strategy_finisher in ("always", "never"):
        return "always" if strategy_finisher == "always" else "off"
    for _, preset in active_presets(rules, emphasis):
        if preset.finisher is not None:
            return preset.finisher
    return profile
