"""Price history: every live price we see is stored in SQLite."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import DataSource, Offer, PricePoint

_SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    store TEXT NOT NULL,
    product_id TEXT NOT NULL,
    name TEXT NOT NULL,
    price REAL NOT NULL,
    on_special INTEGER NOT NULL,
    observed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_obs_product ON observations (store, product_id, observed_at);
"""


class PriceHistory:
    def __init__(self, path: Path | str, min_gap: timedelta = timedelta(hours=6)) -> None:
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.executescript(_SCHEMA)
        self._lock = threading.Lock()
        self._min_gap = min_gap

    def record(self, offers: list[Offer]) -> int:
        """Store live prices. Skips a product if its price is unchanged and was seen recently."""
        saved = 0
        with self._lock, self._conn:
            for o in offers:
                if o.source != DataSource.LIVE:
                    continue
                last = self._conn.execute(
                    "SELECT price, observed_at FROM observations WHERE store=? AND product_id=? "
                    "ORDER BY observed_at DESC LIMIT 1",
                    (o.store, o.store_product_id),
                ).fetchone()
                if last:
                    last_price, last_at = last
                    recent = o.fetched_at - datetime.fromisoformat(last_at) < self._min_gap
                    if recent and abs(last_price - o.price) < 0.005:
                        continue
                self._conn.execute(
                    "INSERT INTO observations (store, product_id, name, price, on_special, observed_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (o.store, o.store_product_id, o.name, o.price, int(o.on_special), o.fetched_at.isoformat()),
                )
                saved += 1
        return saved

    def get(self, store: str, product_id: str, limit: int = 500) -> list[PricePoint]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT observed_at, price, on_special FROM observations WHERE store=? AND product_id=? "
                "ORDER BY observed_at DESC LIMIT ?",
                (store, product_id, limit),
            ).fetchall()
        return [
            PricePoint(observed_at=datetime.fromisoformat(at).astimezone(timezone.utc), price=p, on_special=bool(s))
            for at, p, s in reversed(rows)
        ]

    def close(self) -> None:
        self._conn.close()
