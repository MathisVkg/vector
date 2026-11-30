"""Load and check the exercise catalogue from `catalogue/`."""

from functools import lru_cache
from pathlib import Path

from pydantic import ValidationError

from app.config import get_settings
from app.exercises.checks import check_catalogue, check_coverage, coverage
from app.exercises.models import Catalogue, Exercise, ExerciseFile, Vocab
from app.rules import Issue, RuleSet, get_rules
from app.rules.loader import hash_files, pydantic_issues, read_yaml

VOCAB_FILE = "vocab.yaml"
EXERCISES_DIR = "exercises"


class CatalogueError(Exception):
    """The catalogue could not be loaded. `issues` lists every problem found."""

    def __init__(self, issues: list[Issue]) -> None:
        self.issues = issues
        lines = "\n".join(f"  - {i}" for i in issues)
        super().__init__(f"Invalid exercise catalogue ({len(issues)} problem(s)):\n{lines}")


def load_catalogue(catalogue_dir: Path | str, rules: RuleSet) -> Catalogue:
    """Load `vocab.yaml` + `exercises/*.yaml`, validate, cross-check against the rules.

    Raises `CatalogueError` listing every problem (file + exercise id + field).
    """
    root = Path(catalogue_dir)
    if not (root / VOCAB_FILE).is_file():
        raise CatalogueError([Issue(str(root), "", "catalogue folder or vocab.yaml not found")])
    names = [VOCAB_FILE] + [
        f"{EXERCISES_DIR}/{p.name}" for p in sorted((root / EXERCISES_DIR).glob("*.yaml"))
    ]
    if len(names) == 1:
        raise CatalogueError([Issue(EXERCISES_DIR, "", "no exercise files")])

    issues: list[Issue] = []
    vocab: Vocab | None = None
    data = read_yaml(root, VOCAB_FILE, issues)
    if data is not None:
        try:
            vocab = Vocab.model_validate(data)
        except ValidationError as exc:
            issues.extend(pydantic_issues(VOCAB_FILE, exc))

    files: list[tuple[str, ExerciseFile]] = []
    for name in names[1:]:
        data = read_yaml(root, name, issues)
        if data is None:
            continue
        try:
            files.append((name, ExerciseFile.model_validate(data)))
        except ValidationError as exc:
            for issue in pydantic_issues(name, exc):
                issues.append(_with_exercise_id(issue, data))
    if issues or vocab is None:
        raise CatalogueError(issues)

    for name, f in files:
        if f.version != vocab.version:
            issues.append(
                Issue(name, "version", f"{f.version!r} differs from vocab.yaml ({vocab.version!r})")
            )
    exercises: list[tuple[str, Exercise]] = [(n, e) for n, f in files for e in f.exercises]
    issues += check_catalogue(vocab, exercises, {n: f.pattern for n, f in files}, rules)
    if issues:
        raise CatalogueError(issues)

    # rules §2 [HARD]: only once the catalogue itself is consistent.
    all_exercises = [e for _, e in exercises]
    cov = coverage(all_exercises, rules)
    if issues := check_coverage(cov, rules):
        raise CatalogueError(issues)

    return Catalogue(
        version=vocab.version,
        content_hash=hash_files(root, names),
        files=tuple(names),
        vocab=vocab,
        exercises=tuple(all_exercises),
        coverage=cov,
    )


def _with_exercise_id(issue: Issue, data: dict) -> Issue:
    """`exercises[3].muscles.primary` -> `goblet_squat.muscles.primary` when the id is known."""
    key = issue.key
    if key.startswith("exercises["):
        index, _, rest = key[len("exercises[") :].partition("]")
        try:
            ex_id = data["exercises"][int(index)]["id"]
        except (KeyError, IndexError, TypeError, ValueError):
            return issue
        key = f"{ex_id}{rest}" if rest else str(ex_id)
    return Issue(issue.file, key, issue.message)


@lru_cache
def get_catalogue() -> Catalogue:
    """Cached catalogue from settings (`CATALOGUE_DIR`), checked against the loaded rules."""
    return load_catalogue(get_settings().CATALOGUE_DIR, get_rules())
