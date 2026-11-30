"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.orm import Session
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api import catalogue, health, rules
from app.config import get_settings
from app.db import get_engine
from app.exercises import Catalogue, CatalogueError, get_catalogue
from app.exercises.sync import sync_catalogue
from app.rules import RulesError, get_rules

logger = logging.getLogger(__name__)


class RootPathMiddleware:
    """Serve the app under a proxy prefix (ROOT_PATH, e.g. /api) that the proxy strips.

    Sets the ASGI `root_path`, so `/docs` and `/openapi.json` point to `/api/...`. Used instead of
    FastAPI's deprecated `root_path=` argument; works the same as `uvicorn --root-path`.
    """

    def __init__(self, app: ASGIApp, root_path: str) -> None:
        self.app = app
        self.root_path = root_path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            scope = {**scope, "root_path": self.root_path}
        await self.app(scope, receive, send)


def _log_coverage(cat: Catalogue) -> None:
    for pattern, cov in cat.coverage.patterns.items():
        guarantee = (
            f"fallback {' -> '.join(cov.fallback_chain)}"
            if cov.guarantee == "fallback"
            else "bodyweight option"
        )
        logger.info(
            "Catalogue %-13s %3d exercises (%d curated, %d draft); §2: %s",
            pattern,
            cov.total,
            cov.curated,
            cov.draft,
            guarantee,
        )
    for warning in cat.coverage.warnings:
        logger.warning("Catalogue coverage: %s", warning)


def _sync(cat: Catalogue) -> str:
    """Sync the catalogue into the database. Returns "synced", "unchanged" or "error"."""
    try:
        with Session(get_engine()) as session, session.begin():
            result = sync_catalogue(session, cat)
    except Exception:
        # The app keeps running (like /health with db: error); the API serves the YAML catalogue.
        logger.exception("Catalogue sync into the database failed")
        return "error"
    if not result.changed:
        logger.info("Catalogue unchanged in the database (sha256 %s)", cat.content_hash)
        return "unchanged"
    logger.info(
        "Catalogue synced: %d inserted, %d updated, %d deactivated",
        result.inserted,
        result.updated,
        result.deactivated,
    )
    return "synced"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Invalid rules or catalogue stop the app: uvicorn exits non-zero, so a broken deploy
    # is visible.
    try:
        loaded = get_rules()
    except RulesError as exc:
        logger.critical("%s", exc)
        raise
    logger.info("Loaded training rules %s (sha256 %s)", loaded.version, loaded.content_hash)
    app.state.rules = loaded

    try:
        cat = get_catalogue()
    except CatalogueError as exc:
        logger.critical("%s", exc)
        raise
    logger.info(
        "Loaded exercise catalogue %s: %d exercises (sha256 %s)",
        cat.version,
        len(cat.exercises),
        cat.content_hash,
    )
    _log_coverage(cat)
    app.state.catalogue = cat
    app.state.catalogue_sync = _sync(cat)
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
    if root_path := settings.ROOT_PATH.rstrip("/"):
        app.add_middleware(RootPathMiddleware, root_path=root_path)
    app.state.catalogue_sync = "skipped"
    app.include_router(health.router)
    app.include_router(rules.router)
    app.include_router(catalogue.router)
    return app


app = create_app()
