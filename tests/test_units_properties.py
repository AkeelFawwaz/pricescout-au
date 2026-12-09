"""Property-based tests for pack sizes and unit prices.

The example tests in test_units.py pin down real titles. These generate thousands of sizes in
every spelling, spacing and case the parser claims to handle, and check the arithmetic holds.
"""

from __future__ import annotations

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from pricescout.units import STANDARD_UNITS, Quantity, format_quantity, parse_quantity, unit_price_for

# Written out here rather than imported, so the test doesn't share the parser's own table.
SPELLINGS = {
    "mg": (0.001, "mass"), "g": (1, "mass"), "gm": (1, "mass"), "gms": (1, "mass"),
    "gram": (1, "mass"), "grams": (1, "mass"), "kg": (1000, "mass"), "kgs": (1000, "mass"),
    "kilo": (1000, "mass"), "kilos": (1000, "mass"),
    "ml": (1, "volume"), "l": (1000, "volume"), "lt": (1000, "volume"), "ltr": (1000, "volume"),
    "litre": (1000, "volume"), "litres": (1000, "volume"), "liter": (1000, "volume"),
    "liters": (1000, "volume"),
}
# Words that appear in grocery names but say nothing about size.
NAME_WORDS = ["Full", "Cream", "Milk", "Organic", "Coffee", "Beans", "Olive", "Oil", "Brand",
              "Classic", "Light", "Australian", "Free", "Range", "Natural", "Original"]

unit = st.sampled_from(sorted(SPELLINGS))
case = st.sampled_from([str.lower, str.upper, str.title])
space = st.sampled_from(["", " "])
name = st.lists(st.sampled_from(NAME_WORDS), max_size=4).map(" ".join)
# "2", "2.5", "0.75": whole numbers or up to two decimal places, as stores write them
number = st.one_of(
    st.integers(1, 5000).map(str),
    st.builds(lambda whole, cents: f"{whole}.{cents:02d}".rstrip("0").rstrip("."), st.integers(0, 50), st.integers(1, 99)),
)


@given(name, number, space, unit, case)
def test_a_size_is_read_in_any_spelling_case_and_spacing(before, n, gap, u, cased):
    q = parse_quantity(f"{before} {n}{gap}{cased(u)}".strip())
    factor, dimension = SPELLINGS[u]
    assert q is not None and q.dimension == dimension
    assert q.amount == pytest.approx(float(n) * factor)


@given(st.integers(2, 48), st.integers(1, 2000), unit, space, st.sampled_from(["x", "X", "×"]))
def test_a_multipack_is_count_times_size_in_either_order(count, n, u, gap, times):
    factor, dimension = SPELLINGS[u]
    for text in (f"{count} {times} {n}{gap}{u}", f"{n}{gap}{u} {times} {count}", f"{count}{times}{n}{u}"):
        q = parse_quantity(f"Soft Drink Cans {text}")
        assert q == Quantity(pytest.approx(count * n * factor), dimension), text


@given(st.integers(1, 2000), unit, st.integers(2, 12), st.sampled_from(["Pack", "Case", "Box", "Set"]))
def test_pack_of_multiplies_the_size(n, u, count, word):
    factor, dimension = SPELLINGS[u]
    q = parse_quantity(f"Pasta {n}{u} ({word} of {count})")
    assert q == Quantity(pytest.approx(n * factor * count), dimension)


@given(st.integers(1, 99_999))
def test_sheets_with_thousands_separators(n):
    assert parse_quantity(f"Toilet Paper 3 Ply {n:,} Sheets") == Quantity(n, "sheets")


@given(st.integers(2, 48), st.integers(20, 400))
def test_rolls_times_sheets_counts_sheets_not_rolls(rolls, sheets):
    assert parse_quantity(f"Paper Towel {rolls} x {sheets} Sheets") == Quantity(rolls * sheets, "sheets")


@given(st.integers(1, 500), st.sampled_from(["pack", "pk", "Pack", "eggs", "capsules", "pods", "Nappies"]))
def test_counts(n, word):
    assert parse_quantity(f"Brand Item {n} {word}") == Quantity(n, "count")


@given(st.integers(1, 30), st.integers(1, 40), st.sampled_from(["Up to ", "4-", "Upto "]))
def test_weight_ratings_are_not_pack_sizes(rating, count, lead):
    q = parse_quantity(f"Nappies Size 4 {lead}{rating}kg {count} Pack")
    assert q == Quantity(count, "count")


@given(st.text())
@example("5 kgſ")  # "ſ" (long s) matches "s" when ignoring case, but isn't one
@example("1 lıtre")  # dotless i
@example("2 Kg")  # Kelvin sign, matches "k" when ignoring case
def test_never_crashes_on_any_text(text):
    q = parse_quantity(text)
    assert q is None or (q.amount >= 0 and q.dimension in STANDARD_UNITS)


quantities = st.one_of(
    st.builds(Quantity, st.integers(1, 100_000), st.sampled_from(["mass", "volume"])),
    st.builds(Quantity, st.integers(1, 10_000), st.sampled_from(["count", "sheets"])),
)


@given(quantities)
def test_a_formatted_size_reads_back_as_the_same_size(q):
    back = parse_quantity(format_quantity(q))
    assert back is not None and back.dimension == q.dimension
    # kg and L labels keep two decimals, so 1,005g is shown as 1kg: within half a percent
    assert back.amount == pytest.approx(q.amount, rel=0.005)


prices = st.integers(1, 100_000).map(lambda cents: cents / 100)


@given(prices, quantities)
def test_unit_price_times_quantity_gives_back_the_price(price, q):
    up = unit_price_for(price, q)
    base, label = STANDARD_UNITS[q.dimension]
    assert up is not None and up.per == label and up.dimension == q.dimension
    # unit prices are rounded to 4 decimal places
    assert up.price * q.amount / base == pytest.approx(price, abs=0.00005 * q.amount / base + 1e-9)


@given(prices, quantities)
def test_a_bigger_pack_at_the_same_price_is_better_value(price, q):
    small = unit_price_for(price, q)
    big = unit_price_for(price, Quantity(q.amount * 2, q.dimension))
    assert big.price <= small.price
    assert big.price == pytest.approx(small.price / 2, abs=0.0001)


@given(prices, st.sampled_from(["mass", "volume", "count", "sheets"]))
def test_no_unit_price_without_a_positive_quantity(price, dimension):
    assert unit_price_for(price, Quantity(0, dimension)) is None
    assert unit_price_for(None, Quantity(1, dimension)) is None
    assert unit_price_for(price, None) is None


@given(quantities, quantities)
def test_same_size_is_symmetric_and_reflexive(a, b):
    assert a.same_size(a)
    assert a.same_size(b) == b.same_size(a)
    if a.dimension != b.dimension:
        assert not a.same_size(b)
