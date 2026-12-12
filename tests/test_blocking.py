"""Blocked stores: cool-down between attempts, and last-seen real prices instead of sample data."""

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from pricescout.history import PriceHistory
from pricescout.models import DataSource, Offer
from pricescout.sample import SampleCatalog
from pricescout.service import PriceService
from pricescout.specials import STORE_TIME, WEDNESDAY
from pricescout.stores import StoreAdapter, StoreBlockedError
from pricescout.units import parse_quantity, unit_price_for

NOW = datetime.now(timezone.utc)


class SwitchableStore(StoreAdapter):
    """Returns its offers, or raises `error` while one is set."""

    homepage = "https://example.invalid/"

    def __init__(self, key, offers=(), error=None):
        super().__init__(min_interval=0)
        self.key, self.name = key, key.title()
        self.offers, self.error, self.calls = list(offers), error, 0

    async def search(self, query, limit=10):
        self.calls += 1
        if self.error:
            raise self.error
        return [o.model_copy(update={"fetched_at": datetime.now(timezone.utc)}) for o in self.offers[:limit]]


def lamingtons(store="coles", price=5.50, product_id="lam-1"):
    return Offer(
        store=store, store_product_id=product_id, name="Bakery Lamingtons 6 Pack", brand="Bakery", size="6 pack",
        price=price, unit_price=unit_price_for(price, parse_quantity("6 pack")), url="https://example.invalid/lam",
    )


def service_with(tmp_path, *stores, **kwargs):
    kwargs.setdefault("cache_ttl", 0)
    return PriceService({s.key: s for s in stores}, SampleCatalog(), PriceHistory(tmp_path / "h.sqlite3"), **kwargs)


def search(service, query="lamingtons", mode="auto"):
    return asyncio.run(service.search(query, mode=mode))


# ---- history keeps whole listings ----

def test_last_seen_returns_the_latest_listing_per_product(tmp_path):
    history = PriceHistory(tmp_path / "h.sqlite3")
    history.record([lamingtons(price=6.00).model_copy(update={"fetched_at": NOW - timedelta(days=3)})])
    history.record([lamingtons(price=5.50).model_copy(update={"fetched_at": NOW - timedelta(days=1)})])
    history.record([lamingtons(product_id="old").model_copy(update={"fetched_at": NOW - timedelta(days=30)})])

    seen = history.last_seen("coles", since=NOW - timedelta(days=14))
    assert [(o.store_product_id, o.price) for o in seen] == [("lam-1", 5.50)]
    o = seen[0]
    assert o.source == DataSource.CACHED
    assert o.size == "6 pack" and o.unit_price.per == "each" and o.url == "https://example.invalid/lam"
    assert o.fetched_at.date() == (NOW - timedelta(days=1)).date()
    assert history.last_seen("woolworths", since=NOW - timedelta(days=14)) == []


