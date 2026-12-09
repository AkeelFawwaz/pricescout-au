import asyncio

import httpx
import pytest

from pricescout.history import PriceHistory
from pricescout.models import DataSource, Offer
from pricescout.sample import SampleCatalog
from pricescout.service import PriceService, describe_error
from pricescout.stores import StoreAdapter, StoreBlockedError, StorePageFormatError
from pricescout.units import parse_quantity, unit_price_for


class FakeStore(StoreAdapter):
    homepage = "https://example.invalid/"

    def __init__(self, key, offers=None, error=None):
        super().__init__(min_interval=0)
        self.key, self.name = key, key.title()
        self._offers, self._error, self.calls = offers or [], error, 0

    async def search(self, query, limit=10):
        self.calls += 1
        if self._error:
            raise self._error
        return self._offers[:limit]


def milk(store, price, size="2L", brand="Generic"):
    return Offer(store=store, store_product_id=f"{store}-milk-{size}", name=f"{brand} Full Cream Milk {size}",
                 brand=brand, size=size, price=price, unit_price=unit_price_for(price, parse_quantity(size)))


def make_service(tmp_path, adapters):
    return PriceService({a.key: a for a in adapters}, SampleCatalog(), PriceHistory(tmp_path / "h.sqlite3"))


def test_best_value_uses_unit_price(tmp_path):
    a = FakeStore("woolworths", [milk("woolworths", 3.40, "2L")])
    b = FakeStore("coles", [milk("coles", 4.95, "3L")])
    resp = asyncio.run(make_service(tmp_path, [a, b]).search("full cream milk", mode="live"))
    assert resp.best_value.store == "coles"       # $1.65/L beats $1.70/L
    assert resp.cheapest.store == "woolworths"   # but the 2L is cheaper on the shelf
    assert resp.compare_per == "1L"
    assert [o.store for o in resp.store_best] == ["coles", "woolworths"]


def named(store, name, price, size, brand):
    return Offer(store=store, store_product_id=f"{store}-{name}", name=name, brand=brand, size=size,
                 price=price, unit_price=unit_price_for(price, parse_quantity(size)))


def test_partial_matches_dropped_when_full_matches_exist(tmp_path):
    ww = FakeStore("woolworths", [named("woolworths", "Moccona Classic Coffee 200g", 14.0, "200g", "Moccona")])
    aldi = FakeStore("aldi", [named("aldi", "Alcafe Aroma Instant Coffee 200g", 6.29, "200g", "Alcafe")])
    resp = asyncio.run(make_service(tmp_path, [ww, aldi]).search("moccona coffee 200g", mode="live"))
    assert [o.store for o in resp.offers] == ["woolworths"]
    assert resp.best_value.store == "woolworths"


def test_cheapest_ignores_listings_in_other_units(tmp_path):
    aldi = FakeStore("aldi", [
        named("aldi", "Olive Tree Olive Oil 1L", 8.79, "1L", "Olive Tree"),
        named("aldi", "Olive Tree Olive Oil 500ml", 5.49, "500ml", "Olive Tree"),
        named("aldi", "Ocean Rise Salmon in Olive Oil 95g", 1.59, "95g", "Ocean Rise"),
    ])
    resp = asyncio.run(make_service(tmp_path, [aldi]).search("olive oil", mode="live"))
    assert resp.compare_per == "1L"
    assert resp.cheapest.name == "Olive Tree Olive Oil 500ml"


def test_auto_mode_falls_back_to_sample_when_blocked(tmp_path):
    blocked = FakeStore("coles", error=StoreBlockedError("Coles refused the request (HTTP 403)"))
    ok = FakeStore("woolworths", [milk("woolworths", 3.40)])
    resp = asyncio.run(make_service(tmp_path, [blocked, ok]).search("full cream milk", mode="auto"))
    status = {s.store: s for s in resp.stores}
    assert status["coles"].status == "fallback" and "403" in status["coles"].error
    assert status["woolworths"].status == "ok"
    coles = [o for o in resp.offers if o.store == "coles"]
    assert coles and all(o.source == DataSource.SAMPLE for o in coles)


def test_live_mode_reports_error(tmp_path):
    blocked = FakeStore("coles", error=StoreBlockedError("nope"))
    resp = asyncio.run(make_service(tmp_path, [blocked]).search("milk", mode="live"))
    assert resp.stores[0].status == "error" and resp.offers == []


