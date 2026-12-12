"""When a saved special has ended (weekly cycles in Sydney time, daylight saving included)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from hypothesis import given
from hypothesis import strategies as st

from pricescout.models import Offer
from pricescout.specials import MAX_SPECIAL_DAYS, STORE_TIME, WEDNESDAY, special_ends, still_current
from pricescout.stores import ALL_STORES

UTC = timezone.utc


def sydney(*args) -> datetime:
    return datetime(*args, tzinfo=STORE_TIME)


def test_woolworths_and_coles_specials_change_on_wednesdays():
    assert ALL_STORES["woolworths"].specials_start == WEDNESDAY
    assert ALL_STORES["coles"].specials_start == WEDNESDAY
    assert all(ALL_STORES[k].specials_start is None for k in ("aldi", "costco", "amazon"))


def test_a_special_seen_on_wednesday_lasts_until_next_wednesday():
    assert special_ends(sydney(2026, 12, 9, 9, 0), WEDNESDAY) == sydney(2026, 12, 16, 0, 0)


def test_a_special_seen_late_on_tuesday_ends_at_midnight():
    assert special_ends(sydney(2026, 12, 15, 23, 30), WEDNESDAY) == sydney(2026, 12, 16, 0, 0)


def test_the_week_is_in_sydney_time_not_utc():
    # Tuesday 14:00 UTC is already 1am Wednesday in Sydney (daylight saving, +11): a new week.
    seen = datetime(2026, 12, 15, 14, 0, tzinfo=UTC)
    assert special_ends(seen, WEDNESDAY) == sydney(2026, 12, 23, 0, 0)


def test_daylight_saving_starting_mid_week():
    # Seen Thursday 1 October (+10); clocks go forward on Sunday 4 October; ends Wednesday at +11.
    end = special_ends(sydney(2026, 10, 1, 12, 0), WEDNESDAY)
    assert end == sydney(2026, 10, 7, 0, 0)
    assert end == datetime(2026, 10, 6, 13, 0, tzinfo=UTC)


def test_stores_without_a_weekly_cycle_are_trusted_for_a_week():
    seen = datetime(2026, 12, 10, 3, 0, tzinfo=UTC)
    assert special_ends(seen, None) == seen + timedelta(days=MAX_SPECIAL_DAYS)


@given(st.datetimes(datetime(2024, 1, 1), datetime(2031, 1, 1), timezones=st.just(UTC)))
def test_a_weekly_special_ends_at_the_next_wednesday_midnight_within_a_week(seen):
    end = special_ends(seen, WEDNESDAY)
    local = end.astimezone(STORE_TIME)
    assert seen < end <= seen + timedelta(days=7)
    assert (local.weekday(), local.hour, local.minute) == (WEDNESDAY, 0, 0)
    assert end.utcoffset() == timedelta(0)


def offer(on_special: bool, seen: datetime) -> Offer:
    return Offer(store="coles", store_product_id="1", name="Tim Tam 200g", price=3.0,
                 was_price=6.0 if on_special else None, on_special=on_special, fetched_at=seen)


def test_only_specials_expire():
    seen = sydney(2026, 12, 9, 9, 0)
    after = sydney(2026, 12, 16, 0, 1)
    assert still_current(offer(True, seen), sydney(2026, 12, 15, 23, 59), WEDNESDAY)
    assert not still_current(offer(True, seen), after, WEDNESDAY)
    assert still_current(offer(False, seen), after, WEDNESDAY)  # a shelf price doesn't end on Wednesday
