# syntax=docker/dockerfile:1
# Build context: repository root (see docker-compose.yml).
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# Install dependencies first (cached layer), without dev tools.
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

# TASK-020: the app version (shown on System)
COPY VERSION ./VERSION
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY backend/app ./app

# Training rules and exercise catalogue (loaded and validated at startup).
COPY rules ./rules
COPY catalogue ./catalogue
ENV RULES_DIR=/app/rules \
    CATALOGUE_DIR=/app/catalogue

# Normalise permissions: files copied from the build context keep the host's mode bits,
# which can be 000 on ACL-based NAS shares (e.g. UGOS), making them unreadable at runtime.
RUN useradd --create-home --uid 1000 vector \
    && chmod -R u=rwX,go=rX /app \
    && chown -R vector:vector /app
USER vector

EXPOSE 8000

# One worker: the sign-in protection counts in memory (app/security/throttle.py). The access
# log is written by the app (ProxyMiddleware) with the real client IP, not uvicorn's.

CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log"]
