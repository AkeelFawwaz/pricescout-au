import pytest

from pricescout.units import Quantity, parse_quantity, unit_price_for, unit_price_from_measure


@pytest.mark.parametrize(
    "text, amount, dimension",
    [
        ("2L", 2000, "volume"),
        ("2 l", 2000, "volume"),
        ("Full Cream Milk 2L", 2000, "volume"),
        ("375mL", 375, "volume"),
        ("24 x 375mL", 9000, "volume"),
        ("375ml x 24", 9000, "volume"),
        ("1KG", 1000, "mass"),
        ("100G", 100, "mass"),
        ("1.2kg", 1200, "mass"),
        ("Tim Tam Family Pack, 365g (Pack of 2)", 730, "mass"),
        ("Arnotts-6 PackX 200G-Original", 1200, "mass"),
        ("Tim Tam Original 7.1 oz (200 g), Set of 3", 600, "mass"),
        ("18 pack", 18, "count"),
        ("100 sheets", 100, "sheets"),
        ("Viva Paper Towel Double Roll 12 x 120 Sheets", 1440, "sheets"),
        ("Huggies Fragrance Free Baby Wipes 12 x 80 Wipes", 960, "count"),
        ("DryNites Night Time Pants 4-7 Years 2 x 27 Pants", 54, "count"),
        ("Huggies Nappies Size 2 Infant (4-8 kg) 200 Nappies", 200, "count"),
        ("Sanitarium Weet-Bix 2 x 1.4kg", 2800, "mass"),
        ("Sorbent Toilet Paper 3 Ply 32 Pack 5,760 sheets", 5760, "sheets"),
        ("1,000g", 1000, "mass"),
        ("Mamia Size 1 Nappies Newborn Up to 5kg 28 Pack", 28, "count"),
        ("Mamia Size 2 Nappies 4-8kg 56pk", 56, "count"),
        ("Ultra Dry Nappies Size 4 Toddler (9-14kg) 50 pack", 50, "count"),
        ("Free Range Eggs 12 Pack", 12, "count"),
        ("1 dozen", 12, "count"),
    ],
)
def test_parse_quantity(text, amount, dimension):
    assert parse_quantity(text) == Quantity(amount, dimension)


@pytest.mark.parametrize("text", [None, "", "Bananas", "a2 Milk Full Cream", "12 large"])
def test_parse_quantity_none(text):
    assert parse_quantity(text) is None


def test_unit_price_volume_is_per_litre():
    up = unit_price_for(3.40, parse_quantity("2L"))
    assert (up.price, up.per, up.dimension) == (1.7, "1L", "volume")


def test_unit_price_mass_is_per_100g():
    up = unit_price_for(12.80, parse_quantity("365g (Pack of 2)"))
    assert up.per == "100g"
    assert up.price == pytest.approx(1.7534, abs=1e-4)


def test_unit_price_from_store_measure():
    assert unit_price_from_measure(1.7, "1L").price == 1.7
    assert unit_price_from_measure(3.0, "100G").price == 3.0
    assert unit_price_from_measure(4.5, "1KG").price == 0.45  # per 100g
    each = unit_price_from_measure(0.9, "1EA")
    assert (each.price, each.per) == (0.9, "each")
    sheets = unit_price_from_measure(0.24, "100 sheets")
    assert (sheets.price, sheets.per) == (0.24, "100 sheets")


def test_unit_price_needs_quantity():
    assert unit_price_for(3.0, None) is None
    assert unit_price_for(None, Quantity(100, "mass")) is None


def test_pack_of_with_no_other_size_is_a_count():
    assert parse_quantity("Muesli Bars (Pack of 6)") == Quantity(6, "count")
