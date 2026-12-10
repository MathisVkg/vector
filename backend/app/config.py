"""Application settings, read from environment variables and an optional `.env` file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_dir(name: str) -> Path:
    """`<name>/` next to the app in the container (/app/<name>), else at the repository root."""
    here = Path(__file__).resolve()
    candidates = (here.parents[1] / name, here.parents[2] / name)
    return next((c for c in candidates if c.is_dir()), candidates[-1])


DEFAULT_RULES_VERSION = "0.5.0"


def default_rules_dir() -> Path:
    return _default_dir("rules")


def default_catalogue_dir() -> Path:
    return _default_dir("catalogue")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Repo-root `.env` when run from `backend/`; real env vars always win.
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATABASE_URL: str = "postgresql+psycopg://vector:vector@127.0.0.1:5432/vector"
    APP_ENV: Literal["dev", "prod"] = "dev"
    LOG_LEVEL: str = "INFO"
    # Path prefix the app is served under by a reverse proxy (Caddy: /api). Empty = none.
    ROOT_PATH: str = ""

    # Auth. The session cookie is `Secure` only with HTTPS (false on LAN HTTP for now).
    COOKIE_SECURE: bool = False
    # First admin, created at startup only while the user table is empty. Remove the
    # password from the environment once the admin exists.
    BOOTSTRAP_ADMIN_EMAIL: str = ""
    BOOTSTRAP_ADMIN_PASSWORD: SecretStr = SecretStr("")

    # Training rules (rules/v<major>.<minor>/). Empty RULES_DIR = auto-detect. This default is
    # the single source of the rules version (TASK-013): an empty RULES_VERSION means it, so
    # Compose passes the variable through without a default of its own.
    RULES_DIR: Path = default_rules_dir()
    RULES_VERSION: str = DEFAULT_RULES_VERSION

    # Exercise catalogue (catalogue/). Empty CATALOGUE_DIR = auto-detect.
    CATALOGUE_DIR: Path = default_catalogue_dir()

    # LLM gateway (TASK-009): any OpenAI-compatible server (LM Studio, Ollama, a hosted API).
    # Off by default; when off, slow or wrong, the app behaves exactly as without it.
    LLM_ENABLED: bool = False
    LLM_BASE_URL: str = "http://127.0.0.1:1234/v1"
    LLM_MODEL: str = ""
    LLM_API_KEY: SecretStr = SecretStr("")
    # Total time for one call, including the wait for the one-at-a-time slot. TASK-018: each
    # feature has its own (a CPU server is slow); LLM_TIMEOUT_S is for any other call.
    LLM_TIMEOUT_S: float = Field(30.0, gt=0, le=600)
    LLM_SUGGEST_TIMEOUT_S: float = Field(120.0, gt=0, le=3600)  # goal suggestion (TASK-019: 120)
    LLM_EXPLAIN_TIMEOUT_S: float = Field(60.0, gt=0, le=3600)  # "why this exercise"
    # TASK-019: one background goal suggestion when the server is found (app start, server
    # back), so the model is loaded before a person asks
    LLM_WARMUP: bool = True
    # The block outline call (a block's week titles and notes): may use a bigger model than the
    # explanations and the goal suggestion (default: LLM_MODEL) and gets the most time.
    LLM_PLANNER_MODEL: str = ""
    LLM_PLANNER_TIMEOUT_S: float = Field(180.0, gt=0, le=3600)
    # Send limitation details (health data) to the model. Off: only "a joint you protect".
    LLM_ALLOW_HEALTH_DATA: bool = False
    # TASK-012: max_tokens sent with every call (an answer cut at the limit is retried once,
    # then the feature falls back). The block outline is the longest answer (TASK-013).
    LLM_MAX_TOKENS: int = Field(2048, ge=64, le=32768)

    @field_validator("RULES_DIR", "CATALOGUE_DIR", mode="before")
    @classmethod
    def _empty_dir(cls, value: object, info: ValidationInfo) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return (
                default_rules_dir() if info.field_name == "RULES_DIR" else default_catalogue_dir()
            )
        return value

    @field_validator("RULES_VERSION", mode="before")
    @classmethod
    def _empty_version(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return DEFAULT_RULES_VERSION
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
