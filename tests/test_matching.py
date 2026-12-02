from pricescout.matching import dominant_dimension, group_offers, gtin_key, keywords, relevance, same_product
from pricescout.models import Offer
from pricescout.units import parse_quantity, unit_price_for


def offer(store, name, price, size=None, brand=None, barcode=None, rank=0):
    o = Offer(
        store=store, store_product_id=f"{store}-{name}", name=name, size=size, brand=brand,
        price=price, barcode=barcode, unit_price=unit_price_for(price, parse_quantity(size or name)),
    )
    o.rank = rank
    return o


def test_keywords_strip_sizes_plurals_and_apostrophes():
    assert keywords("Arnott's Tim Tams 200g") == {"arnott", "tim", "tam"}
    assert keywords("a2 Milk 2L") == {"a2", "milk"}


def test_relevance_prefers_matching_products():
    milk = offer("coles", "Coles Full Cream Milk", 3.4, "2L", "Coles")
    bread = offer("coles", "Coles White Bread", 2.4, "650g", "Coles")
    assert relevance("full cream milk", milk) > 0.9
    assert relevance("full cream milk", bread) < 0.3


def test_relevance_size_bonus_and_penalty():
    two = offer("coles", "Coles Full Cream Milk", 3.4, "2L")
    three = offer("coles", "Coles Full Cream Milk", 4.95, "3L")
    assert relevance("full cream milk 2L", two) > relevance("full cream milk 2L", three)


def test_gtin_key_matches_ean13_and_gtin14():
    assert gtin_key("9300633563020") == gtin_key("19300633563025")
    assert gtin_key("09300633563020") == gtin_key("9300633563020")
    assert gtin_key("123") is None


def test_same_product_by_barcode():
    a = offer("woolworths", "Vegemite 380g", 8.0, barcode="2000000000048")
    b = offer("coles", "Vegemite Spread", 7.0, "380g", barcode="2000000000048")
    assert same_product(a, b)


def test_same_product_by_name_and_size():
    a = offer("woolworths", "Sanitarium Weet-Bix Breakfast Cereal 1.2kg", 7.5, "1.2kg", "Sanitarium")
    b = offer("amazon", "Sanitarium Weet-Bix Breakfast Cereal 1.2kg", 6.9)
    assert same_product(a, b)


def test_different_size_or_house_brand_is_not_same_product():
    a = offer("woolworths", "Woolworths Full Cream Milk 2L", 3.4, "2L", "Woolworths")
    b = offer("coles", "Coles Full Cream Milk", 3.4, "2L", "Coles")
    c = offer("coles", "Woolworths Full Cream Milk", 4.9, "3L", "Woolworths")
    assert not same_product(a, b)
    assert not same_product(a, c)


def test_unbranded_listing_must_mention_the_brand():
    coles = offer("coles", "a2 Milk Full Cream Milk", 4.1, "1L", "a2 Milk")
    amazon_other = offer("amazon", "Murray Goulburn Devondale Full Cream Milk 1 Litre", 2.2)
    amazon_same = offer("amazon", "a2 Milk Full Cream Milk 1 Litre", 3.9)
    assert not same_product(coles, amazon_other)
    assert same_product(coles, amazon_same)


def test_flavour_variants_are_not_the_same_product():
    medium = offer("woolworths", "Moccona Freeze Dried Instant Coffee Classic Medium Roast 200g", 14.0, "200g", "Moccona")
    kenya = offer("woolworths", "Moccona Freeze Dried Instant Coffee Mocha Kenya Style 200g", 14.0, "200g", "Moccona")
    generic = offer("amazon", "Moccona Freeze Dried Instant Coffee 200g", 23.6)
    reordered = offer("amazon", "Moccona Classic Medium Roast Freeze Dried Instant Coffee 200g", 13.0)
    assert not same_product(medium, generic)
    assert not same_product(kenya, generic)
    assert same_product(medium, reordered)
    assert not same_product(kenya, reordered)


def test_group_offers_reports_saving():
    groups = group_offers([
        offer("woolworths", "Vegemite Spread 380g", 8.0, "380g", "Vegemite"),
        offer("coles", "Vegemite Spread", 8.0, "380g", "Vegemite"),
        offer("amazon", "Vegemite Spread, 380g", 7.6),
    ])
    assert len(groups) == 1
    assert groups[0].cheapest_store == "amazon"
    assert groups[0].saving == 0.4


def test_dominant_dimension_ignores_off_topic_results():
    offers = [
        offer("woolworths", "Full Cream Milk 2L", 3.4, "2L"),
        offer("coles", "Full Cream Milk 2L", 3.4, "2L"),
        offer("aldi", "Milk Chocolate 200g", 2.0, "200g", rank=5),
    ]
    for o in offers:
        o.relevance = 1.0 if "Cream" in o.name else 0.7
    assert dominant_dimension(offers) == "volume"
