"""Application settings, read from environment variables and an optional `.env` file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_dir(name: str) -> Path:
    """`<name>/` next to the app in the container (/app/<name>), else at the repository root."""
    here = Path(__file__).resolve()
    candidates = (here.parents[1] / name, here.parents[2] / name)
    return next((c for c in candidates if c.is_dir()), candidates[-1])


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

    # Training rules (rules/v<major>.<minor>/). Empty RULES_DIR = auto-detect.
    RULES_DIR: Path = default_rules_dir()
    RULES_VERSION: str = "0.1.0"

    # Exercise catalogue (catalogue/). Empty CATALOGUE_DIR = auto-detect.
    CATALOGUE_DIR: Path = default_catalogue_dir()

    # Placeholders for the LLM gateway (unused for now).
    LLM_BASE_URL: str = "http://127.0.0.1:11434/v1"
    LLM_MODEL: str = ""

    @field_validator("RULES_DIR", "CATALOGUE_DIR", mode="before")
    @classmethod
    def _empty_dir(cls, value: object, info: ValidationInfo) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return (
                default_rules_dir() if info.field_name == "RULES_DIR" else default_catalogue_dir()
            )
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
