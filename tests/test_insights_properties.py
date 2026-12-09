"""Property-based tests for "is this special real?" verdicts.

Random price histories (regular prices, specials, gaps, bursts of repeat observations) check
that every verdict is consistent with the numbers it reports, whatever the history looks like.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from hypothesis import assume, given
from hypothesis import strategies as st

from pricescout.insights import MIN_DAYS, MIN_POINTS, WINDOW_DAYS, assess, daily_prices
from pricescout.models import PricePoint

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
CENT = 0.005

prices = st.integers(100, 2000).map(lambda c: c / 100)


@st.composite
def histories(draw, min_size=0):
    """Observations over up to 40 weeks, at random minutes (never two at once), oldest first."""
    regular = draw(prices)
    n = draw(st.integers(min_size, 40))
    ages = sorted(draw(st.lists(st.integers(60, 40 * 7 * 24 * 60), min_size=n, max_size=n, unique=True)), reverse=True)
    points = []
    for minutes_ago in ages:
        on_special = draw(st.booleans())
        price = round(regular * draw(st.sampled_from([0.5, 0.7, 0.8, 0.9])), 2) if on_special else regular
        points.append(PricePoint(observed_at=NOW - timedelta(minutes=minutes_ago), price=price, on_special=on_special))
    return points


def _span_days(history: list[PricePoint]) -> int:
    return len(daily_prices(history, NOW - timedelta(hours=1)))


def _days_seen(history: list[PricePoint]) -> int:
    return len({p.observed_at.date() for p in history if p.observed_at < NOW - timedelta(hours=1)})


@given(histories(), prices, st.booleans(), st.one_of(st.none(), prices))
def test_no_verdict_without_enough_history(history, price, on_special, was):
    result = assess(price, was, on_special, history, NOW)
    if _days_seen(history) < MIN_POINTS or _span_days(history) < MIN_DAYS:
        assert result is None


@given(histories(min_size=MIN_POINTS), prices, st.one_of(st.none(), prices))
def test_a_special_always_gets_a_special_verdict(history, price, was):
    assume(_days_seen(history) >= MIN_POINTS and _span_days(history) >= MIN_DAYS)
    result = assess(price, was, True, history, NOW)
    assert result is not None
    assert result.verdict in {"no_real_saving", "inflated_was", "lowest", "genuine"}


@given(histories(min_size=MIN_POINTS), prices)
def test_a_regular_price_is_never_called_a_saving(history, price):
    result = assess(price, None, False, history, NOW)
    assert result is None or result.verdict in {"lowest", "above_usual"}


@given(histories(min_size=MIN_POINTS), prices, st.booleans(), st.one_of(st.none(), prices), st.booleans())
def test_every_verdict_agrees_with_its_numbers(history, price, on_special, was, simulated):
    result = assess(price, was, on_special, history, NOW, simulated=simulated)
    assume(result is not None)
    seen = [p.price for p in history]
    assert result.simulated is simulated
    assert 2 <= result.weeks <= round(WINDOW_DAYS / 7)
    # usual and lowest are prices that were actually seen, and lowest is never above usual
    assert min(seen) - CENT <= result.lowest <= result.usual + CENT <= max(seen) + 2 * CENT
    if result.verdict == "lowest":
        assert price <= result.lowest + CENT
    if result.verdict == "above_usual":
        assert price > result.usual * 1.05
    if result.verdict == "inflated_was":
        assert was is not None and result.real_saving is not None
        assert 0 < result.real_saving < was - price
    if result.verdict in {"genuine", "inflated_was"}:
        assert price < result.usual
        assert result.real_saving > 0
    if result.verdict == "no_real_saving":
        assert result.real_saving == 0


@given(histories(min_size=MIN_POINTS), prices, st.booleans(), st.one_of(st.none(), prices), st.data())
def test_searching_more_often_doesnt_change_the_verdict(history, price, on_special, was, data):
    """The usual price is what it cost on most days, not what it cost when searched most."""
    repeats = []
    for p in history:
        for _ in range(data.draw(st.integers(0, 5))):
            later = p.observed_at.replace(second=data.draw(st.integers(1, 59)))  # same minute, same day
            repeats.append(PricePoint(observed_at=later, price=p.price, on_special=p.on_special))
    assert assess(price, was, on_special, history + repeats, NOW) == assess(price, was, on_special, history, NOW)


@given(histories(min_size=1))
def test_daily_series_covers_each_day_with_an_observed_price(history):
    until = NOW - timedelta(hours=1)
    days = daily_prices(history, until)
    first = min(p.observed_at for p in history).date()
    start = max(first, (until - timedelta(days=WINDOW_DAYS)).date())
    assert len(days) == max(0, (until.date() - start).days)
    observed = {(p.price, p.on_special) for p in history}
    assert all(day in observed for day in days)


@given(histories(min_size=MIN_POINTS), prices, st.booleans(), st.one_of(st.none(), prices))
def test_the_order_observations_arrive_in_doesnt_matter(history, price, on_special, was):
    assert assess(price, was, on_special, list(reversed(history)), NOW) == assess(price, was, on_special, history, NOW)