def test_databases_from_before_last_seen_are_upgraded(tmp_path):
    path = tmp_path / "old.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE observations (id INTEGER PRIMARY KEY AUTOINCREMENT, store TEXT NOT NULL,
                product_id TEXT NOT NULL, name TEXT NOT NULL, price REAL NOT NULL,
                on_special INTEGER NOT NULL, observed_at TEXT NOT NULL);
        """)
        conn.execute("INSERT INTO observations (store, product_id, name, price, on_special, observed_at) "
                     "VALUES ('coles', 'x', 'Old row', 1.0, 0, ?)", (NOW.isoformat(),))
    history = PriceHistory(path)
    assert history.last_seen("coles", since=NOW - timedelta(days=1)) == []  # old rows have no listing
    assert [p.price for p in history.get("coles", "x")] == [1.0]  # but their history still works
    history.record([lamingtons()])
    assert len(history.last_seen("coles", since=NOW - timedelta(days=1))) == 1


# ---- fallback order: live, then last seen, then sample ----

def test_blocked_store_shows_its_last_seen_prices(tmp_path):
    coles = SwitchableStore("coles", [lamingtons()])
    service = service_with(tmp_path, coles)
    assert search(service).stores[0].source == DataSource.LIVE  # recorded to history

    coles.error = StoreBlockedError("Coles bot protection blocked the request")
    resp = search(service)
    status = resp.stores[0]
    assert (status.status, status.source, status.count) == ("fallback", DataSource.CACHED, 1)
    assert "bot protection" in status.error
    offer = resp.offers[0]
    assert offer.source == DataSource.CACHED and offer.price == 5.50
    assert resp.best_value is not None  # last-seen prices take part in the comparison


def test_last_seen_prices_must_match_the_query(tmp_path):
    coles = SwitchableStore("coles", [lamingtons()])
    service = service_with(tmp_path, coles)
    search(service)
    coles.error = StoreBlockedError("blocked")
    resp = search(service, "vegemite 380g")
    assert resp.stores[0].source == DataSource.SAMPLE  # nothing relevant last seen, so sample data


def test_old_last_seen_prices_are_not_used(tmp_path):
    service = service_with(tmp_path, SwitchableStore("coles", error=StoreBlockedError("blocked")), last_seen_days=7)
    service.history.record([lamingtons().model_copy(update={"fetched_at": NOW - timedelta(days=8)})])
    assert search(service).stores[0].source == DataSource.SAMPLE


def _this_specials_week_started() -> datetime:
    """Midnight on the most recent Wednesday, Sydney time (written out here, not via specials.py)."""
    local = datetime.now(STORE_TIME)
    start = (local - timedelta(days=(local.weekday() - WEDNESDAY) % 7)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc)


def test_last_seen_specials_from_an_earlier_week_are_not_shown(tmp_path):
    coles = SwitchableStore("coles", error=StoreBlockedError("blocked"))
    coles.specials_start = WEDNESDAY
    service = service_with(tmp_path, coles)
    week_start = _this_specials_week_started()
    last_week = week_start - timedelta(hours=1)
    this_week = week_start + (datetime.now(timezone.utc) - week_start) / 2
    service.history.record([
        lamingtons(price=3.00, product_id="ended").model_copy(
            update={"was_price": 5.50, "on_special": True, "fetched_at": last_week}),
        lamingtons(price=3.50, product_id="current").model_copy(
            update={"was_price": 5.50, "on_special": True, "fetched_at": this_week}),
        lamingtons(price=5.50, product_id="regular").model_copy(update={"fetched_at": last_week}),
    ])
    shown = {o.store_product_id for o in search(service).offers}
    assert shown == {"current", "regular"}  # last week's special ended; its price now is unknown


def test_live_mode_never_falls_back(tmp_path):
    coles = SwitchableStore("coles", [lamingtons()])
    service = service_with(tmp_path, coles)
    search(service)
    coles.error = StoreBlockedError("blocked")
    resp = search(service, mode="live")
    assert resp.stores[0].status == "error" and resp.offers == []


def test_last_seen_prices_are_not_recorded_again(tmp_path):
    coles = SwitchableStore("coles", [lamingtons()])
    service = service_with(tmp_path, coles)
    search(service)
    coles.error = StoreBlockedError("blocked")
    search(service)
    assert len(service.history.get("coles", "lam-1")) == 1


# ---- cool-down ----

def test_blocked_store_is_left_alone_during_its_cooldown(tmp_path):
    coles = SwitchableStore("coles", [lamingtons()], error=StoreBlockedError("blocked"))
    service = service_with(tmp_path, coles, block_cooldown=600)
    search(service)
    search(service)
    assert coles.calls == 1  # the second search didn't ask Coles at all
    assert "trying again after" in search(service).stores[0].error


def test_other_failures_do_not_start_a_cooldown(tmp_path):
    coles = SwitchableStore("coles", error=TimeoutError())
    service = service_with(tmp_path, coles)
    search(service)
    search(service)
    assert coles.calls == 2


def test_cooldown_doubles_on_repeat_blocks_and_resets_after_success(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("pricescout.service.time.monotonic", lambda: clock[0])
    coles = SwitchableStore("coles", [lamingtons()], error=StoreBlockedError("blocked"))
    service = service_with(tmp_path, coles, block_cooldown=600, max_block_cooldown=1500)

    def blocked_for():
        return service._blocked_until["coles"] - clock[0]

    search(service)
    assert blocked_for() == 600
    clock[0] += 601
    search(service)
    assert blocked_for() == 1200
    clock[0] += 1201
    search(service)
    assert blocked_for() == 1500  # capped
    clock[0] += 1501
    coles.error = None
    assert search(service).stores[0].status == "ok"
    coles.error = StoreBlockedError("blocked")
    search(service)
    assert blocked_for() == 600  # a success resets the streak


def test_clear_cooldown_lets_the_next_search_try_again(tmp_path):
    coles = SwitchableStore("coles", [lamingtons()], error=StoreBlockedError("blocked"))
    service = service_with(tmp_path, coles)
    search(service)
    service.clear_cooldown({"coles"})
    search(service)
    assert coles.calls == 2


@pytest.mark.parametrize("source", ["cached", "live"])
def test_history_endpoint_source_for_last_seen_offers(tmp_path, source):
    service = service_with(tmp_path, SwitchableStore("coles", [lamingtons()]))
    search(service)
    assert [p.price for p in service.price_history("coles", "lam-1", DataSource(source))] == [5.50]


def test_last_seen_matching_understands_product_types(tmp_path):
    tissue = Offer(store="coles", store_product_id="tp", name="Quilton 3 Ply Toilet Tissue 18 Pack", size="18 pack", price=13.50)
    coles = SwitchableStore("coles", [tissue])
    service = service_with(tmp_path, coles)
    search(service, "toilet tissue")
    coles.error = StoreBlockedError("blocked")
    resp = search(service, "toilet paper")  # worded differently from the listing
    assert resp.stores[0].source == DataSource.CACHED
    assert [o.store_product_id for o in resp.offers] == ["tp"]
