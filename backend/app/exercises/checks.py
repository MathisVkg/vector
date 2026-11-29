"""Catalogue checks: vocabulary, references, ladders, scales, and the coverage report.

Every issue names the file, the exercise id and the field, e.g.
`exercises/squat.yaml: goblet_squat.harder: …`.
"""

from app.exercises.models import LOAD_EQUIPMENT, Coverage, Exercise, PatternCoverage, Vocab
from app.rules import Issue, RuleSet
from app.rules.models import Stability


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


def coverage(exercises: list[Exercise], rules: RuleSet) -> Coverage:
    """Exercises per pattern and the rules §2 bodyweight check (warning while drafts)."""
    max_stress = rules.patterns.catalogue_requirement.max_joint_stress
    minimum = rules.patterns.catalogue_requirement.min_exercises_per_pattern
    patterns: dict[str, PatternCoverage] = {}
    warnings: list[str] = []
    for pattern in rules.patterns.patterns:
        mine = [e for e in exercises if e.pattern == pattern.value]
        low = [
            e
            for e in mine
            if e.load == "bodyweight"
            and not e.equipment
            and all(v <= max_stress for v in e.joint_stress.values())
        ]
        low_curated = [e.id for e in low if e.status == "curated"]
        patterns[pattern.value] = PatternCoverage(
            total=len(mine),
            curated=sum(e.status == "curated" for e in mine),
            draft=sum(e.status == "draft" for e in mine),
            bodyweight_low_stress=tuple(e.id for e in low),
            bodyweight_low_stress_curated=tuple(low_curated),
        )
        # rules §2 [HARD] over curated exercises; a warning while the catalogue is draft.
        if len(low_curated) < minimum:
            hint = f" (drafts that qualify: {', '.join(e.id for e in low)})" if low else ""
            warnings.append(
                f"{pattern.value}: no curated bodyweight exercise without equipment and with "
                f"joint stress <= {max_stress} (rules §2){hint}"
            )
    return Coverage(patterns=patterns, warnings=tuple(warnings))
