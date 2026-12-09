"""Is this special real? Judge a listing's current price against its own price history.

History can be recorded several times a day (every live search) or weekly (sample data), so it is
first turned into a daily series: each observed price holds until the next one. "Usual price" is
the median day, so it reflects what the product cost most of the time, not how often it was
searched for.

Verdicts, checked in this order:
    no_real_saving  on special, but the price is what it usually costs anyway
    inflated_was    on special and cheaper than usual, but by less than the "was" price claims
    lowest          the lowest price in the history window
    genuine         on special and cheaper than usual by about what it claims
    above_usual     not on special, and more than 5% above its usual price
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from statistics import median

from .models import PriceInsight, PricePoint, Verdict

WINDOW_DAYS = 182  # about 26 weeks
MIN_DAYS = 14
MIN_POINTS = 3  # different days with an observation
CENT = 0.005


def daily_prices(points: list[PricePoint], until: datetime) -> list[tuple[float, bool]]:
    """(price, on_special) for each whole day from the first observation up to `until`."""
    points = sorted((p for p in points if p.observed_at < until), key=lambda p: p.observed_at)
    if not points:
        return []
    start: date = max(points[0].observed_at.date(), (until - timedelta(days=WINDOW_DAYS)).date())
    days: list[tuple[float, bool]] = []
    i = 0
    current = points[0]
    day = start
    while day < until.date():
        # the price in effect at the end of this day
        while i < len(points) and points[i].observed_at.date() <= day:
            current = points[i]
            i += 1
        days.append((current.price, current.on_special))
        day += timedelta(days=1)
    return days


def _money(n: float) -> str:
    return f"${n:.2f}"


def assess(
    price: float,
    was_price: float | None,
    on_special: bool,
    history: list[PricePoint],
    now: datetime,
    simulated: bool = False,
) -> PriceInsight | None:
    """A verdict on today's price, or None if there isn't enough history or nothing to say."""
    # Leave out today's own observation: the verdict compares today against the past.
    cutoff = now - timedelta(hours=1)
    past = [p for p in history if p.observed_at < cutoff]
    days = daily_prices(past, cutoff)
    # Count the days a price was seen, not the observations: searching three times in a
    # morning is one day's evidence, not three.
    days_seen = len({p.observed_at.date() for p in past})
    if days_seen < MIN_POINTS or len(days) < MIN_DAYS:
        return None

    all_prices = [p for p, _ in days]
    regular = [p for p, special in days if not special]
    usual = median(all_prices)
    usual_regular = median(regular) if len(regular) >= 7 else usual
    lowest = min(all_prices)
    weeks = max(2, round(len(days) / 7))

    def insight(verdict: Verdict, text: str, real_saving: float | None = None) -> PriceInsight:
        return PriceInsight(
            verdict=verdict, text=text, usual=round(usual, 2), lowest=round(lowest, 2), weeks=weeks,
            real_saving=None if real_saving is None else round(real_saving, 2), simulated=simulated,
        )

    if on_special:
        real_saving = usual_regular - price
        if price >= usual - CENT or real_saving < CENT:
            return insight("no_real_saving", f"Usually {_money(usual)}: not a real saving", 0.0)
        claimed = (was_price - price) if was_price else None
        if claimed is not None and was_price > usual_regular * 1.02 + CENT:  # type: ignore[operator]
            return insight(
                "inflated_was",
                f"Real saving {_money(real_saving)}, not {_money(claimed)}: usually {_money(usual_regular)}",
                real_saving,
            )
        if price <= lowest + CENT:
            return insight("lowest", f"Lowest in {weeks} weeks", real_saving)
        return insight("genuine", f"Genuine special: usually {_money(usual_regular)}", real_saving)

    if price <= lowest + CENT and price < usual - CENT:
        return insight("lowest", f"Lowest in {weeks} weeks")
    if price > usual * 1.05 + CENT:
        return insight("above_usual", f"Above its usual {_money(usual)}")
    return None
