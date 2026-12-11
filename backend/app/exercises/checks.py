"""Catalogue checks: vocabulary, references, ladders, scales, and the coverage report.

Every issue names the file, the exercise id and the field, e.g.
`exercises/squat.yaml: goblet_squat.harder: …`.
"""

from app.exercises.models import LOAD_EQUIPMENT, Coverage, Exercise, PatternCoverage, Vocab
from app.rules import Issue, RuleSet
from app.rules.models import Stability

MOBILITY = "mobility"  # Curation 05 (TASK-021)
# Curation 05: mobility needs no more than a mat / carpet, a chair or table (support) and the
# pull-up bar; bodyweight only, every joint stress <= 1 (gentle, never loaded end range)
MOBILITY_EQUIPMENT = frozenset({"mat", "support", "pull_up_bar"})
MOBILITY_MAX_STRESS = 1
MOBILITY_MAX_DIFFICULTY = 3


def check_catalogue(
    vocab: Vocab,
    exercises: list[tuple[str, Exercise]],
    file_patterns: dict[str, str],
    rules: RuleSet,
) -> list[Issue]:
    """`exercises` is a list of (file, exercise); `file_patterns` maps file -> its `pattern`."""
    out: list[Issue] = []
    known_patterns = {p.value for p in rules.patterns.patterns}

    # vocabulary itself
    if list(vocab.stability) != list(Stability):
        out.append(Issue("vocab.yaml", "stability", "must be exactly low, medium, high"))
    for field in ("muscles", "joints"):
        values = getattr(vocab, field)
        if len(set(values)) != len(values):
            out.append(Issue("vocab.yaml", field, "duplicate values"))
    for mode, caps in rules.volume.mode_caps.items():
        for cap in caps:
            for muscle in cap.muscles:
                if muscle not in vocab.muscles:
                    out.append(
                        Issue(
                            "vocab.yaml",
                            "muscles",
                            f"muscle {muscle!r} used in rules volume.yaml mode_caps."
                            f"{mode.value} is missing",
                        )
                    )
    # 0.3.0 (TASK-012): muscles and exercise ids named by emphasis.yaml and recovery.yaml
    by_id_all = {ex.id for _, ex in exercises}
    named_ids: list[tuple[str, str]] = []
    named_muscles: list[tuple[str, str]] = []
    for name, preset in rules.emphasis.presets.items():
        for q in (*preset.every_session, *preset.weekly):
            named_ids += [(f"emphasis.yaml presets.{name}.{q.id}", i) for i in q.match.ids]
            named_muscles += [(f"emphasis.yaml presets.{name}.{q.id}", m) for m in q.match.muscles]
            for k, rm in enumerate(q.rotate):  # 0.5.1
                where = f"emphasis.yaml presets.{name}.{q.id}.rotate[{k}]"
                named_ids += [(where, i) for i in rm.ids]
                named_muscles += [(where, m) for m in rm.muscles]
        named_muscles += [
            (f"emphasis.yaml presets.{name}.quiet_volume_muscles", m)
            for m in (*preset.quiet_volume_muscles, *preset.isolation_volume_cap)
        ]
    for goal in rules.goals.goals:  # 0.5.1
        named_muscles += [
            (f"goals.yaml {goal.id}.quiet_volume_muscles", m) for m in goal.quiet_volume_muscles
        ]
        for b in preset.balance:
            if b.by == "muscles":
                named_muscles += [
                    (f"emphasis.yaml presets.{name}.balance.{b.id}", m)
                    for m in (*b.numerator, *b.denominator)
                ]
    if (light := rules.recovery.sport_day_light) is not None:  # 0.5.1
        named_muscles += [("recovery.yaml sport_day_light", m) for m in light.avoid_primary_muscles]
    if (run := rules.recovery.running_day) is not None:
        named_ids += [("recovery.yaml running_day.plyo_exercises", i) for i in run.plyo_exercises]
    if (grip := rules.recovery.climbing_day.grip_heavy) is not None:
        named_muscles += [
            ("recovery.yaml climbing_day.grip_heavy", m) for m in grip.primary_muscles
        ]
    # 0.6.0 (§19): mobility.yaml names areas and exercise ids
    mob = rules.mobility
    named_ids += [("mobility.yaml grip_items", i) for i in mob.grip_items]
    named_ids += [("mobility.yaml hold_caps", i) for i in mob.hold_caps]
    mob_areas = {
        *mob.areas.all(),
        *mob.session_part.first_areas,
        *mob.session_part.favour,
        *(a for t in mob.rest_day.templates.values() for a in t),
    }
    for area in sorted(mob_areas - set(vocab.mobility_areas)):
        out.append(
            Issue("vocab.yaml", "mobility_areas", f"area {area!r} (rules mobility.yaml) is missing")
        )
    for where, ex_id in named_ids:
        if ex_id not in by_id_all:
            out.append(Issue("exercises", ex_id, f"exercise named in rules {where} is missing"))
    for where, muscle in named_muscles:
        if muscle not in vocab.muscles:
            out.append(
                Issue(
                    "vocab.yaml", "muscles", f"muscle {muscle!r} used in rules {where} is missing"
                )
            )
    for muscle in rules.volume.cap_exempt_muscles:
        if muscle not in vocab.muscles:
            out.append(
                Issue(
                    "vocab.yaml",
                    "muscles",
                    f"muscle {muscle!r} used in rules volume.yaml cap_exempt_muscles is missing",
                )
            )

    # files
    for file, pattern in file_patterns.items():
        if pattern not in known_patterns:
            out.append(Issue(file, "pattern", f"unknown pattern {pattern!r} (rules patterns.yaml)"))
        elif file != f"exercises/{pattern}.yaml":
            out.append(
                Issue(
                    file,
                    "pattern",
                    f"file for pattern {pattern!r} must be named exercises/{pattern}.yaml",
                )
            )

    # unique ids
    where: dict[str, str] = {}
    for file, ex in exercises:
        if ex.id in where:
            out.append(Issue(file, f"{ex.id}.id", f"duplicate id (also in {where[ex.id]})"))
        else:
            where[ex.id] = file
    by_id = {ex.id: ex for _, ex in exercises}

    d_scale = rules.selection.difficulty.scale
    j_scale = rules.selection.joint_stress.scale
    for file, ex in exercises:
        k = ex.id

        def issue(field: str, msg: str, file: str = file, k: str = k) -> None:
            out.append(Issue(file, f"{k}.{field}", msg))

        if ex.pattern not in known_patterns:
            issue("pattern", f"unknown pattern {ex.pattern!r} (rules patterns.yaml)")
        elif ex.pattern != file_patterns.get(file):
            issue("pattern", f"{ex.pattern!r} does not match the file pattern")
        if ex.difficulty not in d_scale:
            issue("difficulty", f"{ex.difficulty} outside the scale {d_scale.min}-{d_scale.max}")
        for joint, level in ex.joint_stress.items():
            if joint not in vocab.joints:
                issue(f"joint_stress.{joint}", f"unknown joint {joint!r}")
            if level not in j_scale:
                issue(
                    f"joint_stress.{joint}",
                    f"{level} outside the scale {j_scale.min}-{j_scale.max}",
                )
        for role in ("primary", "secondary"):
            for muscle in getattr(ex.muscles, role):
                if muscle not in vocab.muscles:
                    issue(f"muscles.{role}", f"unknown muscle {muscle!r}")
        if both := set(ex.muscles.primary) & set(ex.muscles.secondary):
            issue("muscles", f"{sorted(both)} listed as primary and secondary")

        flat = {item for group in ex.equipment for item in group}
        for i, group in enumerate(ex.equipment):
            if not group:
                issue(f"equipment[{i}]", "empty requirement group")
            for item in group:
                if item not in vocab.equipment:
                    issue(f"equipment[{i}]", f"unknown equipment {item!r}")
        needed = LOAD_EQUIPMENT.get(ex.load)
        if needed and needed not in flat:
            issue("equipment", f"load {ex.load!r} needs {needed!r} in a requirement group")
        has_support_group = any(group == ("support",) for group in ex.equipment)
        if ex.support is not None and not has_support_group:
            issue("support", "a support stability needs a [support] requirement group")
        if ex.support is None and "support" in flat:
            issue("support", "missing minimum stability for the required support")

        for field in ("easier", "harder"):
            target = getattr(ex, field)
            if target is None:
                continue
            if target == ex.id:
                issue(field, "points to itself")
            elif target not in by_id:
                issue(field, f"unknown exercise {target!r}")
            else:
                other = by_id[target]
                back = "harder" if field == "easier" else "easier"
                if getattr(other, back) != ex.id:
                    issue(
                        field,
                        f"inconsistent ladder: {target}.{back} is "
                        f"{getattr(other, back)!r}, expected {ex.id!r}",
                    )
                if other.pattern != ex.pattern:
                    issue(field, f"{target!r} has another pattern ({other.pattern})")
                if field == "harder" and other.difficulty < ex.difficulty:
                    issue(field, f"{target!r} is easier (difficulty {other.difficulty})")
        _check_mobility(ex, vocab, issue)
        for sub in ex.substitutes:
            if sub == ex.id:
                issue("substitutes", "lists itself")
            elif sub not in by_id:
                issue("substitutes", f"unknown exercise {sub!r}")
            elif by_id[sub].pattern != ex.pattern:
                issue("substitutes", f"{sub!r} has another pattern (rules §10.3: same pattern)")

    # ladder cycles (follow `harder`)
    reported: set[str] = set()
    for file, ex in exercises:
        path = [ex.id]
        current = ex
        while current.harder in by_id and current.harder not in reported:
            if current.harder in path:
                cycle = path[path.index(current.harder) :] + [current.harder]
                out.append(Issue(file, f"{ex.id}.harder", f"ladder cycle: {' -> '.join(cycle)}"))
                reported.update(cycle)
                break
            path.append(current.harder)
            current = by_id[current.harder]
    return out


