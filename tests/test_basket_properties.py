"""Property-based tests for shopping lists.

Random baskets (stores missing items, out-of-stock listings, different pack sizes) check the
totals add up, the best store really is cheapest, and the two-store split is optimal, against a
brute-force answer worked out here.
"""

from __future__ import annotations

from itertools import combinations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pricescout.basket import compare_basket
from pricescout.models import Offer, SearchResponse, StoreStatus
from pricescout.units import STANDARD_UNITS, parse_quantity, unit_price_for

NAMES = {"woolworths": "Woolworths", "coles": "Coles", "aldi": "Aldi", "costco": "Costco"}
SIZES = {
    "volume": ["1L", "2L", "3L", "24 x 375mL", "30 x 375mL"],
    "mass": ["200g", "500g", "1kg"],
    "count": ["6 pack", "12 pack", "30 pack"],
}
QUERY_SIZES = {"volume": ["", " 2L"], "mass": ["", " 500g"], "count": ["", " 12 pack"]}


@st.composite
def item(draw, index: int):
    dimension = draw(st.sampled_from(sorted(SIZES)))
    query = f"item{index}{draw(st.sampled_from(QUERY_SIZES[dimension]))}"
    rows = draw(st.lists(
        st.tuples(
            st.sampled_from(sorted(NAMES)),
            st.sampled_from(SIZES[dimension]),
            st.integers(50, 5000).map(lambda c: c / 100),
            st.sampled_from([True, True, True, False]),  # mostly in stock
        ),
        max_size=7,
    ))
    offers = [
        Offer(store=store, store_product_id=f"{store}-{i}", name=f"Item {index} {size}", size=size, price=price,
              unit_price=unit_price_for(price, parse_quantity(size)), in_stock=in_stock)
        for i, (store, size, price, in_stock) in enumerate(rows)
    ]
    return query, offers


def response(query: str, offers: list[Offer]) -> SearchResponse:
    """Shaped like PriceService.summarise builds it."""
    comparable = [o for o in offers if o.in_stock and o.unit_price]
    best = min(comparable, key=lambda o: o.unit_price.price, default=None)
    return SearchResponse(
        query=query, mode="sample", offers=offers, best_value=best,
        stores=[StoreStatus(store=s, name=n, status="ok", count=sum(o.store == s for o in offers)) for s, n in NAMES.items()],
    )


baskets = st.integers(1, 4).flatmap(lambda n: st.tuples(*(item(i) for i in range(n))))


def run(basket):
    queries = [q for q, _ in basket]
    return compare_basket(queries, [response(q, offers) for q, offers in basket], "sample", NAMES)


@given(baskets)
def test_each_item_has_its_cheapest_line_per_store_first(basket):
    result = run(basket)
    for (query, offers), it in zip(basket, result.items):
        stores = [line.store for line in it.lines]
        assert len(stores) == len(set(stores))
        assert [line.cost for line in it.lines] == sorted(line.cost for line in it.lines)
        assert it.cheapest_store == (it.lines[0].store if it.lines else None)
        for line in it.lines:
            assert line.offer.in_stock and line.offer in offers


@given(baskets)
def test_line_costs_are_the_unit_price_scaled_to_the_compare_size(basket):
    for it in run(basket).items:
        if it.compare_size is None:
            continue
        size = parse_quantity(it.compare_size)
        base, _ = STANDARD_UNITS[size.dimension]
        for line in it.lines:
            assert line.cost == round(line.offer.unit_price.price * size.amount / base, 2)
            if line.exact_size:
                assert parse_quantity(line.offer.size).same_size(size)


@given(baskets)
def test_store_totals_add_up(basket):
    result = run(basket)
    wanted = [it for it in result.items if it.lines]
    for total in result.totals:
        lines = [line for it in wanted for line in it.lines if line.store == total.store]
        assert total.total == pytest.approx(round(sum(line.cost for line in lines), 2), abs=0.001)
        assert total.found == len(lines)
        assert total.missing == [it.query for it in wanted if all(line.store != total.store for line in it.lines)]
    order = [(len(t.missing), t.total) for t in result.totals]
    assert order == sorted(order)


@given(baskets)
def test_best_store_is_the_cheapest_store_with_everything(basket):
    result = run(basket)
    complete = [t for t in result.totals if t.found and not t.missing]
    if complete:
        chosen = next(t for t in complete if t.store == result.best_store)
        assert chosen.total == min(t.total for t in complete)  # on a tie, either store is right
    else:
        assert result.best_store is None


def _best_pair_cost(result) -> float | None:
    """Brute force: the cheapest way to buy every item found, using at most two stores."""
    wanted = [it for it in result.items if it.lines]
    best = None
    for pair in combinations(NAMES, 2):
        costs = [[line.cost for line in it.lines if line.store in pair] for it in wanted]
        if wanted and all(costs):
            cost = sum(min(c) for c in costs)
            best = cost if best is None else min(best, cost)
    return best


@given(baskets)
def test_the_split_is_the_cheapest_two_store_shop(basket):
    result = run(basket)
    best_pair = _best_pair_cost(result)
    best_single = next((t.total for t in result.totals if t.store == result.best_store), None)
    split = result.split
    if split is None:
        # nothing to offer: no two stores have everything, or no pair beats the best store
        assert best_pair is None or (best_single is not None and best_pair >= best_single - 0.01 - 1e-9)
        return
    assert split.total == pytest.approx(best_pair, abs=0.01)
    if best_single is None:
        assert split.saving is None
    else:
        assert split.saving == pytest.approx(best_single - split.total, abs=0.001) and split.saving >= 0.01


@given(baskets)
def test_split_picks_name_a_store_of_the_pair_for_every_item_found(basket):
    result = run(basket)
    split = result.split
    if split is None:
        return
    assert len(split.picks) == len(result.items) and len(split.stores) == 2
    assert set(split.picks) - {None} == set(split.stores)
    total = 0.0
    for it, pick in zip(result.items, split.picks):
        assert (pick is None) == (not it.lines)
        if pick:
            in_pair = [line.cost for line in it.lines if line.store in split.stores]
            picked = next(line.cost for line in it.lines if line.store == pick)
            assert picked == min(in_pair)
            total += picked
    assert split.total == pytest.approx(total, abs=0.01)


@given(baskets)
def test_the_order_stores_list_products_in_doesnt_change_the_totals(basket):
    forwards = {t.store: (t.total, t.found) for t in run(basket).totals}
    backwards = {t.store: (t.total, t.found) for t in run([(q, list(reversed(o))) for q, o in basket]).totals}
    assert forwards == backwards
