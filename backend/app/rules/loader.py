"""Load, validate and cross-check a rule set from `rules/v<major>.<minor>/`."""

import hashlib
import re
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.rules.checks import Issue, run_checks
from app.rules.models import (
    DeloadFile,
    DosingFile,
    EmphasisFile,
    GoalsFile,
    MobilityFile,
    PatternsFile,
    ProgressionFile,
    ReasonCodesFile,
    RecoveryFile,
    RuleSet,
    RuleSetFile,
    SelectionFile,
    SessionFile,
    TemplatesFile,
    VolumeFile,
)

# file name -> (RuleSet field, model)
RULE_FILES: dict[str, tuple[str, type[BaseModel]]] = {
    "rule_set.yaml": ("rule_set", RuleSetFile),
    "patterns.yaml": ("patterns", PatternsFile),
    "templates.yaml": ("templates", TemplatesFile),
    "session.yaml": ("session", SessionFile),
    "dosing.yaml": ("dosing", DosingFile),
    "volume.yaml": ("volume", VolumeFile),
    "recovery.yaml": ("recovery", RecoveryFile),
    "progression.yaml": ("progression", ProgressionFile),
    "deload.yaml": ("deload", DeloadFile),
    "selection.yaml": ("selection", SelectionFile),
    "reason_codes.yaml": ("reason_codes", ReasonCodesFile),
    "emphasis.yaml": ("emphasis", EmphasisFile),
    "goals.yaml": ("goals", GoalsFile),
    "mobility.yaml": ("mobility", MobilityFile),  # 0.6.0
}

_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


class RulesError(Exception):
    """The rule set could not be loaded. `issues` lists every problem found."""

    def __init__(self, issues: list[Issue]) -> None:
        self.issues = issues
        lines = "\n".join(f"  - {i}" for i in issues)
        super().__init__(f"Invalid training rules ({len(issues)} problem(s)):\n{lines}")


class UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys instead of silently overwriting."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _declaring_folder(rules_dir: Path, version: str) -> Path | None:
    m = _VERSION_RE.match(version)
    if not m or not rules_dir.is_dir():
        return None
    for candidate in sorted(rules_dir.glob(f"v{m[1]}.*"), reverse=True):
        head = candidate / "rule_set.yaml"
        if head.is_file():
            data = yaml.safe_load(head.read_text(encoding="utf-8")) or {}
            if str(data.get("version")) == version:
                return candidate
    return None


def folder_for(version: str) -> str:
    """`0.1.0` -> `v0.1`."""
    m = _VERSION_RE.match(version)
    if not m:
        raise RulesError([Issue("<settings>", "RULES_VERSION", f"invalid version {version!r}")])
    return f"v{m[1]}.{m[2]}"


def hash_files(directory: Path, names: Iterable[str]) -> str:
    """SHA-256 over files sorted by relative name (name + content, line endings normalised)."""
    h = hashlib.sha256()
    for name in sorted(names):
        data = (directory / name).read_bytes().replace(b"\r\n", b"\n")
        h.update(name.encode())
        h.update(b"\0")
        h.update(data)
        h.update(b"\0")
    return h.hexdigest()


def content_hash(directory: Path) -> str:
    """SHA-256 over the rule files sorted by name."""
    return hash_files(directory, RULE_FILES)


def _loc(loc: tuple[int | str, ...]) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += f".{part}" if out else str(part)
    return out


def pydantic_issues(file: str, err: ValidationError) -> list[Issue]:
    issues = []
    for e in err.errors():
        # Drop pydantic's internal union / validator tags from the location.
        loc = tuple(p for p in e["loc"] if not (isinstance(p, str) and p.startswith("function-")))
        msg = e["msg"].removeprefix("Value error, ")
        if e["type"] in ("enum", "literal_error"):
            msg = f"got {e['input']!r}; {msg[0].lower()}{msg[1:]}"
        issues.append(Issue(file, _loc(loc), msg))
    return issues


def read_yaml(directory: Path, name: str, issues: list[Issue]) -> Any:
    path = directory / name
    try:
        with path.open(encoding="utf-8") as fh:
            data = yaml.load(fh, Loader=UniqueKeyLoader)  # noqa: S506 – SafeLoader subclass
    except yaml.YAMLError as exc:
        issues.append(Issue(name, "", f"invalid YAML: {exc}"))
        return None
    if not isinstance(data, dict):
        issues.append(Issue(name, "", "the file must contain a mapping"))
        return None
    return data


def load_rules(rules_dir: Path | str, version: str) -> RuleSet:
    """Load `rules_dir/v<major>.<minor>/`, validate every file and run the cross-file checks.

    Raises `RulesError` listing every problem (file + key + message).
    """
    folder = folder_for(version)
    directory = Path(rules_dir) / folder
    if not directory.is_dir():
        # A newer minor version may live in an older folder of the same major (0.2.0 is kept
        # in rules/v0.1, TASK-011): use it when its rule_set.yaml declares this version.
        directory = _declaring_folder(Path(rules_dir), version) or directory
        folder = directory.name
    if not directory.is_dir():
        raise RulesError([Issue(str(directory), "", "rule folder not found")])

    issues: list[Issue] = []
    present = {p.name for p in directory.glob("*.yaml")}
    for name in sorted(set(RULE_FILES) - present):
        issues.append(Issue(name, "", "file missing"))
    for name in sorted(present - set(RULE_FILES)):
        issues.append(Issue(name, "", "unknown rule file"))
    if issues:
        raise RulesError(issues)

    parsed: dict[str, BaseModel] = {}
    for name, (field, model) in RULE_FILES.items():
        data = read_yaml(directory, name, issues)
        if data is None:
            continue
        file_version = data.get("version")
        if file_version != version:
            issues.append(
                Issue(
                    name,
                    "version",
                    f"{file_version!r} does not match the expected version {version!r} "
                    f"(folder {folder})",
                )
            )
        try:
            parsed[field] = model.model_validate(data)
        except ValidationError as exc:
            issues.extend(pydantic_issues(name, exc))
    if issues:
        raise RulesError(issues)

    rules = RuleSet(
        version=version,
        content_hash=content_hash(directory),
        files=tuple(sorted(RULE_FILES)),
        **parsed,
    )
    if issues := run_checks(rules):
        raise RulesError(issues)
    return rules


@lru_cache
def get_rules() -> RuleSet:
    """Cached rule set from settings (`RULES_DIR`, `RULES_VERSION`). Usable as a dependency."""
    settings = get_settings()
    return load_rules(settings.RULES_DIR, settings.RULES_VERSION)
