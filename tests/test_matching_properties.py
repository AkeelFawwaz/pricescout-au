"""Property-based tests for relevance, barcode keys and same-product grouping."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pricescout.matching import dominant_dimension, gtin_key, group_offers, keywords, relevance, same_product
from pricescout.models import Offer
from pricescout.units import parse_quantity, unit_price_for

STORES = ["woolworths", "coles", "aldi", "costco", "amazon"]
BRANDS = [None, "Moccona", "Devondale", "a2", "Coles", "Woolworths", "Sanitarium"]
WORDS = ["Full", "Cream", "Milk", "Instant", "Coffee", "Classic", "Medium", "Roast", "Weet-Bix",
         "Cereal", "Lite", "Organic", "Hazelnut", "Freeze", "Dried", "Arnott's", "Tim", "Tam"]
SIZES = [None, "1L", "2L", "3L", "200g", "400g", "1kg", "24 x 375mL", "12 pack"]

digits = st.text("0123456789", min_size=1, max_size=1)


def digit_string(n: int):
    return st.text("0123456789", min_size=n, max_size=n)


# ---- barcodes ----------------------------------------------------------------

@given(digit_string(12), digits, digits, digits)
def test_ean13_and_gtin14_of_the_same_item_share_a_key(body, check, indicator, other_check):
    """A store's GTIN-14 adds a packaging indicator in front and its own check digit."""
    ean13 = body + check
    gtin14 = indicator + body + other_check
    assert gtin_key(ean13) == gtin_key(gtin14) == body


@given(digit_string(11), digits)
def test_upca_matches_its_ean13_form(body, check):
    upc = body + check
    assert gtin_key(upc) == gtin_key("0" + upc)


@given(digit_string(13), st.lists(st.sampled_from([" ", "-"]), max_size=4), st.data())
def test_spaces_and_dashes_are_ignored(code, separators, data):
    spaced = list(code)
    for sep in separators:
        spaced.insert(data.draw(st.integers(0, len(spaced))), sep)
    assert gtin_key("".join(spaced)) == gtin_key(code)


@given(st.text("0123456789", max_size=20))
def test_key_is_twelve_digits_or_none(code):
    key = gtin_key(code)
    if 8 <= len(code) <= 14:
        assert key is not None and len(key) == 12 and key.isdigit()
    else:
        assert key is None


# ---- relevance -----------------------------------------------------------------

offers = st.builds(
    Offer,
    store=st.sampled_from(STORES),
    store_product_id=st.uuids().map(str),
    name=st.lists(st.sampled_from(WORDS), min_size=1, max_size=6).map(" ".join),
    brand=st.sampled_from(BRANDS),
    size=st.sampled_from(SIZES),
    price=st.integers(50, 10_000).map(lambda c: c / 100),
    barcode=st.one_of(st.none(), st.sampled_from(["9310072000282", "79310072000281", "9300633000001"])),
)
queries = st.lists(st.sampled_from(WORDS + ["2L", "200g", "milk", "coffee"]), min_size=1, max_size=5).map(" ".join)


@given(queries, offers)
def test_relevance_is_between_0_and_1(query, offer):
    assert 0 <= relevance(query, offer) <= 1


@given(queries, offers, st.frozensets(st.sampled_from([w.lower() for w in WORDS])))
def test_words_counted_as_matched_never_lower_relevance(query, offer, matched):
    assert relevance(query, offer, matched) >= relevance(query, offer)


@given(queries, offers)
def test_relevance_ignores_case(query, offer):
    shouted = offer.model_copy(update={"name": offer.name.upper(), "brand": offer.brand and offer.brand.upper()})
    assert relevance(query.lower(), offer) == relevance(query.upper(), shouted)


names = st.lists(st.sampled_from(WORDS), min_size=1, max_size=6).map(" ".join)
sized = [s for s in SIZES if s]


@given(names, st.sampled_from([None, *sized]))
def test_a_listing_named_exactly_as_searched_scores_full_marks(name, size):
    """Even with the bonus for naming its size, relevance stops at 1."""
    query = f"{name} {size}" if size else name
    if keywords(name):
        assert relevance(query, Offer(store="coles", store_product_id="1", name=name, size=size, price=1.0)) == 1.0


@given(names, offers.filter(lambda o: o.size is not None), st.sampled_from(sized))
def test_naming_the_listings_size_scores_higher_and_another_size_lower(words, offer, other_size):
    plain = relevance(words, offer)
    assert relevance(f"{words} {offer.size}", offer) == pytest.approx(min(1.0, plain + 0.1), abs=0.0011)
    mine, other = parse_quantity(offer.size), parse_quantity(other_size)
    if other.dimension == mine.dimension and not other.same_size(mine):
        assert relevance(f"{words} {other_size}", offer) == pytest.approx(max(0.0, plain - 0.15), abs=0.0011)


# ---- same product -----------------------------------------------------------------

@given(offers, offers)
def test_same_product_is_symmetric(a, b):
    assert same_product(a, b) == same_product(b, a)


@given(offers)
def test_a_listing_is_never_the_same_product_as_one_at_its_own_store(a):
    assert not same_product(a, a)


@given(offers, st.sampled_from(STORES))
def test_the_same_listing_at_another_store_is_the_same_product(a, store):
    other = a.model_copy(update={"store": store, "store_product_id": "other"})
    has_size = parse_quantity(a.size) or parse_quantity(a.name)
    if store != a.store and (a.barcode or has_size):
        assert same_product(a, other)


@given(st.lists(offers, max_size=12))
def test_groups_are_consistent(listings):
    groups = group_offers(listings)
    seen: set[int] = set()
    for g in groups:
        stores = [o.store for o in g.offers]
        assert len(stores) == len(set(stores)) >= 2, "one listing per store, at least two stores"
        prices = [o.price for o in g.offers]
        assert prices == sorted(prices)
        assert g.cheapest_store == g.offers[0].store
        assert g.saving == round(prices[-1] - prices[0], 2) >= 0
        for o in g.offers:
            assert any(o is x for x in listings)
            assert id(o) not in seen, "a listing appears in two groups"
            seen.add(id(o))
    assert [g.saving for g in groups] == sorted((g.saving for g in groups), reverse=True)


# ---- unit to compare -----------------------------------------------------------------

def _priced(o: Offer, relevance_: float, rank: int) -> Offer:
    up = unit_price_for(o.price, parse_quantity(o.size))
    return o.model_copy(update={"unit_price": up, "relevance": relevance_, "rank": rank})


@given(st.lists(st.tuples(offers, st.floats(0.6, 1.0), st.integers(0, 20)), max_size=15))
def test_dominant_dimension_is_one_of_the_listings_units(rows):
    listings = [_priced(o, r, k) for o, r, k in rows]
    dims = {o.unit_price.dimension for o in listings if o.unit_price}
    result = dominant_dimension(listings)
    assert (result is None) == (not dims)
    assert result is None or result in dims
