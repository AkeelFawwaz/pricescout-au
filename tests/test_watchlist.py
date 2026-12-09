import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from pricescout import track
from pricescout.history import PriceHistory
from pricescout.models import DataSource, Offer, SearchResponse, StoreStatus
from pricescout.sample import SampleCatalog
from pricescout.service import PriceService
from pricescout.stores import StoreAdapter, StoreBlockedError
from pricescout.track import run_watchlist
from pricescout.units import parse_quantity, unit_price_for
from pricescout.watchlist import MAX_WATCHES, Watchlist, WatchlistFullError


# ---- storage -------------------------------------------------------------

@pytest.fixture()
def watchlist(tmp_path):
    wl = Watchlist(tmp_path / "w.sqlite3")
    yield wl
    wl.close()


def test_add_is_idempotent_for_the_same_search(watchlist):
    a = watchlist.add("Full Cream Milk 2L")
    b = watchlist.add("  full cream   milk 2l ")
    c = watchlist.add("full cream milk 2L", stores=["coles", "aldi"])
    d = watchlist.add("full cream milk 2L", stores=["aldi", "coles"])
    assert a.id == b.id
    assert c.id == d.id != a.id
    assert c.stores == ["coles", "aldi"]
    assert [w.id for w in watchlist.list()] == [a.id, c.id]


def test_remove(watchlist):
    w = watchlist.add("milk")
    assert watchlist.remove(w.id) is True
    assert watchlist.remove(w.id) is False
    assert watchlist.get(w.id) is None


def test_watchlist_has_a_limit(watchlist):
    for i in range(MAX_WATCHES):
        watchlist.add(f"item {i}")
    with pytest.raises(WatchlistFullError):
        watchlist.add("one too many")


def response(store, unit_price, per="1L", failed=()):
    offer = Offer(store=store, store_product_id="1", name="Milk 2L", price=unit_price * 2,
                  unit_price={"price": unit_price, "per": per, "dimension": "volume"})
    statuses = [StoreStatus(store=store, name=store, status="ok", source=DataSource.LIVE, count=1)]
    statuses += [StoreStatus(store=s, name=s, status="error", error="blocked") for s in failed]
    return SearchResponse(query="milk", mode="live", stores=statuses, offers=[offer], best_value=offer, compare_per=per)


def test_record_and_change_since_previous(watchlist):
    w = watchlist.add("milk")
    day1 = datetime(2026, 12, 1, 7, tzinfo=timezone.utc)
    watchlist.record(w.id, response("coles", 1.70), day1)
    assert watchlist.get(w.id).change is None  # nothing to compare yet
    watchlist.record(w.id, response("aldi", 1.65, failed=["amazon"]), day1 + timedelta(days=1))

    w = watchlist.get(w.id)
    assert w.latest.best_store == "aldi" and w.previous.best_store == "coles"
    assert w.latest.stores_failed == ["amazon"]
    assert w.change == pytest.approx(-0.05)
    assert [r.unit_price for r in watchlist.history(w.id)] == [1.70, 1.65]


def test_checks_are_ordered_by_time_whatever_their_time_zone(watchlist):
    """Times are stored as text, so they must all be stored in UTC to sort correctly."""
    w = watchlist.add("milk")
    sydney = timezone(timedelta(hours=11))
    first = datetime(2026, 12, 2, 9, 0, tzinfo=sydney)  # 22:00 UTC the day before
    watchlist.record(w.id, response("coles", 1.70), first)
    watchlist.record(w.id, response("aldi", 1.65), datetime(2026, 12, 1, 23, 0, tzinfo=timezone.utc))
    assert [r.best_store for r in watchlist.history(w.id)] == ["coles", "aldi"]
    assert watchlist.get(w.id).latest.best_store == "aldi"
    assert watchlist.get(w.id).latest.checked_at.utcoffset() == timedelta(0)


def test_no_change_reported_across_different_units(watchlist):
    w = watchlist.add("milk")
    watchlist.record(w.id, response("coles", 1.70, per="1L"))
    watchlist.record(w.id, response("coles", 0.30, per="100g"))
    assert watchlist.get(w.id).change is None


# ---- daily tracker -------------------------------------------------------

class FlakyStore(StoreAdapter):
    """Fake store that can refuse the first N requests."""

    homepage = "https://example.invalid/"

    def __init__(self, key, price, block_times=0, size="2L"):
        super().__init__(min_interval=0)
        self.key, self.name = key, key.title()
        self.price, self.block_times, self.size, self.calls = price, block_times, size, 0

    async def search(self, query, limit=10):
        self.calls += 1
        if self.calls <= self.block_times:
            raise StoreBlockedError(f"{self.name} refused the request (HTTP 403)")
        return [Offer(store=self.key, store_product_id=f"{self.key}-milk", name=f"{self.name} Full Cream Milk",
                      brand=self.name, size=self.size, price=self.price,
                      unit_price=unit_price_for(self.price, parse_quantity(self.size)))]


def make_service(tmp_path, *stores):
    return PriceService({s.key: s for s in stores}, SampleCatalog(), PriceHistory(tmp_path / "h.sqlite3"), cache_ttl=0)


async def no_sleep(seconds):
    no_sleep.waited.append(seconds)


no_sleep.waited = []


