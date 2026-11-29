"""Read-only information about the loaded training rules."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.rules import RulesError, RuleSet, get_rules
from app.rules.models import GoalMode, Slot

router = APIRouter(tags=["rules"])


class RulesInfo(BaseModel):
    version: str
    content_hash: str
    files: list[str]


def loaded_rules() -> RuleSet:
    try:
        return get_rules()
    except RulesError as exc:
        raise HTTPException(status_code=503, detail="rules not loaded") from exc


class RulesContent(RuleSet):
    """The full rule set, plus the session templates resolved per goal mode (§3.3 applied)."""

    resolved_sessions: dict[GoalMode, dict[str, tuple[Slot, ...]]]


@router.get("/rules", response_model=RulesInfo)
def rules_info(rules: Annotated[RuleSet, Depends(loaded_rules)]) -> RulesInfo:
    return RulesInfo(
        version=rules.version, content_hash=rules.content_hash, files=list(rules.files)
    )


@router.get("/rules/content", response_model=RulesContent)
def rules_content(rules: Annotated[RuleSet, Depends(loaded_rules)]) -> RulesContent:
    return RulesContent(
        **dict(rules),
        resolved_sessions={mode: rules.templates.resolved(mode) for mode in GoalMode},
    )
