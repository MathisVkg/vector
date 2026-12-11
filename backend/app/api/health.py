"""Health check endpoint."""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import text

from app.db import get_engine
from app.rules import RulesError, get_rules
from app.system import app_version

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    db: Literal["ok", "error"]
    rules: str  # loaded rule set version, or "error"
    version: str  # TASK-020: the app version (VERSION file)


def check_db() -> bool:
    """Run `SELECT 1` against the database. Returns False on any error."""
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        logger.warning("Database health check failed", exc_info=True)
        return False
    return True


def rules_version() -> str:
    """Version of the loaded rule set, or "error"."""
    try:
        return get_rules().version
    except RulesError:
        return "error"


@router.get("/health", response_model=HealthResponse)
def health(
    db_ok: Annotated[bool, Depends(check_db)],
    rules: Annotated[str, Depends(rules_version)],
) -> HealthResponse:
    """Always HTTP 200; `db` and `rules` report the state of each dependency."""
    return HealthResponse(
        status="ok", db="ok" if db_ok else "error", rules=rules, version=app_version()
    )


@router.get("/gate", status_code=204, include_in_schema=False)
def gate() -> Response:
    """TASK-020: Caddy's `forward_auth` asks here before serving any file. ProxyMiddleware has
    already checked the host and Cloudflare Access by the time this runs (400 / 403 otherwise)."""
    return Response(status_code=204)
