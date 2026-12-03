"""Settings, read from environment variables (all optional)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _list(name: str, default: str) -> list[str]:
    return [s.strip().lower() for s in os.getenv(name, default).split(",") if s.strip()]


@dataclass
class Settings:
    # Which stores to search, comma separated: woolworths,coles,aldi,costco,amazon
    stores: list[str] = field(default_factory=lambda: _list("PRICESCOUT_STORES", "woolworths,coles,aldi,costco,amazon"))
    # SQLite file for price history
    db_path: Path = field(default_factory=lambda: Path(os.getenv("PRICESCOUT_DB", PROJECT_ROOT / "pricescout.sqlite3")))
    # Seconds to reuse a store's results for the same search
    cache_ttl: float = field(default_factory=lambda: float(os.getenv("PRICESCOUT_CACHE_TTL", "900")))
    # Seconds between requests to the same store
    min_interval: float = field(default_factory=lambda: float(os.getenv("PRICESCOUT_MIN_INTERVAL", "1.5")))
    request_timeout: float = field(default_factory=lambda: float(os.getenv("PRICESCOUT_TIMEOUT", "15")))
