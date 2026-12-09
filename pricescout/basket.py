"""Price a whole shopping list at every store, and find the cheapest one- and two-store shop.

Pack sizes differ between stores (Costco sells 30 cans where Woolworths sells 24), so each item is
priced for one *compare size* at every store: the size written in the item ("milk 2L"), or else
the most common pack size among the results. A store's cost for the item is its best unit price
scaled to that size, so every column of the basket buys the same amount.
"""

from __future__ import annotations

from collections import Counter
from itertools import combinations

from .models import (
    BasketItem,
    BasketLine,
    BasketResponse,
    BasketSplit,
    BasketStoreTotal,
    Mode,
    Offer,
    SearchResponse,
    StoreStatus,
)
from .units import STANDARD_UNITS, Quantity, format_quantity, parse_quantity

MAX_ITEMS = 15
_STATUS_ORDER = {"ok": 0, "fallback": 1, "error": 2}


def offer_quantity(offer: Offer) -> Quantity | None:
    """The pack size of a listing, from its size field, its name, or failing that its unit price."""
    up = offer.unit_price
    for text in (offer.size, offer.name):
        q = parse_quantity(text)
        if q and (up is None or q.dimension == up.dimension):
            return q
    if up and up.price > 0:
        base, _ = STANDARD_UNITS[up.dimension]
        return Quantity(round(offer.price / up.price * base), up.dimension)
    return None


def compare_size(query: str, offers: list[Offer]) -> Quantity | None:
    """The size to price an item at: the one in the query, else the most common pack size."""
    if not offers or offers[0].unit_price is None:
        return None
    dimension = offers[0].unit_price.dimension
    asked = parse_quantity(query)
    if asked and asked.dimension == dimension:
        return asked
    sizes = Counter(
        q.amount for q in (offer_quantity(o) for o in offers) if q and q.dimension == dimension
    )
    if not sizes:
        return None
    # Most common size; on a tie, the smaller pack (nobody asked for the bulk one).
    amount = min(sizes, key=lambda a: (-sizes[a], a))
    return Quantity(amount, dimension)


def _size_label(size: Quantity, offers: list[Offer]) -> str:
    """How shoppers would write the size: a listing's own "24 x 375mL" rather than "9L"."""
    for o in offers:
        q = parse_quantity(o.size)
        if q and q.same_size(size, tolerance=0):
            return o.size  # type: ignore[return-value]
    return format_quantity(size)


def price_item(query: str, response: SearchResponse) -> BasketItem:
    in_stock = [o for o in response.offers if o.in_stock]
    dimension = response.best_value.unit_price.dimension if response.best_value and response.best_value.unit_price else None
    comparable = [o for o in in_stock if o.unit_price and o.unit_price.dimension == dimension]
    size = compare_size(query, comparable) if dimension else None

    best: dict[str, BasketLine] = {}
    if size:
        base, _ = STANDARD_UNITS[size.dimension]
        for o in comparable:
            cost = round(o.unit_price.price * size.amount / base, 2)  # type: ignore[union-attr]
            if o.store not in best or cost < best[o.store].cost:
                q = offer_quantity(o)
                best[o.store] = BasketLine(store=o.store, offer=o, cost=cost, exact_size=bool(q and q.same_size(size)))
    else:  # nothing to scale by (e.g. no pack sizes): compare shelf prices
        for o in in_stock:
            if o.store not in best or o.price < best[o.store].cost:
                best[o.store] = BasketLine(store=o.store, offer=o, cost=o.price, exact_size=True)

    lines = sorted(best.values(), key=lambda line: line.cost)
    return BasketItem(
        query=query,
        compare_size=_size_label(size, comparable) if size else None,
        lines=lines,
        cheapest_store=lines[0].store if lines else None,
        message=None if lines else "Not found at any store.",
    )


def _merge_statuses(responses: list[SearchResponse]) -> list[StoreStatus]:
    merged: dict[str, StoreStatus] = {}
    for response in responses:
        for s in response.stores:
            current = merged.get(s.store)
            if current is None:
                merged[s.store] = s.model_copy()
                continue
            current.count += s.count
            current.elapsed_ms = max(current.elapsed_ms, s.elapsed_ms)
            if _STATUS_ORDER[s.status] > _STATUS_ORDER[current.status]:
                current.status, current.source, current.error = s.status, s.source, s.error
    return list(merged.values())


def _cheapest_split(items: list[BasketItem], stores: list[str]) -> tuple[float, tuple[str, str], list[str | None]] | None:
    found = [item for item in items if item.lines]
    best = None
    for pair in combinations(stores, 2):
        total = 0.0
        picks: list[str | None] = []
        for item in items:
            options = [line for line in item.lines if line.store in pair]
            if not item.lines:
                picks.append(None)
                continue
            if not options:
                break
            picks.append(options[0].store)  # lines are cheapest first
            total += options[0].cost
        else:
            if found and set(picks) - {None} == set(pair) and (best is None or total < best[0] - 0.005):
                best = (round(total, 2), pair, picks)
    return best


def compare_basket(
    queries: list[str], responses: list[SearchResponse], mode: Mode, store_names: dict[str, str]
) -> BasketResponse:
    items = [price_item(q, r) for q, r in zip(queries, responses)]
    statuses = _merge_statuses(responses)
    searched = [s.store for s in statuses] or list(store_names)
    wanted = [item for item in items if item.lines]  # items no store has can't count against anyone

    totals: list[BasketStoreTotal] = []
    for store in searched:
        costs = {item.query: line.cost for item in wanted for line in item.lines if line.store == store}
        totals.append(BasketStoreTotal(
            store=store,
            name=store_names.get(store, store),
            total=round(sum(costs.values()), 2),
            found=len(costs),
            missing=[item.query for item in wanted if item.query not in costs],
        ))
    totals.sort(key=lambda t: (len(t.missing), t.total))
    complete = [t for t in totals if not t.missing and t.found]
    best_store = complete[0] if complete else None

    split = None
    found_split = _cheapest_split(items, searched)
    if found_split:
        total, pair, picks = found_split
        saving = round(best_store.total - total, 2) if best_store else None
        if saving is None or saving >= 0.01:
            split = BasketSplit(stores=list(pair), total=total, saving=saving, picks=picks)

    message = None
    if not wanted:
        message = "None of the items were found."
    elif not best_store:
        message = "No single store has every item."
    return BasketResponse(
        mode=mode,
        items=items,
        totals=totals,
        best_store=best_store.store if best_store else None,
        split=split,
        stores=statuses,
        message=message,
    )