def run(service, watchlist, **kw):
    no_sleep.waited = []
    return asyncio.run(run_watchlist(service, watchlist, sleep=no_sleep, **kw))


def test_tracker_records_best_value_and_price_history(tmp_path, watchlist):
    service = make_service(tmp_path, FlakyStore("woolworths", 3.40), FlakyStore("aldi", 4.95, size="3L"))
    w = watchlist.add("full cream milk")
    summary = run(service, watchlist)

    assert summary.ok and summary.checked == 1 and summary.stores_ok == 2
    latest = watchlist.get(w.id).latest
    assert (latest.best_store, latest.unit_price, latest.per) == ("aldi", 1.65, "1L")
    assert "best Aldi $1.65/1L ($4.95)" in summary.lines[0]
    assert service.history.get("aldi", "aldi-milk")[0].price == 4.95  # live prices recorded
    assert no_sleep.waited == []  # nothing failed, so no retry


def test_tracker_retries_only_the_blocked_store(tmp_path, watchlist):
    ww, coles = FlakyStore("woolworths", 3.40), FlakyStore("coles", 3.00, block_times=1)
    service = make_service(tmp_path, ww, coles)
    w = watchlist.add("full cream milk")
    summary = run(service, watchlist, retries=2, retry_delay=600)

    assert no_sleep.waited == [600]  # one retry was enough
    assert (ww.calls, coles.calls) == (1, 2)
    latest = watchlist.get(w.id).latest
    assert latest.stores_failed == [] and sorted(latest.stores_ok) == ["coles", "woolworths"]
    assert latest.best_store == "coles"  # the retried store's prices are compared too
    assert summary.stores_failed == 0


def test_tracker_retries_only_the_searches_that_failed(tmp_path, watchlist):
    ww, coles = FlakyStore("woolworths", 3.40), FlakyStore("coles", 3.00, block_times=1)
    service = make_service(tmp_path, ww, coles)
    watchlist.add("full cream milk", stores=["woolworths"])
    watchlist.add("full cream milk", stores=["coles"])
    summary = run(service, watchlist, retries=1, retry_delay=60)
    assert (ww.calls, coles.calls) == (1, 2)  # the Woolworths-only search wasn't checked again
    assert summary.ok and summary.stores_failed == 0


def test_tracker_reports_stores_that_stay_blocked(tmp_path, watchlist):
    service = make_service(tmp_path, FlakyStore("woolworths", 3.40), FlakyStore("coles", 3.00, block_times=99))
    w = watchlist.add("full cream milk")
    summary = run(service, watchlist, retries=2, retry_delay=1)

    assert no_sleep.waited == [1, 1]
    assert watchlist.get(w.id).latest.stores_failed == ["coles"]
    assert summary.ok  # Woolworths still worked
    assert summary.lines[0].endswith("failed: Coles")


def test_tracker_fails_when_every_store_fails(tmp_path, watchlist):
    service = make_service(tmp_path, FlakyStore("coles", 3.00, block_times=99))
    watchlist.add("full cream milk")
    summary = run(service, watchlist, retries=0)
    assert not summary.ok
    assert "no comparable prices found" in summary.lines[0]


def test_tracker_describes_price_moves(tmp_path, watchlist):
    store = FlakyStore("woolworths", 3.40)
    service = make_service(tmp_path, store)
    watchlist.add("full cream milk")
    run(service, watchlist)
    store.price = 3.00
    summary = run(service, watchlist)
    assert ", down $0.20 since" in summary.lines[0]
    summary = run(service, watchlist)
    assert ", unchanged" in summary.lines[0]


def test_tracker_only_checks_selected_ids(tmp_path, watchlist):
    service = make_service(tmp_path, FlakyStore("woolworths", 3.40))
    a, b = watchlist.add("milk"), watchlist.add("full cream milk")
    run(service, watchlist, only=[b.id])
    assert watchlist.get(a.id).latest is None and watchlist.get(b.id).latest is not None


def test_tracker_with_nothing_tracked(tmp_path, watchlist):
    summary = run(make_service(tmp_path), watchlist)
    assert summary.ok and summary.checked == 0 and "Nothing is being tracked" in summary.lines[0]


def test_barcode_watch(tmp_path, watchlist, monkeypatch):
    async def offline_lookup(code):
        return None  # falls back to the sample catalogue's name for the barcode

    monkeypatch.setattr("pricescout.service.lookup_barcode", offline_lookup)
    service = make_service(tmp_path, FlakyStore("woolworths", 13.0, size="200g"))
    service.adapters["woolworths"].search = _moccona_search
    w = watchlist.add("2000000000062", kind="barcode")
    run(service, watchlist)
    assert watchlist.get(w.id).latest.best_price == 13.0


async def _moccona_search(query, limit=10):
    return [Offer(store="woolworths", store_product_id="m1", name="Moccona Classic Medium Roast Freeze Dried Instant Coffee 200g",
                  brand="Moccona", size="200g", price=13.0, unit_price=unit_price_for(13.0, parse_quantity("200g")))]


def test_cli_with_empty_watchlist(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PRICESCOUT_DB", str(tmp_path / "cli.sqlite3"))
    monkeypatch.setenv("PRICESCOUT_STORES", "woolworths")
    assert track.main(["--retries", "0"]) == 0
    out = capsys.readouterr().out
    assert "Nothing is being tracked" in out and "Checked 0 search(es)" in out
