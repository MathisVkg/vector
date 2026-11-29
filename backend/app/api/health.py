"""Health check endpoint."""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text

from app.db import get_engine

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    db: Literal["ok", "error"]


def check_db() -> bool:
    """Run `SELECT 1` against the database. Returns False on any error."""
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        logger.warning("Database health check failed", exc_info=True)
        return False
    return True


@router.get("/health", response_model=HealthResponse)
def health(db_ok: Annotated[bool, Depends(check_db)]) -> HealthResponse:
    """Always HTTP 200; `db` reports whether the database answered."""
    return HealthResponse(status="ok", db="ok" if db_ok else "error")