def _check_mobility(ex: Exercise, vocab: Vocab, issue) -> None:
    """Curation 05: a `mobility` exercise has its tags and stays gentle; other patterns have
    no mobility tag."""
    if ex.pattern != MOBILITY:
        if ex.mobility is not None:
            issue("mobility", "only exercises of the mobility pattern have mobility tags")
        return
    if ex.mobility is None:
        issue("mobility", "a mobility exercise needs `mobility: {areas, kind}`")
        return
    for area in ex.mobility.areas:
        if area not in vocab.mobility_areas:
            issue("mobility.areas", f"unknown area {area!r}")
    if ex.mobility.kind not in vocab.mobility_kinds:
        issue("mobility.kind", f"unknown kind {ex.mobility.kind!r}")
    want = "seconds" if ex.mobility.kind == "hold" else "reps"
    if ex.measure != want:
        issue("measure", f"a {ex.mobility.kind} item is measured in {want}")
    if ex.load != "bodyweight":
        issue("load", "mobility is bodyweight only")
    extra = {i for g in ex.equipment for i in g} - MOBILITY_EQUIPMENT
    if extra:
        issue("equipment", f"mobility uses a mat, a chair / table or the bar only: {sorted(extra)}")
    if any(v > MOBILITY_MAX_STRESS for v in ex.joint_stress.values()):
        issue("joint_stress", f"mobility keeps every joint stress <= {MOBILITY_MAX_STRESS}")
    if ex.difficulty > MOBILITY_MAX_DIFFICULTY:
        issue("difficulty", f"mobility difficulty is at most {MOBILITY_MAX_DIFFICULTY}")
    if not ex.cues:
        issue("cues", "a mobility exercise needs at least one cue")


