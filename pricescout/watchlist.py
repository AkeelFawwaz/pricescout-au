"""Tracked searches and the result of each daily check, stored in SQLite."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, computed_field

from .matching import normalise
from .models import SearchResponse

WatchKind = Literal["search", "barcode"]
MAX_WATCHES = 50  # keep the daily job small and polite

_SCHEMA = """
CREATE TABLE IF NOT EXISTS watches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE,
    query TEXT NOT NULL,
    kind TEXT NOT NULL,
    stores TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watch_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    watch_id INTEGER NOT NULL,
    checked_at TEXT NOT NULL,
    best_store TEXT,
    best_name TEXT,
    best_price REAL,
    unit_price REAL,
    per TEXT,
    stores_ok TEXT NOT NULL,
    stores_failed TEXT NOT NULL,
    offer_count INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_watch_results ON watch_results (watch_id, checked_at);
"""


class WatchlistFullError(RuntimeError):
    pass


class WatchResult(BaseModel):
    checked_at: datetime
    best_store: str | None = None
    best_name: str | None = None
    best_price: float | None = None
    unit_price: float | None = None
    per: str | None = None
    stores_ok: list[str] = []
    stores_failed: list[str] = []
    offer_count: int = 0


class Watch(BaseModel):
    id: int
    query: str
    kind: WatchKind
    stores: list[str] | None = None
    created_at: datetime
    latest: WatchResult | None = None
    previous: WatchResult | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def change(self) -> float | None:
        """Change in best unit price since the previous check (negative means cheaper)."""
        a, b = self.latest, self.previous
        if not (a and b) or a.unit_price is None or b.unit_price is None or a.per != b.per:
            return None
        return round(a.unit_price - b.unit_price, 4)


def _csv(values: list[str] | None) -> str | None:
    return ",".join(values) if values else None


def _list(value: str | None) -> list[str]:
    return [v for v in (value or "").split(",") if v]


class Watchlist:
    def __init__(self, path: Path | str) -> None:
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.executescript(_SCHEMA)
        self._lock = threading.Lock()

    @staticmethod
    def _key(query: str, kind: WatchKind, stores: list[str] | None) -> str:
        return f"{kind}|{normalise(query)}|{_csv(sorted(stores)) if stores else '*'}"

    def add(self, query: str, kind: WatchKind = "search", stores: list[str] | None = None) -> Watch:
        """Track a search. Adding the same search again returns the existing entry."""
        key = self._key(query, kind, stores)
        with self._lock, self._conn:
            row = self._conn.execute("SELECT id FROM watches WHERE key=?", (key,)).fetchone()
            if row is None:
                (count,) = self._conn.execute("SELECT COUNT(*) FROM watches").fetchone()
                if count >= MAX_WATCHES:
                    raise WatchlistFullError(f"You can track up to {MAX_WATCHES} searches.")
                cur = self._conn.execute(
                    "INSERT INTO watches (key, query, kind, stores, created_at) VALUES (?, ?, ?, ?, ?)",
                    (key, query.strip(), kind, _csv(stores), datetime.now(timezone.utc).isoformat()),
                )
                watch_id = cur.lastrowid
            else:
                watch_id = row[0]
        watch = self.get(watch_id)
        assert watch is not None
        return watch

    def remove(self, watch_id: int) -> bool:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM watch_results WHERE watch_id=?", (watch_id,))
            return self._conn.execute("DELETE FROM watches WHERE id=?", (watch_id,)).rowcount > 0

    def _results(self, watch_id: int, limit: int) -> list[WatchResult]:
        rows = self._conn.execute(
            "SELECT checked_at, best_store, best_name, best_price, unit_price, per, stores_ok, stores_failed, offer_count "
            "FROM watch_results WHERE watch_id=? ORDER BY checked_at DESC, id DESC LIMIT ?",
            (watch_id, limit),
        ).fetchall()
        return [
            WatchResult(
                checked_at=datetime.fromisoformat(r[0]), best_store=r[1], best_name=r[2], best_price=r[3],
                unit_price=r[4], per=r[5], stores_ok=_list(r[6]), stores_failed=_list(r[7]), offer_count=r[8],
            )
            for r in rows
        ]

    def _watch(self, row: tuple) -> Watch:
        results = self._results(row[0], 2)
        return Watch(
            id=row[0], query=row[1], kind=row[2], stores=_list(row[3]) or None,
            created_at=datetime.fromisoformat(row[4]),
            latest=results[0] if results else None,
            previous=results[1] if len(results) > 1 else None,
        )

    def get(self, watch_id: int) -> Watch | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, query, kind, stores, created_at FROM watches WHERE id=?", (watch_id,)
            ).fetchone()
            return self._watch(row) if row else None

    def list(self) -> list[Watch]:
        with self._lock:
            rows = self._conn.execute("SELECT id, query, kind, stores, created_at FROM watches ORDER BY id").fetchall()
            return [self._watch(r) for r in rows]

    def history(self, watch_id: int, limit: int = 365) -> list[WatchResult]:
        with self._lock:
            return list(reversed(self._results(watch_id, limit)))

    def record(self, watch_id: int, response: SearchResponse, checked_at: datetime | None = None) -> WatchResult:
        """Save the outcome of one check of a tracked search."""
        best = response.best_value
        result = WatchResult(
            checked_at=(checked_at or datetime.now(timezone.utc)).astimezone(timezone.utc),  # UTC sorts as text
            best_store=best.store if best else None,
            best_name=best.name if best else None,
            best_price=best.price if best else None,
            unit_price=best.unit_price.price if best and best.unit_price else None,
            per=best.unit_price.per if best and best.unit_price else None,
            stores_ok=[s.store for s in response.stores if s.status == "ok"],
            stores_failed=[s.store for s in response.stores if s.status != "ok"],
            offer_count=len(response.offers),
        )
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO watch_results (watch_id, checked_at, best_store, best_name, best_price, unit_price, per, "
                "stores_ok, stores_failed, offer_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    watch_id, result.checked_at.isoformat(), result.best_store, result.best_name, result.best_price,
                    result.unit_price, result.per, _csv(result.stores_ok) or "", _csv(result.stores_failed) or "",
                    result.offer_count,
                ),
            )
        return result

    def close(self) -> None:
        self._conn.close()
