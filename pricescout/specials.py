"""When a special has ended, so a price saved last week isn't shown as this week's special.

Woolworths and Coles change their specials once a week, overnight into Wednesday. A special seen
at one of them lasts until the next change and no longer. Stores without a weekly cycle (or
whose cycle isn't known) are trusted for at most a week.

The change is taken to happen at midnight Sydney time. Stores in other states change at their
own midnight, a few hours either way, which only matters for a search in those few hours.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .models import Offer

WEDNESDAY = 2  # datetime.weekday()
STORE_TIME = ZoneInfo("Australia/Sydney")
MAX_SPECIAL_DAYS = 7


def special_ends(seen_at: datetime, week_starts: int | None) -> datetime:
    """The latest time a special seen at `seen_at` can still be on, in UTC.

    `week_starts` is the weekday the store's specials change (Monday is 0), or None if the store
    has no known weekly cycle.
    """
    if week_starts is None:
        return (seen_at + timedelta(days=MAX_SPECIAL_DAYS)).astimezone(timezone.utc)
    local = seen_at.astimezone(STORE_TIME)
    days = (week_starts - local.weekday()) % 7 or 7  # seen on change day: lasts until the next one
    change = datetime.combine(local.date() + timedelta(days=days), time(0), tzinfo=STORE_TIME)
    return change.astimezone(timezone.utc)


def still_current(offer: Offer, now: datetime, week_starts: int | None) -> bool:
    """False for a saved listing whose special has certainly ended (its price is no longer known)."""
    return not offer.on_special or now < special_ends(offer.fetched_at, week_starts)