def coverage(exercises: list[Exercise], rules: RuleSet) -> Coverage:
    """Exercises per pattern and the rules §2 guarantee per pattern.

    Patterns with a fallback chain (selection.yaml slot_fallbacks) are exempt from the
    bodyweight guarantee; their guarantee is met when the chain ends in a pattern whose
    bodyweight guarantee is met. Only curated exercises count; drafts give warnings.
    """
    max_stress = rules.patterns.catalogue_requirement.max_joint_stress
    minimum = rules.patterns.catalogue_requirement.min_exercises_per_pattern
    fallbacks = rules.selection.slot_fallbacks
    found: dict[str, tuple[list[Exercise], list[Exercise]]] = {}
    for pattern in rules.patterns.patterns:
        mine = [e for e in exercises if e.pattern == pattern.value]
        low = [
            e
            for e in mine
            if e.load == "bodyweight"
            and not e.equipment
            and all(v <= max_stress for v in e.joint_stress.values())
        ]
        found[pattern.value] = (mine, low)

    def bodyweight_met(pattern: str) -> bool:
        _, low = found.get(pattern, ([], []))
        return sum(e.status == "curated" for e in low) >= minimum

    patterns: dict[str, PatternCoverage] = {}
    warnings: list[str] = []
    for pattern, (mine, low) in found.items():
        chain = fallbacks.chain(pattern)
        if chain:
            # the last pattern of a valid chain has no chain of its own (rules checks)
            met = bodyweight_met(chain[-1]) and not fallbacks.chain(chain[-1])
        else:
            met = bodyweight_met(pattern)
        drafts = [e.id for e in mine if e.status == "draft"]
        patterns[pattern] = PatternCoverage(
            total=len(mine),
            curated=len(mine) - len(drafts),
            draft=len(drafts),
            bodyweight_low_stress=tuple(e.id for e in low),
            bodyweight_low_stress_curated=tuple(e.id for e in low if e.status == "curated"),
            guarantee="fallback" if chain else "bodyweight",
            met=met,
            fallback_chain=chain,
        )
        if drafts:
            warnings.append(f"{pattern}: {len(drafts)} draft exercise(s) not curated yet")
        draft_low = [e.id for e in low if e.status == "draft"]
        if not chain and not met and draft_low:
            warnings.append(
                f"{pattern}: drafts that would meet the rules §2 guarantee once curated: "
                f"{', '.join(draft_low)}"
            )
    return Coverage(patterns=patterns, warnings=tuple(warnings))


def check_coverage(cov: Coverage, rules: RuleSet) -> list[Issue]:
    """rules §2 [HARD], over curated exercises: every guarantee must be met."""
    max_stress = rules.patterns.catalogue_requirement.max_joint_stress
    out: list[Issue] = []
    for pattern, p in cov.patterns.items():
        if p.met:
            continue
        file = f"exercises/{pattern}.yaml"
        if p.guarantee == "bodyweight":
            out.append(
                Issue(
                    file,
                    "exercises",
                    f"rules §2: pattern {pattern!r} needs a curated bodyweight exercise without "
                    f"equipment and with joint stress <= {max_stress}, or a fallback chain "
                    "(rules selection.yaml slot_fallbacks)",
                )
            )
        else:
            out.append(
                Issue(
                    file,
                    "exercises",
                    f"rules §2: fallback chain {pattern} -> {' -> '.join(p.fallback_chain)} "
                    f"ends in {p.fallback_chain[-1]!r}, which has no curated bodyweight option",
                )
            )
    return out
