"""Price history storage: what gets recorded, and reading it back in order."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from pricescout.history import PriceHistory
from pricescout.models import DataSource, Offer

T0 = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)


def offer(price: float, at: datetime, source: DataSource = DataSource.LIVE, pid: str = "1") -> Offer:
    return Offer(store="coles", store_product_id=pid, name="Milk 2L", price=price, source=source, fetched_at=at)


def test_only_live_prices_are_recorded(tmp_path):
    history = PriceHistory(tmp_path / "h.sqlite3")
    saved = history.record([offer(3.0, T0, DataSource.SAMPLE), offer(3.1, T0, DataSource.CACHED), offer(3.2, T0)])
    assert saved == 1
    assert [p.price for p in history.get("coles", "1")] == [3.2]


def test_an_unchanged_price_seen_again_soon_is_not_recorded_twice(tmp_path):
    history = PriceHistory(tmp_path / "h.sqlite3", min_gap=timedelta(hours=6))
    assert history.record([offer(3.0, T0)]) == 1
    assert history.record([offer(3.0, T0 + timedelta(hours=1))]) == 0  # same price, too soon
    assert history.record([offer(2.5, T0 + timedelta(hours=2))]) == 1  # price changed: always recorded
    assert history.record([offer(2.5, T0 + timedelta(hours=9))]) == 1  # same price, but a while later
    assert [p.price for p in history.get("coles", "1")] == [3.0, 2.5, 2.5]


def test_reopening_a_database_keeps_its_history(tmp_path):
    path = tmp_path / "h.sqlite3"
    first = PriceHistory(path)
    first.record([offer(3.0, T0)])
    first.close()
    again = PriceHistory(path)
    assert [p.price for p in again.get("coles", "1")] == [3.0]
    assert [o.price for o in again.last_seen("coles", T0 - timedelta(days=1))] == [3.0]


def test_history_is_kept_per_product(tmp_path):
    history = PriceHistory(tmp_path / "h.sqlite3")
    history.record([offer(3.0, T0, pid="1"), offer(9.0, T0, pid="2")])
    assert [p.price for p in history.get("coles", "2")] == [9.0]
    assert history.get("coles", "3") == []
    assert history.get("aldi", "1") == []


zones = st.sampled_from([timezone.utc, timezone(timedelta(hours=10)), timezone(timedelta(hours=11)),
                         timezone(timedelta(hours=-5)), timezone(timedelta(hours=5, minutes=30))])


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=50)
@given(st.lists(st.tuples(st.integers(0, 60 * 24 * 30), zones), min_size=1, max_size=12, unique_by=lambda r: r[0]))
def test_history_reads_back_oldest_first_whatever_time_zone_it_was_recorded_in(tmp_path_factory, rows):
    history = PriceHistory(tmp_path_factory.mktemp("h") / "h.sqlite3")
    for i, (minutes, zone) in enumerate(rows):
        # a different price each time, so nothing is skipped as a repeat
        history.record([offer(1.0 + i / 100, (T0 + timedelta(minutes=minutes)).astimezone(zone))])
    points = history.get("coles", "1")
    times = [p.observed_at for p in points]
    assert len(points) == len(rows)
    assert times == sorted(times)
    assert all(t.utcoffset() == timedelta(0) for t in times)
    history.close()
