"""Price history: every live price we see is stored in SQLite.

Each observation also keeps the whole listing as JSON, so when a store is blocked or down the
app can show the prices it last saw there (`last_seen`) instead of illustrative sample data.
"""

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


# Filled in per search by the service, so not part of the stored listing.
_NOT_STORED = {"relevance", "rank", "matched_by", "insight"}


class PriceHistory:
    def __init__(self, path: Path | str, min_gap: timedelta = timedelta(hours=6)) -> None:
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.executescript(_SCHEMA)
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(observations)")}
        if "offer_json" not in columns:  # databases created before last-seen fallback
            self._conn.execute("ALTER TABLE observations ADD COLUMN offer_json TEXT")
        self._lock = threading.Lock()
        self._min_gap = min_gap

    def record(self, offers: list[Offer]) -> int:
        """Store live prices. Skips a product if its price is unchanged and was seen recently."""
        saved = 0
        with self._lock, self._conn:
            for o in offers:
                if o.source != DataSource.LIVE:
                    continue
                # Stored as UTC text, so ORDER BY observed_at is time order.
                at = o.fetched_at.astimezone(timezone.utc)
                last = self._conn.execute(
                    "SELECT price, observed_at FROM observations WHERE store=? AND product_id=? "
                    "ORDER BY observed_at DESC LIMIT 1",
                    (o.store, o.store_product_id),
                ).fetchone()
                if last:
                    last_price, last_at = last
                    recent = at - datetime.fromisoformat(last_at) < self._min_gap
                    if recent and abs(last_price - o.price) < 0.005:
                        continue
                self._conn.execute(
                    "INSERT INTO observations (store, product_id, name, price, on_special, observed_at, offer_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (o.store, o.store_product_id, o.name, o.price, int(o.on_special), at.isoformat(),
                     o.model_dump_json(exclude=_NOT_STORED)),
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

    def last_seen(self, store: str, since: datetime) -> list[Offer]:
        """The latest recorded listing of every product seen at `store` since `since`."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT o.offer_json, o.observed_at FROM observations o JOIN ("
                "  SELECT MAX(id) AS id FROM observations WHERE store=? AND offer_json IS NOT NULL GROUP BY product_id"
                ") latest ON o.id = latest.id",
                (store,),
            ).fetchall()
        offers = []
        for offer_json, observed_at in rows:
            seen = datetime.fromisoformat(observed_at).astimezone(timezone.utc)
            if seen >= since:
                offers.append(Offer.model_validate_json(offer_json).model_copy(
                    update={"source": DataSource.CACHED, "fetched_at": seen}))
        return offers

    def close(self) -> None:
        self._conn.close()
