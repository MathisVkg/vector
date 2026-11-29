"""Application settings, read from environment variables and an optional `.env` file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def default_rules_dir() -> Path:
    """`rules/` next to the app in the container (/app/rules), else at the repository root."""
    here = Path(__file__).resolve()
    candidates = (here.parents[1] / "rules", here.parents[2] / "rules")
    return next((c for c in candidates if c.is_dir()), candidates[-1])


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

    # Training rules (rules/v<major>.<minor>/). Empty RULES_DIR = auto-detect.
    RULES_DIR: Path = default_rules_dir()
    RULES_VERSION: str = "0.1.0"

    # Placeholders for the LLM gateway (unused for now).
    LLM_BASE_URL: str = "http://127.0.0.1:11434/v1"
    LLM_MODEL: str = ""

    @field_validator("RULES_DIR", mode="before")
    @classmethod
    def _empty_rules_dir(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return default_rules_dir()
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
