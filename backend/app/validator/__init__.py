"""Validator: the rules §12 hard checks, shared by all planners (no planner dependency)."""

from app.validator.checks import CHECKS, Violation, context_for, validate_plan

__all__ = ["CHECKS", "Violation", "context_for", "validate_plan"]
