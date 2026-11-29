"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import health, rules
from app.config import get_settings
from app.rules import RulesError, get_rules

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Invalid rules stop the app: uvicorn exits non-zero, so a broken deploy is visible.
    try:
        loaded = get_rules()
    except RulesError as exc:
        logger.critical("%s", exc)
        raise
    logger.info("Loaded training rules %s (sha256 %s)", loaded.version, loaded.content_hash)
    app.state.rules = loaded
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=settings.LOG_LEVEL.upper())

    app = FastAPI(
        title="vector",
        version="0.1.0",
        docs_url="/docs" if settings.APP_ENV == "dev" else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.include_router(health.router)
    app.include_router(rules.router)
    return app


app = create_app()
