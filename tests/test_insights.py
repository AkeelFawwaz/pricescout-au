"""Real-special detection: verdicts from a listing's own price history."""

from datetime import datetime, timedelta, timezone

import pytest

from pricescout.insights import assess, daily_prices
from pricescout.models import PricePoint

NOW = datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc)


def weekly(*prices, special_weeks=()):
    """One observation per week, oldest first, ending a week before NOW."""
    n = len(prices)
    return [
        PricePoint(observed_at=NOW - timedelta(weeks=n - i), price=p, on_special=i in special_weeks)
        for i, p in enumerate(prices)
    ]


def test_too_little_history_gives_no_verdict():
    assert assess(5.0, 6.0, True, [], NOW) is None
    assert assess(5.0, 6.0, True, weekly(6.0, 6.0), NOW) is None  # only two points
    recent = [PricePoint(observed_at=NOW - timedelta(days=d), price=6.0) for d in (5, 4, 3)]
    assert assess(5.0, 6.0, True, recent, NOW) is None  # three points, but under two weeks


def test_searching_again_the_same_day_isnt_more_history():
    """Two searches on one morning are one day's evidence: three observations, two days seen."""
    history = [
        PricePoint(observed_at=NOW - timedelta(days=30), price=6.0),
        PricePoint(observed_at=NOW - timedelta(days=1, hours=3), price=6.0),
        PricePoint(observed_at=NOW - timedelta(days=1, hours=2), price=6.0),
    ]
    assert assess(4.0, 6.0, True, history, NOW) is None
    third_day = PricePoint(observed_at=NOW - timedelta(days=15), price=6.0)
    assert assess(4.0, 6.0, True, history + [third_day], NOW).verdict == "lowest"


def test_todays_own_observation_is_left_out():
    history = weekly(4.0, 4.0, 4.0, 4.0) + [PricePoint(observed_at=NOW, price=3.0, on_special=True)]
    insight = assess(3.0, 4.0, True, history, NOW)
    assert insight.usual == 4.0 and insight.lowest == 4.0


def test_genuine_special():
    # Cheaper than usual, but it has been cheaper still ($4.00) before, so not "lowest".
    insight = assess(4.50, 6.00, True, weekly(6.0, 6.0, 6.0, 4.0, 6.0, 6.0, special_weeks={3}), NOW)
    assert insight.verdict == "genuine"
    assert insight.real_saving == pytest.approx(1.50)
    assert insight.text == "Genuine special: usually $6.00"


def test_special_at_its_lowest_price():
    insight = assess(3.00, 6.00, True, weekly(6.0, 6.0, 4.0, 6.0, 6.0, special_weeks={2}), NOW)
    assert insight.verdict == "lowest"
    assert insight.text == "Lowest in 5 weeks"


def test_special_that_is_the_usual_price_is_not_a_real_saving():
    # "Was $6.50, now $5.00", but it has been $5.00 most weeks.
    history = weekly(5.0, 5.0, 6.5, 5.0, 5.0, 5.0, 5.0, 5.0)
    insight = assess(5.00, 6.50, True, history, NOW)
    assert insight.verdict == "no_real_saving"
    assert insight.real_saving == 0
    assert insight.text == "Usually $5.00: not a real saving"


def test_always_on_special_is_not_a_real_saving():
    # On "special" at $3.50 nearly every week: the special price is the real price.
    history = weekly(3.5, 3.5, 3.5, 5.0, 3.5, 3.5, 3.5, 3.5, special_weeks={0, 1, 2, 4, 5, 6, 7})
    assert assess(3.50, 5.00, True, history, NOW).verdict == "no_real_saving"


def test_was_price_raised_before_the_special():
    # Usually $4.00, raised to $5.00 for a week, then "was $5.00, now $3.50".
    history = weekly(4.0, 4.0, 4.0, 4.0, 4.0, 4.0, 3.2, 4.0, 5.0, special_weeks={6})
    insight = assess(3.50, 5.00, True, history, NOW)
    assert insight.verdict == "inflated_was"
    assert insight.real_saving == pytest.approx(0.50)
    assert insight.text == "Real saving $0.50, not $1.50: usually $4.00"


@pytest.mark.parametrize("was, verdict", [
    (4.04, "genuine"),  # 1% over the usual $4.00: rounding, not inflation
    (4.20, "inflated_was"),  # 5% over: the "was" price claims more than the real saving
])
def test_how_far_over_the_usual_price_a_was_price_can_be(was, verdict):
    history = weekly(4.0, 4.0, 4.0, 3.0, 4.0, 4.0, 4.0, 4.0, special_weeks={3})
    assert assess(3.50, was, True, history, NOW).verdict == verdict


def test_regular_price_at_its_lowest():
    insight = assess(3.80, None, False, weekly(4.2, 4.2, 4.0, 4.2, 4.2), NOW)
    assert insight.verdict == "lowest"


def test_regular_price_above_usual():
    insight = assess(5.00, None, False, weekly(4.0, 4.0, 4.0, 4.2, 4.0), NOW)
    assert insight.verdict == "above_usual"
    assert insight.text == "Above its usual $4.00"


def test_usual_price_needs_no_badge():
    assert assess(4.00, None, False, weekly(4.0, 4.0, 3.5, 4.0, 4.0), NOW) is None
    assert assess(4.10, None, False, weekly(4.0, 4.0, 4.0, 4.0), NOW) is None  # within 5%


def test_daily_series_is_not_skewed_by_how_often_a_price_was_seen():
    # Searched ten times on one $3 day, but the product was $5 for the rest of the fortnight.
    busy_day = [PricePoint(observed_at=NOW - timedelta(days=13, hours=h), price=3.0) for h in range(10)]
    history = busy_day + [PricePoint(observed_at=NOW - timedelta(days=12), price=5.0)]
    days = daily_prices(history, NOW)
    assert len(days) == 13  # whole days before today
    assert [p for p, _ in days].count(3.0) == 1


def test_history_window_is_about_six_months():
    history = weekly(*([2.0] * 30 + [4.0] * 26))  # cheap a year ago, $4 for the last 26 weeks
    insight = assess(4.0, None, False, history, NOW)
    assert insight is None  # $4 is the usual price within the window
    assert len(daily_prices(history, NOW)) <= 183


def test_simulated_flag_is_carried():
    insight = assess(4.50, 6.00, True, weekly(6.0, 6.0, 6.0, 5.0, 6.0, 6.0, special_weeks={3}), NOW, simulated=True)
    assert insight.simulated