def test_results_are_cached(tmp_path):
    store = FakeStore("woolworths", [milk("woolworths", 3.40)])
    service = make_service(tmp_path, [store])
    asyncio.run(service.search("full cream milk", mode="live"))
    asyncio.run(service.search("Full Cream  Milk", mode="live"))
    assert store.calls == 1


def test_live_prices_are_recorded(tmp_path):
    service = make_service(tmp_path, [FakeStore("woolworths", [milk("woolworths", 3.40)])])
    asyncio.run(service.search("full cream milk", mode="live"))
    history = service.price_history("woolworths", "woolworths-milk-2L", DataSource.LIVE)
    assert [p.price for p in history] == [3.40]


def test_sample_barcode_search_flags_exact_matches(tmp_path):
    stores = [FakeStore(k) for k in ("woolworths", "coles", "aldi", "amazon")]
    resp = asyncio.run(make_service(tmp_path, stores).search_barcode("2000000000062", mode="sample"))
    exact = {o.store for o in resp.offers if o.matched_by == "barcode"}
    assert exact == {"woolworths", "coles"}
    assert any(g.cheapest_store == "woolworths" for g in resp.groups)  # Moccona on special at Woolworths


def test_live_barcode_search_uses_open_food_facts(tmp_path, monkeypatch):
    from pricescout import service as service_module
    from pricescout.barcode import BarcodeProduct

    async def found(code):
        return BarcodeProduct(code=code, name="Full Cream Milk", brand="Generic", quantity="2L")

    monkeypatch.setattr(service_module, "lookup_barcode", found)
    listed = milk("woolworths", 3.40).model_copy(update={"barcode": "09300000000011"})
    resp = asyncio.run(make_service(tmp_path, [FakeStore("woolworths", [listed])]).search_barcode("9300000000011", mode="live"))
    assert resp.barcode_product == "Generic Full Cream Milk 2L"
    assert [(o.store, o.matched_by) for o in resp.offers] == [("woolworths", "barcode")]


def test_live_specials_are_judged_against_recorded_history(tmp_path):
    from datetime import datetime, timedelta, timezone

    service = make_service(tmp_path, [])
    now = datetime.now(timezone.utc)
    # Recorded by earlier live searches: $5.00 most weeks, briefly $6.50.
    for weeks_ago, price in [(8, 5.0), (7, 5.0), (6, 6.5), (5, 5.0), (4, 5.0), (3, 5.0), (2, 5.0), (1, 5.0)]:
        service.history.record([milk("coles", price).model_copy(update={"fetched_at": now - timedelta(weeks=weeks_ago)})])

    special = milk("coles", 5.0).model_copy(update={"was_price": 6.5, "on_special": True})
    service.adapters["coles"] = FakeStore("coles", [special])
    resp = asyncio.run(service.search("full cream milk", mode="live"))
    insight = resp.offers[0].insight
    assert insight.verdict == "no_real_saving" and not insight.simulated
    assert insight.usual == 5.0


def test_sample_specials_use_simulated_history(tmp_path):
    stores = [FakeStore(k) for k in ("woolworths", "coles", "aldi", "costco", "amazon")]
    resp = asyncio.run(make_service(tmp_path, stores).search("moccona coffee", mode="sample"))
    on_special = [o for o in resp.offers if o.on_special]
    assert on_special and all(o.insight and o.insight.simulated for o in on_special)
    assert all(o.insight.verdict in {"genuine", "lowest"} for o in on_special)  # sample data invents no fake specials


_REQUEST = httpx.Request("GET", "https://store.invalid/")


@pytest.mark.parametrize("error, text", [
    (StoreBlockedError("Coles refused the request (HTTP 403)"), "Coles refused the request (HTTP 403)"),
    (asyncio.TimeoutError(), "timed out"),
    (httpx.ReadTimeout("slow", request=_REQUEST), "timed out"),
    (httpx.HTTPStatusError("boom", request=_REQUEST, response=httpx.Response(500, request=_REQUEST)), "HTTP 500"),
    (httpx.ConnectError("refused", request=_REQUEST), "network error (ConnectError)"),
    (StorePageFormatError("Aldi page had no product tiles"), "page format changed: Aldi page had no product tiles"),
    (KeyError("price"), "could not read results (KeyError)"),
])
def test_store_failures_are_described_in_plain_words(error, text):
    assert describe_error(error) == text


def test_a_failing_store_reports_why(tmp_path):
    service = make_service(tmp_path, [FakeStore("aldi", error=httpx.ConnectError("refused", request=_REQUEST))])
    status = asyncio.run(service.search("milk", mode="live")).stores[0]
    assert (status.status, status.error) == ("error", "network error (ConnectError)")
