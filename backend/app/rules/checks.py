"""Cross-file checks run after every rule file has been parsed.

Each check appends `Issue(file, key, message)` so the error names the exact place to fix.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from app.rules.models import (
    GoalMode,
    Level,
    Pattern,
    Role,
    RuleSet,
    Severity,
    Stability,
)


@dataclass(frozen=True)
class Issue:
    file: str
    key: str
    message: str

    def __str__(self) -> str:
        return f"{self.file}: {self.key or '<root>'}: {self.message}"


Check = Callable[[RuleSet, list[Issue]], None]


def _missing(expected: Iterable[object], actual: Iterable[object]) -> list[str]:
    actual_set = set(actual)
    return [str(x) for x in expected if x not in actual_set]


# --- rule_set.yaml / patterns.yaml -----------------------------------------


def check_vocabularies(r: RuleSet, out: list[Issue]) -> None:
    for key, enum, values in (
        ("goal_modes", GoalMode, r.rule_set.goal_modes),
        ("levels", Level, r.rule_set.levels),
        ("limitation_severities", Severity, r.rule_set.limitation_severities),
    ):
        if missing := _missing(enum, values):
            out.append(Issue("rule_set.yaml", key, f"missing {missing}"))
        if len(set(values)) != len(values):
            out.append(Issue("rule_set.yaml", key, "duplicate values"))
    if missing := _missing(Pattern, r.patterns.patterns):
        out.append(Issue("patterns.yaml", "patterns", f"missing patterns {missing}"))


# --- templates.yaml ---------------------------------------------------------


def check_templates(r: RuleSet, out: list[Issue]) -> None:
    t = r.templates
    f = "templates.yaml"
    seen: set[str] = set()
    for name, session in t.sessions.items():
        for i, slot in enumerate(session.slots):
            key = f"sessions.{name}.slots[{i}]"
            if slot.id in seen:
                out.append(Issue(f, f"{key}.id", f"duplicate slot id {slot.id!r}"))
            seen.add(slot.id)
            if slot.role is Role.finisher and slot.dosing is not None:
                out.append(Issue(f, f"{key}.dosing", "finisher slots are dosed by session.yaml"))
            if slot.role is not Role.finisher and slot.dosing is None:
                out.append(Issue(f, f"{key}.dosing", "missing dosing profile"))

    for n, layout in t.weekly_layouts.items():
        for w, week in enumerate(layout.weeks):
            for d, session in enumerate(week):
                if session not in t.sessions:
                    out.append(
                        Issue(
                            f,
                            f"weekly_layouts.{n}.weeks[{w}][{d}]",
                            f"unknown session {session!r}",
                        )
                    )
            if len(week) != n:
                out.append(
                    Issue(f, f"weekly_layouts.{n}.weeks[{w}]", f"has {len(week)} sessions, not {n}")
                )
    spw = r.rule_set.inputs.sessions_per_week
    for n in range(spw.min, spw.max + 1):
        if n not in t.weekly_layouts:
            out.append(Issue(f, "weekly_layouts", f"no layout for {n} sessions per week"))

    mods = t.climbing_complement
    mk = "climbing_complement"
    for i, change in enumerate(mods.slot_changes):
        if change.slot not in seen:
            out.append(Issue(f, f"{mk}.slot_changes[{i}].slot", f"unknown slot id {change.slot!r}"))
    for i, added in enumerate(mods.added_slots):
        if added.after not in seen:
            out.append(Issue(f, f"{mk}.added_slots[{i}].after", f"unknown slot id {added.after!r}"))
        if added.slot.id in seen:
            out.append(
                Issue(f, f"{mk}.added_slots[{i}].slot.id", f"duplicate slot id {added.slot.id!r}")
            )
        if added.slot.role is not Role.finisher and added.slot.dosing is None:
            out.append(Issue(f, f"{mk}.added_slots[{i}].slot.dosing", "missing dosing profile"))
        seen.add(added.slot.id)


def _takes_push(r: RuleSet, name: str) -> bool:
    """0.7.0: the §3.3 push minimum and shoulder slot apply to sessions that train the upper
    body (full body, or a split region with push patterns), not to lower sessions."""
    t = r.templates
    return all(t.allows(name, p.value) for p in t.climbing_complement.push_patterns)


def check_regions(r: RuleSet, out: list[Issue]) -> None:
    """0.7.0 (§3.5): a template's region exists, its slots fit it (the finisher fits all), a
    split layout alternates regions so that sessions in a row differ."""
    t = r.templates
    f = "templates.yaml"
    for name, tpl in t.sessions.items():
        if tpl.region is None:
            continue
        if tpl.region not in t.regions:
            out.append(Issue(f, f"sessions.{name}.region", f"unknown region {tpl.region!r}"))
            continue
        for slot in tpl.slots:
            if not t.allows(name, slot.pattern.value):
                why = f"pattern {slot.pattern.value} is not in region {tpl.region}"
                out.append(Issue(f, f"sessions.{name}.{slot.id}", why))
    for n, layout in t.weekly_layouts.items():
        if layout.split_rest_days_between is None:
            continue
        for week in layout.weeks:
            regions = [t.region_of(x) for x in week]
            if None in regions:
                out.append(Issue(f, f"weekly_layouts.{n}", "a split layout needs split sessions"))
            elif any(a == b for a, b in zip(regions, [*regions[1:], regions[0]], strict=True)):
                out.append(Issue(f, f"weekly_layouts.{n}", "sessions in a row share a region"))


def check_resolved_templates(r: RuleSet, out: list[Issue]) -> None:
    """Every slot (after mode modifications) has dosing for every level, plus §3.3 rules."""
    f = "templates.yaml"
    for mode in GoalMode:
        for name, slots in r.templates.resolved(mode).items():
            for slot in slots:
                if slot.dosing is None:
                    continue
                for level in Level:
                    if r.dosing.lookup(mode, slot.dosing, level) is None:
                        out.append(
                            Issue(
                                f,
                                f"slot {slot.id} ({mode.value})",
                                f"dosing profile {slot.dosing!r} has no entry for "
                                f"{mode.value} / {level.value} in dosing.yaml",
                            )
                        )
                if slot.role is Role.main:
                    for level in Level:
                        dose = r.dosing.lookup(mode, slot.dosing, level)
                        if dose and dose.sets.min < r.session.main_min_sets:
                            out.append(
                                Issue(
                                    "dosing.yaml",
                                    f"{mode.value}.{slot.dosing}",
                                    f"main slot {slot.id} would get {dose.sets.min} sets for "
                                    f"{level.value}, below main_min_sets "
                                    f"({r.session.main_min_sets}) in session.yaml",
                                )
                            )
            if mode is GoalMode.climbing_complement and _takes_push(r, name):
                mods = r.templates.climbing_complement
                pushes = sum(s.pattern in mods.push_patterns for s in slots)
                if pushes < mods.min_push_slots_per_session:
                    out.append(
                        Issue(
                            f,
                            "climbing_complement.min_push_slots_per_session",
                            f"session {name} has {pushes} push slots after modifications",
                        )
                    )
                if mods.shoulder_slot.mandatory and not any(
                    s.pattern is Pattern.shoulder for s in slots
                ):
                    out.append(
                        Issue(
                            f,
                            "climbing_complement.shoulder_slot",
                            f"session {name} has no shoulder slot",
                        )
                    )

    for i, acc in enumerate(r.templates.climbing_complement.optional_accessories):
        for level in Level:
            if r.dosing.lookup(GoalMode.climbing_complement, acc.dosing, level) is None:
                out.append(
                    Issue(
                        f,
                        f"climbing_complement.optional_accessories[{i}].dosing",
                        f"unknown dosing profile {acc.dosing!r} for {level.value}",
                    )
                )


# --- session.yaml -----------------------------------------------------------


def check_session(r: RuleSet, out: list[Issue]) -> None:
    s = r.session
    f = "session.yaml"
    names = [b.name for b in s.blocks]
    if len(set(names)) != len(names):
        out.append(Issue(f, "blocks", "duplicate block names"))
    block_roles = {role for b in s.blocks for role in b.roles}
    template_roles = {slot.role for t in r.templates.sessions.values() for slot in t.slots}
    for role in sorted(template_roles - block_roles):
        out.append(Issue(f, "blocks", f"no block holds role {role.value!r} used in templates"))
    for i, b in enumerate(s.blocks):
        if b.parts is not None and b.duration != "computed":
            total = sum(b.parts.values())
            if not (b.duration.min <= total <= b.duration.max):
                out.append(
                    Issue(f, f"blocks[{i}].parts", f"parts sum to {total}, not the block duration")
                )

    template_patterns = {s.pattern for t in r.templates.sessions.values() for s in t.slots}
    steps = s.reduction_order
    for i, step in enumerate(steps):
        key = f"reduction_order[{i}]"
        if step.step != i + 1:
            out.append(Issue(f, f"{key}.step", f"expected step {i + 1}, got {step.step}"))
        if step.role is not None and step.role not in block_roles:
            out.append(Issue(f, f"{key}.role", f"role {step.role.value!r} is in no block"))
        if step.pattern is not None and step.pattern not in template_patterns:
            out.append(
                Issue(f, f"{key}.pattern", f"pattern {step.pattern.value!r} is in no template")
            )
        if step.action == "reject" and i != len(steps) - 1:
            out.append(Issue(f, f"{key}.action", "reject must be the last step"))
        if (
            step.action == "sets_delta"
            and step.role is Role.main
            and not step.only_short
            and not step.only_variants
        ):
            out.append(Issue(f, f"{key}.role", "main slots are reduced in short sessions only "
                                               "(only_short; main_min_sets, §4)"))  # fmt: skip
        if step.only_short and s.short_sessions is None:
            out.append(Issue(f, f"{key}.only_short", "no short_sessions defined"))
        for name in (*step.also_variants, *step.only_variants):  # 0.5.0
            if name not in r.dosing.variants:
                out.append(Issue(f, f"{key}.also_variants", f"unknown dosing variant {name!r}"))
    if steps[-1].action != "reject":
        out.append(Issue(f, "reduction_order", "the last step must be reject"))

    # §3.3 – the shoulder slot is mandatory in climbing_complement, so §4 step 4 must skip it.
    if r.templates.climbing_complement.shoulder_slot.mandatory:
        for i, step in enumerate(steps):
            if (
                step.action == "remove"
                and step.pattern is Pattern.shoulder
                and GoalMode.climbing_complement not in step.not_in_modes
            ):
                out.append(
                    Issue(
                        f,
                        f"reduction_order[{i}].not_in_modes",
                        "must contain climbing_complement (shoulder slot is mandatory there)",
                    )
                )

    fin = s.finisher
    if missing := _missing(GoalMode, fin.default_by_mode):
        out.append(Issue(f, "finisher.default_by_mode", f"missing modes {missing}"))
    for mode, setting in fin.default_by_mode.items():
        if setting not in fin.settings:
            out.append(
                Issue(f, f"finisher.default_by_mode.{mode.value}", f"{setting!r} not in settings")
            )
    if fin.rounds is not None:  # 0.8.0
        if missing := _missing(Level, fin.rounds.start):
            out.append(Issue(f, "finisher.rounds.start", f"missing levels {missing}"))
        interval = fin.formats.intervals.work + fin.formats.intervals.rest
        for key, n in (("min", fin.rounds.min), ("max", fin.rounds.max)):
            if n * interval not in fin.duration:
                out.append(Issue(f, f"finisher.rounds.{key}", f"{n} rounds are outside duration"))


# --- dosing.yaml ------------------------------------------------------------


def check_dosing(r: RuleSet, out: list[Issue]) -> None:
    for mode in GoalMode:
        for name, profile in r.dosing.profiles(mode).items():
            if "all" not in profile:
                if missing := _missing((lv.value for lv in Level), profile):
                    out.append(
                        Issue("dosing.yaml", f"{mode.value}.{name}", f"missing levels {missing}")
                    )
    # 0.5.0: a variant replaces profiles of the modes (every level) and never invents one
    known = {n for mode in GoalMode for n in r.dosing.profiles(mode)}
    for vname, variant in r.dosing.variants.items():
        for name, profile in variant.profiles.items():
            key = f"variants.{vname}.profiles.{name}"
            if name not in known:
                out.append(Issue("dosing.yaml", key, f"no mode has the profile {name!r}"))
            if "all" in profile and len(profile) > 1:
                out.append(Issue("dosing.yaml", key, "use either `all` or per-level keys"))
            elif "all" not in profile:
                if missing := _missing((lv.value for lv in Level), profile):
                    out.append(Issue("dosing.yaml", key, f"missing levels {missing}"))


# --- volume.yaml ------------------------------------------------------------


def check_volume(r: RuleSet, out: list[Issue]) -> None:
    f = "volume.yaml"
    if missing := _missing(Level, r.volume.levels):
        out.append(Issue(f, "levels", f"missing levels {missing}"))
    smallest_max = min((v.maximum for v in r.volume.levels.values()), default=0)
    for mode, caps in r.volume.mode_caps.items():
        for i, cap in enumerate(caps):
            if cap.max_sets > smallest_max:
                out.append(
                    Issue(
                        f,
                        f"mode_caps.{mode.value}[{i}].max_sets",
                        f"{cap.max_sets} is above the level maximum {smallest_max}",
                    )
                )
            if exempt := sorted(set(cap.muscles) & set(r.volume.cap_exempt_muscles)):
                out.append(
                    Issue(
                        f,
                        f"mode_caps.{mode.value}[{i}].muscles",
                        f"{exempt} are in cap_exempt_muscles",
                    )
                )
    if len(set(r.volume.cap_exempt_muscles)) != len(r.volume.cap_exempt_muscles):
        out.append(Issue(f, "cap_exempt_muscles", "duplicate muscles"))


# --- recovery.yaml ----------------------------------------------------------


def check_recovery(r: RuleSet, out: list[Issue]) -> None:
    rec = r.recovery
    if rec.pain_flag.exclude_days != r.selection.pain_flag_days:
        out.append(
            Issue(
                "recovery.yaml",
                "pain_flag.exclude_days",
                f"{rec.pain_flag.exclude_days} differs from selection.yaml pain_flag_days "
                f"({r.selection.pain_flag_days})",
            )
        )
    s = rec.climbing_suggestion
    if s.when_mode == s.suggest_mode:
        out.append(Issue("recovery.yaml", "climbing_suggestion", "suggests the same mode"))

    # §7 – the alternative session must exist and must not contain the avoided slot.
    day = rec.climbing_day
    key = "climbing_day.alternative_session"
    if day.alternative_session not in r.templates.sessions:
        out.append(Issue("recovery.yaml", key, f"unknown session {day.alternative_session!r}"))
    else:
        for mode in GoalMode:
            slots = r.templates.resolved(mode)[day.alternative_session]
            if any(s.pattern is day.avoid.pattern and s.role is day.avoid.role for s in slots):
                out.append(
                    Issue(
                        "recovery.yaml",
                        key,
                        f"session {day.alternative_session} has a {day.avoid.pattern.value} "
                        f"{day.avoid.role.value} slot in {mode.value}",
                    )
                )


# --- progression.yaml / deload.yaml -----------------------------------------


def check_progression(r: RuleSet, out: list[Issue]) -> None:
    f = "progression.yaml"
    rung_ids = [rung.id for rung in r.progression.load_cap_ladder.rungs]
    if len(set(rung_ids)) != len(rung_ids):
        out.append(Issue(f, "load_cap_ladder.rungs", "duplicate rung ids"))
    for i, rung in enumerate(r.progression.bodyweight.rungs):
        if rung not in rung_ids:
            out.append(Issue(f, f"bodyweight.rungs[{i}]", f"unknown rung {rung!r}"))
    ids = [s.id for s in r.progression.stalls]
    if len(set(ids)) != len(ids):
        out.append(Issue(f, "stalls", "duplicate stall ids"))

    # §8.2 skip rule: the rungs used before a bigger jump are earlier rungs of the ladder.
    skip = r.progression.ladder_skip
    for i, rung in enumerate(skip.before_bigger_jump):
        key = f"ladder_skip.before_bigger_jump[{i}]"
        if rung not in rung_ids:
            out.append(Issue(f, key, f"unknown rung {rung!r} (load_cap_ladder.rungs)"))
        elif rung == "harder_variant":
            out.append(Issue(f, key, "harder_variant is the jump itself"))
    scale = r.selection.difficulty.scale
    if skip.max_difficulty_jump > scale.max - scale.min:
        out.append(
            Issue(
                f,
                "ladder_skip.max_difficulty_jump",
                f"larger than the difficulty scale {scale.min}-{scale.max} (selection.yaml)",
            )
        )

    # §8.2 – the rep-range extension must give a valid, longer range for every dosing range.
    for i, rung in enumerate(r.progression.load_cap_ladder.rungs):
        if rung.extension is None:
            continue
        key = f"load_cap_ladder.rungs[{i}].extension"
        for mode in GoalMode:
            for name, profile in r.dosing.profiles(mode).items():
                for level, dose in profile.items():
                    if dose.reps is None:
                        continue
                    where = f"dosing.yaml {mode.value}.{name}.{level}.reps"
                    try:
                        new = rung.extension.apply(dose.reps)
                    except ValueError as exc:
                        out.append(Issue(f, key, f"invalid range for {where}: {exc}"))
                        continue
                    if new.max <= dose.reps.max:
                        out.append(
                            Issue(
                                f, key, f"does not extend {where} ({dose.reps.min}-{dose.reps.max})"
                            )
                        )


def check_deload(r: RuleSet, out: list[Issue]) -> None:
    f = "deload.yaml"
    d = r.deload
    stall = next((s for s in r.progression.stalls if s.id == d.reactive.trigger), None)
    if stall is None:
        out.append(
            Issue(f, "reactive.trigger", f"unknown stall {d.reactive.trigger!r} (progression.yaml)")
        )
    elif "deload_next_week" not in stall.actions:
        out.append(
            Issue(f, "reactive.trigger", f"stall {stall.id!r} does not trigger deload_next_week")
        )

    bands = d.return_after_break.bands
    expected_min = 0
    for i, band in enumerate(bands):
        key = f"return_after_break.bands[{i}]"
        if band.min_days != expected_min:
            out.append(
                Issue(f, f"{key}.min_days", f"expected {expected_min} (bands must be contiguous)")
            )
        if band.max_days is None:
            if i != len(bands) - 1:
                out.append(Issue(f, f"{key}.max_days", "only the last band may be open-ended"))
            break
        expected_min = band.max_days + 1
    if bands[-1].max_days is not None:
        out.append(Issue(f, "return_after_break.bands", "the last band must be open-ended"))


# --- selection.yaml ---------------------------------------------------------


def check_selection(r: RuleSet, out: list[Issue]) -> None:
    f = "selection.yaml"
    sel = r.selection
    if missing := _missing(Level, sel.difficulty.cap_by_level):
        out.append(Issue(f, "difficulty.cap_by_level", f"missing levels {missing}"))
    for level, cap in sel.difficulty.cap_by_level.items():
        if cap not in sel.difficulty.scale:
            out.append(Issue(f, f"difficulty.cap_by_level.{level.value}", "outside the scale"))
    if missing := _missing(Severity, sel.joint_stress.allowed_by_severity):
        out.append(Issue(f, "joint_stress.allowed_by_severity", f"missing severities {missing}"))
    for sev, allowed in sel.joint_stress.allowed_by_severity.items():
        if allowed not in sel.joint_stress.scale:
            out.append(
                Issue(f, f"joint_stress.allowed_by_severity.{sev.value}", "outside the scale")
            )
    levels = [lv.id for lv in sel.support_stability.levels]
    if levels != list(Stability):
        out.append(
            Issue(f, "support_stability.levels", "must be exactly low, medium, high in that order")
        )
    check_slot_fallbacks(r, out)
    fit = sel.load_fit
    for pattern, levels in fit.min_useful_kg.items():
        if missing := _missing(Level, levels):
            out.append(Issue(f, f"load_fit.min_useful_kg.{pattern.value}", f"missing {missing}"))
        for level, kg in levels.items():
            if kg <= 0:
                out.append(
                    Issue(f, f"load_fit.min_useful_kg.{pattern.value}.{level.value}", "must be > 0")
                )
    for group in ("main", "other"):
        targets = fit.bodyweight_target_difficulty.get(group)
        key = f"load_fit.bodyweight_target_difficulty.{group}"
        if targets is None:
            out.append(Issue(f, key, "missing"))
            continue
        if missing := _missing(Level, targets):
            out.append(Issue(f, key, f"missing {missing}"))
        for level, target in targets.items():
            if target not in sel.difficulty.scale:
                out.append(Issue(f, f"{key}.{level.value}", "outside the difficulty scale"))
    req = r.patterns.catalogue_requirement.max_joint_stress
    if req not in sel.joint_stress.scale:
        out.append(
            Issue(
                "patterns.yaml",
                "catalogue_requirement.max_joint_stress",
                "outside the selection.yaml joint_stress scale",
            )
        )


def fallback_cycle(chains: dict[str, tuple[str, ...]]) -> list[str] | None:
    """A cycle in the fallback graph (pattern -> each pattern in its chain), or None."""
    state: dict[str, int] = {}  # 1 = on the current path, 2 = done
    path: list[str] = []

    def visit(p: str) -> list[str] | None:
        state[p] = 1
        path.append(p)
        for q in chains.get(p, ()):
            if state.get(q) == 1:
                return path[path.index(q) :] + [q]
            if q not in state and (cycle := visit(q)):
                return cycle
        path.pop()
        state[p] = 2
        return None

    for start in chains:
        if start not in state and (cycle := visit(start)):
            return cycle
    return None


def check_slot_fallbacks(r: RuleSet, out: list[Issue]) -> None:
    """§2: known patterns only, no cycles, every chain ends in a guaranteed pattern."""
    f = "selection.yaml"
    chains = r.selection.slot_fallbacks.chains
    known = {p.value for p in Pattern}
    for pattern, chain in chains.items():
        key = f"slot_fallbacks.chains.{pattern}"
        if pattern not in known:
            out.append(Issue(f, key, f"unknown pattern {pattern!r} (patterns.yaml)"))
        if not chain:
            out.append(Issue(f, key, "empty chain; remove the entry instead"))
            continue
        for i, target in enumerate(chain):
            if target not in known:
                out.append(Issue(f, f"{key}[{i}]", f"unknown pattern {target!r} (patterns.yaml)"))
        if len(set(chain)) != len(chain):
            out.append(Issue(f, key, "a pattern appears twice in the chain"))
        if chain[-1] in chains:
            out.append(
                Issue(
                    f,
                    key,
                    f"ends in {chain[-1]!r}, which has its own fallback chain; a chain must end "
                    "in a pattern with the bodyweight guarantee (§2)",
                )
            )
    if cycle := fallback_cycle(chains):
        out.append(Issue(f, "slot_fallbacks.chains", f"fallback cycle: {' -> '.join(cycle)}"))


# --- reason_codes.yaml ------------------------------------------------------


def _reason_code_refs(r: RuleSet) -> list[tuple[str, str, str | None]]:
    mods = r.templates.climbing_complement
    refs: list[tuple[str, str, str | None]] = []
    refs += [
        ("templates.yaml", f"climbing_complement.slot_changes[{i}].reason_code", c.reason_code)
        for i, c in enumerate(mods.slot_changes)
    ]
    refs += [
        ("templates.yaml", f"climbing_complement.added_slots[{i}].reason_code", a.reason_code)
        for i, a in enumerate(mods.added_slots)
    ]
    refs += [
        (
            "templates.yaml",
            f"climbing_complement.optional_accessories[{i}].reason_code",
            a.reason_code,
        )
        for i, a in enumerate(mods.optional_accessories)
    ]
    refs += [
        ("session.yaml", f"reduction_order[{i}].reason_code", s.reason_code)
        for i, s in enumerate(r.session.reduction_order)
    ]
    refs += [
        ("volume.yaml", f"mode_caps.{m.value}[{i}].reason_code", c.reason_code)
        for m, caps in r.volume.mode_caps.items()
        for i, c in enumerate(caps)
    ]
    refs += [
        ("recovery.yaml", "climbing_day.reason_code", r.recovery.climbing_day.reason_code),
        ("recovery.yaml", "pain_flag.reason_code", r.recovery.pain_flag.reason_code),
        ("deload.yaml", "scheduled.reason_code", r.deload.scheduled.reason_code),
        ("deload.yaml", "reactive.reason_code", r.deload.reactive.reason_code),
        (
            "selection.yaml",
            "slot_fallbacks.reason_code",
            r.selection.slot_fallbacks.reason_code,
        ),
        (
            "deload.yaml",
            "return_after_break.reason_code",
            r.deload.return_after_break.reason_code,
        ),
        ("emphasis.yaml", "reason_code", r.emphasis.reason_code),
        ("emphasis.yaml", "ladder_reason_code", r.emphasis.ladder_reason_code),
        ("emphasis.yaml", "trim_reason_code", r.emphasis.trim_reason_code),
        (
            "emphasis.yaml",
            "week_focus.reason_code",
            r.emphasis.week_focus.reason_code if r.emphasis.week_focus else None,
        ),
        ("session.yaml", "time_fill.reason_code", r.session.time_fill.reason_code),
    ]
    refs += [
        ("emphasis.yaml", f"week_levels.{k}.reason_code", w.reason_code)
        for k, w in r.emphasis.week_levels.items()
    ]
    if r.recovery.running_day is not None:
        refs.append(
            ("recovery.yaml", "running_day.reason_code", r.recovery.running_day.reason_code)
        )
    if r.selection.block_rotation is not None:  # 0.8.0
        rotation = r.selection.block_rotation
        for name in ("reason_code", "setup_reason_code"):
            refs.append(("selection.yaml", f"block_rotation.{name}", getattr(rotation, name)))
    if r.recovery.sport_day_light is not None:  # 0.5.1
        refs.append(("recovery.yaml", "sport_day_light.reason_code",
                     r.recovery.sport_day_light.reason_code))  # fmt: skip
    return refs


def check_reason_codes(r: RuleSet, out: list[Issue]) -> None:
    f = "reason_codes.yaml"
    seen_codes: set[str] = set()
    seen_keys: set[str] = set()
    for i, c in enumerate(r.reason_codes.codes):
        if c.code in seen_codes:
            out.append(Issue(f, f"codes[{i}].code", f"duplicate reason code {c.code!r}"))
        if c.key in seen_keys:
            out.append(Issue(f, f"codes[{i}].key", f"duplicate translation key {c.key!r}"))
        seen_codes.add(c.code)
        seen_keys.add(c.key)
    for file, key, code in _reason_code_refs(r):
        if code is not None and code not in seen_codes:
            out.append(Issue(file, key, f"unknown reason code {code!r} (reason_codes.yaml)"))


def check_time_fill(r: RuleSet, out: list[Issue]) -> None:
    """session.yaml `time_fill` (0.3.1): new items name dosing profiles of every mode; the
    reason code exists; templates fit the item cap."""
    f = "session.yaml"
    tf = r.session.time_fill
    lists = {"new_items": tf.new_items, "split_new_items": tf.split_new_items}  # 0.7.0
    long = r.session.long_sessions
    if long is not None:
        lists["long_sessions.new_items"] = long.new_items
    for key, items in lists.items():
        for i, item in enumerate(items):
            for mode in r.rule_set.goal_modes:
                if item.dosing not in r.dosing.profiles(mode):
                    out.append(
                        Issue(f, f"time_fill.{key}[{i}].dosing",
                              f"unknown dosing profile {item.dosing!r} in {mode.value}")
                    )  # fmt: skip
    if r.reason_codes.get(tf.reason_code) is None:
        out.append(Issue(f, "time_fill.reason_code", f"unknown reason code {tf.reason_code!r}"))
    for mode in r.rule_set.goal_modes:
        for name, slots in r.templates.resolved(mode).items():
            if len(slots) > r.session.max_items_per_session:
                out.append(
                    Issue(f, "max_items_per_session",
                          f"template {name} ({mode.value}) has {len(slots)} slots")
                )  # fmt: skip


def check_emphasis(r: RuleSet, out: list[Issue]) -> None:
    """emphasis.yaml (§17): conflicts name presets, added slots have dosing in every mode and
    level, balances name patterns, the alternatives of the climbing day are valid."""
    f = "emphasis.yaml"
    e = r.emphasis
    names = set(e.presets)
    patterns = {p.value for p in Pattern}
    if e.max_presets < 1:
        out.append(Issue(f, "max_presets", "must allow at least one preset"))
    for name, preset in e.presets.items():
        key = f"presets.{name}"
        for other in preset.conflicts:
            if other not in names:
                out.append(Issue(f, f"{key}.conflicts", f"unknown preset {other!r}"))
            elif other == name:
                out.append(Issue(f, f"{key}.conflicts", "a preset cannot conflict with itself"))
        reqs = [*preset.every_session, *preset.weekly]
        ids = [q.id for q in reqs] + [m.id for m in preset.main_sessions]
        if len(set(ids)) != len(ids):
            out.append(Issue(f, key, "duplicate requirement id"))
        for q in reqs:
            if q.add is None:
                continue
            for mode in r.rule_set.goal_modes:
                for level in Level:
                    if r.dosing.lookup(mode, q.add.dosing, level) is None:
                        out.append(
                            Issue(
                                f,
                                f"{key}.{q.id}.add.dosing",
                                f"unknown dosing profile {q.add.dosing!r} for "
                                f"{mode.value} / {level.value}",
                            )
                        )
        if preset.dosing_variant and preset.dosing_variant not in r.dosing.variants:
            out.append(Issue(f, f"{key}.dosing_variant",
                             f"unknown dosing variant {preset.dosing_variant!r}"))  # fmt: skip
        for mx in preset.max_main_sessions:  # 0.5.0
            if mx.pattern is mx.swap_to:
                out.append(Issue(f, f"{key}.{mx.id}.swap_to", "swaps a pattern into itself"))
        for m in preset.main_sessions:
            if m.pattern in m.swap_from:
                out.append(Issue(f, f"{key}.{m.id}.swap_from", "swaps a pattern into itself"))
            if not m.swap_from and not m.promote:
                out.append(Issue(f, f"{key}.{m.id}", "needs swap_from or promote"))
        for b in preset.balance:
            if b.by == "patterns":
                for p in (*b.numerator, *b.denominator):
                    if p not in patterns:
                        out.append(Issue(f, f"{key}.balance.{b.id}", f"unknown pattern {p!r}"))
        all_slots = {s.id for t in r.templates.sessions.values() for s in t.slots}
        for c in preset.slot_changes:
            if c.slot not in all_slots:
                out.append(Issue(f, f"{key}.slot_changes", f"unknown slot {c.slot!r}"))
    # 0.3.1: compatibility names presets and their balances
    seen: set[str] = set()
    for i, c in enumerate(e.compatibility):
        key = f"compatibility[{i}]"
        if c.id in seen:
            out.append(Issue(f, key, f"duplicate id {c.id!r}"))
        seen.add(c.id)
        for p in (*c.presets, *c.drop_presets):
            if p not in names:
                out.append(Issue(f, key, f"unknown preset {p!r}"))
        balances = {b.id for p in c.presets if p in names for b in e.presets[p].balance}
        for b in c.skip_balances:
            if b not in balances:
                out.append(Issue(f, key, f"balance {b!r} is not a balance of {list(c.presets)}"))
        if not (c.drop_presets or c.drop_required or c.skip_balances):
            out.append(Issue(f, key, "drops nothing"))
    day = r.recovery.climbing_day
    for alt in day.other_alternatives:
        if alt not in r.templates.sessions:
            out.append(
                Issue(
                    "recovery.yaml", "climbing_day.other_alternatives", f"unknown session {alt!r}"
                )
            )
            continue
        for mode in GoalMode:
            slots = r.templates.resolved(mode)[alt]
            if any(s.pattern is day.avoid.pattern and s.role is day.avoid.role for s in slots):
                out.append(
                    Issue(
                        "recovery.yaml",
                        "climbing_day.other_alternatives",
                        f"session {alt} has a {day.avoid.pattern.value} slot in {mode.value}",
                    )
                )


def check_short_sessions(r: RuleSet, out: list[Issue]) -> None:
    """0.4.0: the short variants keep slots that exist (after the §3.3 changes) and at least
    one main; in climbing complement the §3.3 push minimum and the mandatory shoulder slot."""
    t = r.templates.short_sessions
    if t is None:
        if r.session.short_sessions is not None:
            out.append(Issue("templates.yaml", "short_sessions", "missing (session.yaml has it)"))
        return
    if r.session.short_sessions is None:
        out.append(Issue("session.yaml", "short_sessions", "missing (templates.yaml has it)"))
    for mode in GoalMode:
        keep = t.keep.get(mode)
        if keep is None:
            out.append(Issue("templates.yaml", f"short_sessions.keep.{mode.value}", "missing"))
            continue
        full = r.templates.resolved(mode)
        for name, ids in keep.items():
            key = f"short_sessions.keep.{mode.value}.{name}"
            if name not in full:
                out.append(Issue("templates.yaml", key, f"unknown session {name!r}"))
                continue
            known = {s.id for s in full[name]}
            for sid in ids:
                if sid not in known:
                    out.append(Issue("templates.yaml", key, f"slot {sid!r} not in session {name}"))
            short = [s for s in full[name] if s.id in ids]
            if not any(s.role is Role.main for s in short):
                out.append(Issue("templates.yaml", key, "keeps no main slot"))
            if mode is GoalMode.climbing_complement and _takes_push(r, name):
                mods = r.templates.climbing_complement
                push = [s for s in short if s.pattern in mods.push_patterns]
                if len(push) < mods.min_push_slots_per_session:
                    out.append(Issue("templates.yaml", key, "fewer push slots than §3.3 needs"))
                if mods.shoulder_slot.mandatory and not any(
                    s.pattern is Pattern.shoulder for s in short
                ):
                    out.append(Issue("templates.yaml", key, "drops the mandatory shoulder slot"))
        for name in full:
            if name not in keep:
                out.append(Issue("templates.yaml", f"short_sessions.keep.{mode.value}",
                                 f"session {name} has no short variant"))  # fmt: skip


def check_goals(r: RuleSet, out: list[Issue]) -> None:
    """goals.yaml (§18, 0.4.0): presets, patterns, block presets, groups, compatibility and the
    ramp. Exercise ids can't be checked here (no catalogue): unknown or ineligible favoured ids
    are skipped at planning time and listed in the rules report."""
    f = "goals.yaml"
    g = r.goals
    presets = r.emphasis.presets
    ids = [x.id for x in g.goals]
    inputs = r.rule_set.inputs
    spw, mins = inputs.sessions_per_week, inputs.max_session_min
    for n, top in inputs.max_session_min_by_sessions.items():  # 0.7.1 (TASK-022b)
        key = f"inputs.max_session_min_by_sessions.{n}"
        if not spw.min <= n <= spw.max:
            out.append(Issue("rule_set.yaml", key, f"{n} sessions is outside {spw.min}-{spw.max}"))
        if not mins.min <= top <= mins.max:
            out.append(Issue("rule_set.yaml", key, f"{top} min is outside {mins.min}-{mins.max}"))
    for goal in g.goals:
        for n, least in goal.min_session_min_by_sessions.items():
            key = f"goals.{goal.id}.min_session_min_by_sessions.{n}"
            if not spw.min <= n <= spw.max:
                out.append(Issue(f, key, f"{n} sessions is outside {spw.min}-{spw.max}"))
            if not mins.min <= least <= inputs.max_minutes(n):
                out.append(Issue(f, key, f"{least} min can't be planned at {n} sessions"))
    if len(set(ids)) != len(ids):
        out.append(Issue(f, "goals", "duplicate goal id"))
    if g.default_goal not in ids:
        out.append(Issue(f, "default_goal", f"unknown goal {g.default_goal!r}"))
    for mode in GoalMode:
        target = g.from_goal_mode.get(mode)
        if target is None:
            out.append(Issue(f, "from_goal_mode", f"missing mode {mode.value}"))
        elif target not in ids:
            out.append(Issue(f, f"from_goal_mode.{mode.value}", f"unknown goal {target!r}"))
        elif (goal := g.get(target)) is not None and goal.mode is not mode:
            out.append(Issue(f, f"from_goal_mode.{mode.value}", f"{target} is not {mode.value}"))
    codes = {c.code for c in r.reason_codes.codes}
    for key in ("reason_code", "ramp_reason_code"):
        if getattr(g, key) not in codes:
            out.append(Issue(f, key, f"unknown reason code {getattr(g, key)!r}"))
    for level in ("strong", "normal"):
        if level not in g.favour_weights:
            out.append(Issue(f, "favour_weights", f"missing {level!r}"))

    def check_rules(where: str, names) -> None:  # 0.4.1: goal rules are internal presets
        for p in names:
            if p not in presets:
                out.append(Issue(f, where, f"unknown preset {p!r}"))
            elif not presets[p].internal:
                out.append(Issue(f, where, f"{p!r} is a focus preset, not a goal rule"))

    check_rules("two_session_rules", g.two_session_rules)
    for i, goal in enumerate(g.goals):
        key = f"goals[{i}]({goal.id})"
        if len(goal.presets) > r.emphasis.max_presets:
            out.append(Issue(f, f"{key}.presets", f"more than {r.emphasis.max_presets} presets"))
        for p in goal.presets:
            if p not in presets:
                out.append(Issue(f, f"{key}.presets", f"unknown preset {p!r}"))
            elif presets[p].internal:
                out.append(Issue(f, f"{key}.presets", f"{p!r} is a goal rule (use `rules`)"))
        check_rules(f"{key}.rules", goal.rules)
        if goal.dosing_variant and goal.dosing_variant not in r.dosing.variants:  # 0.5.0
            out.append(Issue(f, f"{key}.dosing_variant",
                             f"unknown dosing variant {goal.dosing_variant!r}"))  # fmt: skip
        for item in goal.fill_items:
            if r.dosing.lookup(goal.mode, item.dosing, Level.beginner) is None:
                out.append(Issue(f, f"{key}.fill_items",
                                 f"unknown dosing profile {item.dosing!r}"))  # fmt: skip
        if goal.other_sport.type in ("team_sport", "racket_sport") and (
            r.recovery.sport_day(goal.other_sport.type) is None
        ):
            out.append(Issue(f, f"{key}.other_sport", "no recovery.yaml sport_days rule"))
        check_rules(f"{key}.two_session_rules", goal.two_session_rules or ())
        for a in goal.presets:
            for b in goal.presets:
                if a != b and a in presets and b in presets[a].conflicts:
                    out.append(Issue(f, f"{key}.presets", f"{a} conflicts with {b}"))
        for c in r.emphasis.compatibility:
            if not c.applies(goal.mode, goal.presets):
                continue
            if set(c.drop_presets) & set(goal.presets):
                out.append(Issue(f, f"{key}.presets",
                                 f"compatibility {c.id} drops a preset of this goal"))  # fmt: skip
            if {p.value for p in c.drop_required} & {p.value for p in goal.required_patterns}:
                out.append(Issue(f, f"{key}.required_patterns",
                                 f"compatibility {c.id} drops a required pattern"))  # fmt: skip
        for p in (*goal.required_patterns, *goal.required_every_session):
            if p is Pattern.conditioning:
                out.append(Issue(f, key, "conditioning can't be required (finisher only)"))
        if goal.mode is GoalMode.climbing_complement:
            avoid = r.recovery.climbing_day.avoid
            if avoid.pattern in goal.required_every_session:
                out.append(
                    Issue(
                        f,
                        f"{key}.required_every_session",
                        f"{avoid.pattern.value} every session can't fit climbing days",
                    )
                )
        for name in goal.excluded.groups:
            if name not in g.groups:
                out.append(Issue(f, f"{key}.excluded.groups", f"unknown group {name!r}"))
        for lim in goal.limited:
            if lim.group is not None and lim.group not in g.groups:
                out.append(Issue(f, f"{key}.limited", f"unknown group {lim.group!r}"))
        favoured = [x.id for x in goal.favoured]
        if len(set(favoured)) != len(favoured):
            out.append(Issue(f, f"{key}.favoured", "duplicate id"))
        banned = set(goal.excluded.ids) | g.group_ids(goal.excluded.groups)
        for x in favoured:
            if x in banned:
                out.append(Issue(f, f"{key}.favoured", f"{x!r} is also excluded"))
        if goal.other_sport.required and not goal.other_sport.ask_days:
            out.append(Issue(f, f"{key}.other_sport", "required days need ask_days"))
        for w, week in enumerate(goal.block):
            wkey = f"{key}.block[{w}]"
            if week.preset is not None and week.preset not in goal.presets:
                out.append(Issue(f, f"{wkey}.preset", f"{week.preset!r} is not a goal preset"))
            ramp_parts = week.sets_factor is not None or week.rir_delta is not None
            if ramp_parts and not goal.ramp:
                out.append(Issue(f, wkey, "sets_factor / rir_delta need ramp: true"))
            if goal.ramp and week.volume_level != "normal":
                out.append(Issue(f, wkey, "a ramp goal's weeks are normal (the ramp sets volume)"))
        if goal.ramp and not any(w.sets_factor is not None for w in goal.block):
            out.append(Issue(f, f"{key}.ramp", "a ramp needs at least one week with sets_factor"))
    for name, members in g.groups.items():
        if len(set(members)) != len(members):
            out.append(Issue(f, f"groups.{name}", "duplicate id"))


# Order matters: structural reference checks run before checks that resolve templates.
STRUCTURAL_CHECKS: tuple[Check, ...] = (
    check_vocabularies,
    check_templates,
    check_dosing,
)
DEPENDENT_CHECKS: tuple[Check, ...] = (
    check_resolved_templates,
    check_regions,  # 0.7.0
    check_session,
    check_volume,
    check_recovery,
    check_progression,
    check_deload,
    check_selection,
    check_reason_codes,
    check_time_fill,
    check_emphasis,
    check_short_sessions,
    check_goals,
)


def run_checks(rules: RuleSet) -> list[Issue]:
    issues: list[Issue] = []
    for check in STRUCTURAL_CHECKS:
        check(rules, issues)
    if issues:
        return issues
    for check in DEPENDENT_CHECKS:
        check(rules, issues)
    return issues
