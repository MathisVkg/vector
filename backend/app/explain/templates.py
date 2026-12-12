"""Reason codes -> the approved English sentences (rules §11 template fallback).

The LLM rewrite comes later (architecture §3); these templates are always the fallback.
"""

from app.rules.models import RuleSet


def sentence(rules: RuleSet, code: str, params: dict[str, str] | None = None) -> str:
    rc = rules.reason_codes.get(code)
    if rc is None:
        return code
    labels = rules.mobility.areas.labels  # 0.6.1: "shoulders and upper back"
    values = {
        k: labels.get(v, v.replace("_", " ")) if k == "area" else v.replace("_", " ")
        for k, v in (params or {}).items()
    }
    try:
        return rc.sentence.format(**values)
    except (KeyError, IndexError):
        return rc.sentence
