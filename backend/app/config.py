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


DEFAULT_RULES_VERSION = "0.8.1"

# RFC 1918, loopback, IPv6 unique-local and link-local (TASK-020: trusted proxies, the LAN).
PRIVATE_RANGES = "10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.0/8,::1/128,fc00::/7,fe80::/10"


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

    # Auth. TASK-020: the session cookie's `Secure` flag. auto = per request: on when the
    # (trusted) scheme is HTTPS, off for plain HTTP on the LAN; true / false force it.
    COOKIE_SECURE: Literal["auto", "true", "false"] = "auto"

    # TASK-020: running behind proxies (Caddy in the stack, NPM on the LAN, Cloudflare).
    # Comma-separated CIDRs whose forwarding headers (X-Forwarded-For / -Proto, X-Real-IP) are
    # believed. Default: the private ranges (NPM on the LAN, the web container) and loopback.
    TRUSTED_PROXIES: str = PRIVATE_RANGES
    # auto = CF-Connecting-IP (only when the request really came through Cloudflare), then
    # X-Real-IP, then X-Forwarded-For, only from trusted proxies. Or one header name to use only it.
    REAL_IP_HEADER: str = "auto"
    # Comma-separated host names the app answers to (any other Host → 400). "*" = any.
    ALLOWED_HOSTS: str = "localhost,127.0.0.1,192.168.0.148"
    # Cloudflare Access (both set = on): a request from outside the LAN ranges must carry a valid
    # Cf-Access-Jwt-Assertion. Team domain: `<team>.cloudflareaccess.com` (or just `<team>`).
    CF_ACCESS_TEAM_DOMAIN: str = ""
    CF_ACCESS_AUD: str = ""
    # Comma-separated CIDRs that count as the LAN (no Access check). Default: the private ranges.
    LAN_RANGES: str = PRIVATE_RANGES
    # true = a request from outside the LAN ranges is accepted only when it reached our proxies
    # from a Cloudflare address (the same check that makes CF-Connecting-IP believable); anything
    # else (e.g. the public IP with the right Host, skipping Cloudflare) gets 403.
    REQUIRE_CLOUDFLARE: bool = False

    # TASK-023: the address users open the app at (e.g. https://vector.example.com). Every link
    # the app creates (invite, password reset) starts with it, never with the request's Host.
    # Empty = the API returns only the path and the browser adds its own origin (local dev).
    PUBLIC_URL: str = ""

    # TASK-023 phase 2: email (plain SMTP, e.g. Brevo: smtp-relay.brevo.com, 587 STARTTLS).
    # Off while SMTP_HOST or MAIL_FROM is empty: links are then only shown to the admin.
    # Port 465 = TLS from the start; any other port must offer STARTTLS before the password
    # is sent (only a loopback host may skip it, for local tests).
    SMTP_HOST: str = ""
    SMTP_PORT: int = Field(587, ge=1, le=65535)
    SMTP_USER: str = ""
    SMTP_PASSWORD: SecretStr = SecretStr("")
    MAIL_FROM: str = ""  # e.g. vector <vector@example.com>
    MAIL_REPLY_TO: str = ""

    # TASK-020: backups (read only: the status file the backup service writes) and the version.
    BACKUP_STATUS_FILE: Path | None = None
    # TASK-027: where the app asks the backup service for work (System → Backups); empty = off
    BACKUP_REQUEST_DIR: Path | None = None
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

    @field_validator("COOKIE_SECURE", mode="before")
    @classmethod
    def _cookie_secure(cls, value: object) -> object:
        if isinstance(value, bool):
            return "true" if value else "false"
        if value is None or (isinstance(value, str) and not value.strip()):
            return "auto"
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("BACKUP_STATUS_FILE", "BACKUP_REQUEST_DIR", mode="before")
    @classmethod
    def _empty_path(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("RULES_VERSION", mode="before")
    @classmethod
    def _empty_version(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return DEFAULT_RULES_VERSION
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
