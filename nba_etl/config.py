"""Runtime settings, read from environment variables (and a local .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = PROJECT_ROOT / "sql"

load_dotenv(PROJECT_ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    database_url: str
    request_delay: float  # seconds to wait between API calls
    request_timeout: int  # seconds before an API call is abandoned
    max_retries: int


def get_settings() -> Settings:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Copy .env.example to .env and fill it in."
        )
    return Settings(
        database_url=url,
        request_delay=float(os.getenv("NBA_REQUEST_DELAY", "0.6")),
        request_timeout=int(os.getenv("NBA_REQUEST_TIMEOUT", "60")),
        max_retries=int(os.getenv("NBA_MAX_RETRIES", "5")),
    )
