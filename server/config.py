"""Settings come from a .env file (see .env.example) and environment variables.

Variables already set in the environment win over the file, so a deploy can override single values.
ENV_FILE points to another file (e.g. ENV_FILE=/etc/alerts/.env); the default is <repo>/.env.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


def _load_env_file() -> None:
    path = Path(os.environ.get("ENV_FILE", ROOT / ".env"))
    if path.is_file():
        load_dotenv(path, override=False)


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    return default if value is None else value.strip().lower() in ("1", "true", "yes", "on")


def _path(name: str, default: str) -> str:
    """Path setting; relative paths are relative to the repo root, empty stays empty."""
    value = os.environ.get(name) or default
    if not value:
        return ""
    path = Path(value).expanduser()
    return str(path if path.is_absolute() else ROOT / path)


def load() -> dict:
    _load_env_file()
    return {
        "DB_PATH": _path("DB_PATH", "var/alerts.sqlite3"),
        # ukrainealarm
        "UKRAINEALARM_TOKEN": os.environ.get("UKRAINEALARM_TOKEN", ""),
        "UKRAINEALARM_WEBHOOK_PUBKEY_PATH": _path("UKRAINEALARM_WEBHOOK_PUBKEY_PATH", ""),
        "WEBHOOK_VERIFY_SIGNATURE": _bool("WEBHOOK_VERIFY_SIGNATURE", True),
        # eTryvoga
        "ETRYVOGA_BASE_URL": os.environ.get("ETRYVOGA_BASE_URL", ""),  # private, only in .env
        "POLL_SECONDS": int(os.environ.get("POLL_SECONDS", "30")),
        "RECONCILE_AT": os.environ.get("RECONCILE_AT", "01:00"),  # HH:MM UTC
        # background jobs
        "SCHEDULER_ENABLED": _bool("SCHEDULER_ENABLED", True),
        # /alerts/health thresholds (seconds)
        "HEALTH_MAX_WEBHOOK_AGE": int(os.environ.get("HEALTH_MAX_WEBHOOK_AGE", str(6 * 3600))),
        "HEALTH_MAX_POLL_AGE": int(os.environ.get("HEALTH_MAX_POLL_AGE", str(5 * 60))),
    }
