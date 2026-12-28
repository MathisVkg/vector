"""FastAPI application factory."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy.orm import Session
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api import (
    admin,
    auth,
    backups,
    blocks,
    catalogue,
    health,
    llm,
    me,
    mobility,
    plans,
    rules,
    setups,
    training,
)
from app.config import get_settings
from app.db import get_async_engine, get_engine
from app.exercises import Catalogue, CatalogueError, get_catalogue
from app.exercises.sync import sync_catalogue
from app.llm_gateway import client as llm_client
from app.llm_gateway import retention
from app.llm_gateway import status as llm_status
from app.plans import jobs as planner_jobs
from app.profiles import purge
from app.profiles.users import bootstrap_admin, current_user
from app.rules import RulesError, get_rules
from app.security.net import ProxyMiddleware
from app.system import app_version, install_error_buffer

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
    try:
        await bootstrap_admin()
    except Exception:
        # Like the catalogue sync: logged, the app keeps running (e.g. migrations not applied).
        logger.exception("Creating the bootstrap admin failed")
    settings = get_settings()
    if llm_client.configured(settings):
        logger.info(
            "LLM assistant on: %s model %s (timeouts: suggestion %g s, outline %g s, "
            "explanation %g s; health data %s)",
            llm_status.host_of(settings.LLM_BASE_URL),
            settings.LLM_MODEL,
            settings.LLM_SUGGEST_TIMEOUT_S,
            settings.LLM_PLANNER_TIMEOUT_S,
            settings.LLM_EXPLAIN_TIMEOUT_S,
            "allowed" if settings.LLM_ALLOW_HEALTH_DATA else "not sent",
        )
    else:
        logger.info("LLM assistant off: the app uses its deterministic fallbacks")
    # Planner jobs left running by a restart can't finish (TASK-011).
    await planner_jobs.fail_interrupted()
    # Prune the LLM call log now and once a day.
    await retention.prune_once()
    pruner = asyncio.create_task(retention.run_daily())
    # TASK-023: closed accounts are deleted for good once their 7 days are over (hourly check)
    await purge.purge_once()
    purger = asyncio.create_task(purge.run_hourly())
    # TASK-018: the assistant status is probed in the background (the request never waits).
    prober = asyncio.create_task(llm_status.run_loop())
    try:
        yield
    finally:
        for task in (pruner, purger):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await llm_status.stop(prober)
        await get_async_engine().dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=settings.LOG_LEVEL.upper())
    install_error_buffer()  # TASK-020: the last server errors for the System page

    app = FastAPI(
        title="vector",
        version=app_version(),
        docs_url="/docs" if settings.APP_ENV == "dev" else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    if root_path := settings.ROOT_PATH.rstrip("/"):
        app.add_middleware(RootPathMiddleware, root_path=root_path)
    # TASK-020 (outermost): real client IP and scheme, allowed hosts, the Cloudflare Access check
    app.add_middleware(ProxyMiddleware)
    app.state.catalogue_sync = "skipped"
    # Public: health and auth (and the OpenAPI docs in dev). Everything else needs a login.
    app.include_router(health.router)
    app.include_router(auth.router)
    logged_in = [Depends(current_user)]
    app.include_router(rules.router, dependencies=logged_in)
    app.include_router(catalogue.router, dependencies=logged_in)
    app.include_router(me.router, dependencies=logged_in)
    app.include_router(setups.router)  # its router requires login itself
    app.include_router(plans.router)  # its router requires login itself
    app.include_router(training.router)  # its router requires login itself
    app.include_router(blocks.router)  # its router requires login itself
    app.include_router(mobility.router)  # TASK-021; its router requires login itself
    app.include_router(llm.router, dependencies=logged_in)
    app.include_router(admin.router)  # admin only
    app.include_router(backups.router)  # TASK-027; admin only
    return app


app = create_app()
