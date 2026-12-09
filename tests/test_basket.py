"""Basket comparison: compare sizes, scaled costs, totals and the two-store split."""

import pytest

from pricescout.basket import compare_basket, compare_size, offer_quantity, price_item
from pricescout.models import Offer, SearchResponse, StoreStatus
from pricescout.units import Quantity, format_quantity, parse_quantity, unit_price_for

NAMES = {"woolworths": "Woolworths", "coles": "Coles", "aldi": "Aldi", "costco": "Costco"}


def offer(store, name, price, size, in_stock=True):
    return Offer(
        store=store, store_product_id=f"{store}-{name}-{size}", name=f"{name} {size}", size=size, price=price,
        unit_price=unit_price_for(price, parse_quantity(size)), in_stock=in_stock,
    )


def response(query, offers):
    """A search response shaped like PriceService.summarise builds it."""
    comparable = [o for o in offers if o.in_stock and o.unit_price]
    best = min(comparable, key=lambda o: o.unit_price.price, default=None)
    stores = sorted({o.store for o in offers} | set(NAMES))
    return SearchResponse(
        query=query, mode="sample", offers=offers, best_value=best,
        stores=[StoreStatus(store=s, name=NAMES[s], status="ok", count=sum(o.store == s for o in offers)) for s in stores],
    )


def basket(*pairs):
    queries = [q for q, _ in pairs]
    return compare_basket(queries, [response(q, offers) for q, offers in pairs], "sample", NAMES)


MILK = [
    offer("woolworths", "Milk", 3.40, "2L"),
    offer("coles", "Milk", 3.40, "2L"),
    offer("coles", "Milk", 4.95, "3L"),
    offer("aldi", "Milk", 3.39, "2L"),
]
COKE = [
    offer("woolworths", "Coke", 22.00, "24 x 375mL"),
    offer("coles", "Coke", 34.00, "24 x 375mL"),
    offer("costco", "Coke", 31.99, "30 x 375mL"),
]


def test_compare_size_comes_from_the_query():
    assert compare_size("milk 2L", MILK) == Quantity(2000, "volume")


def test_compare_size_is_the_most_common_pack_otherwise():
    assert compare_size("milk", MILK) == Quantity(2000, "volume")
    assert compare_size("coke", COKE) == Quantity(9000, "volume")


def test_compare_size_tie_prefers_the_smaller_pack():
    offers = [offer("coles", "Milk", 3.40, "2L"), offer("aldi", "Milk", 4.80, "3L")]
    assert compare_size("milk", offers) == Quantity(2000, "volume")


def test_offer_quantity_falls_back_to_the_unit_price():
    o = offer("coles", "Loose bananas", 4.50, "1kg").model_copy(update={"size": None, "name": "Bananas"})
    assert offer_quantity(o) == Quantity(1000, "mass")


def test_item_costs_are_scaled_to_the_compare_size():
    item = price_item("milk 2L", response("milk 2L", MILK))
    costs = {line.store: (line.cost, line.exact_size) for line in item.lines}
    assert costs["coles"] == (3.30, False)  # the 3L bottle is better value: $4.95 / 3 * 2
    assert costs["aldi"] == (3.39, True)
    assert item.cheapest_store == "coles"
    assert [line.cost for line in item.lines] == sorted(line.cost for line in item.lines)


def test_size_label_uses_the_listing_wording():
    assert price_item("coke", response("coke", COKE)).compare_size == "24 x 375mL"
    assert format_quantity(Quantity(9000, "volume")) == "9L"
    assert format_quantity(Quantity(1200, "mass")) == "1.2kg"
    assert format_quantity(Quantity(375, "volume")) == "375mL"
    assert format_quantity(Quantity(24, "count")) == "24 pack"


def test_out_of_stock_listings_are_ignored():
    offers = [offer("woolworths", "Milk", 1.00, "2L", in_stock=False), offer("coles", "Milk", 3.40, "2L")]
    item = price_item("milk", response("milk", offers))
    assert [line.store for line in item.lines] == ["coles"]


def test_without_pack_sizes_shelf_prices_are_compared():
    offers = [
        Offer(store="woolworths", store_product_id="1", name="Avocado", price=2.00),
        Offer(store="coles", store_product_id="2", name="Avocado", price=1.80),
    ]
    item = price_item("avocado", response("avocado", offers))
    assert item.compare_size is None
    assert [(line.store, line.cost) for line in item.lines] == [("coles", 1.80), ("woolworths", 2.00)]


def test_totals_best_store_and_missing_items():
    result = basket(("milk 2L", MILK), ("coke", COKE))
    totals = {t.store: t for t in result.totals}
    assert totals["woolworths"].total == pytest.approx(25.40) and not totals["woolworths"].missing
    assert totals["coles"].total == pytest.approx(37.30)
    assert totals["costco"].missing == ["milk 2L"]
    assert totals["aldi"].missing == ["coke"]
    assert result.best_store == "woolworths"
    assert [t.store for t in result.totals][:2] == ["woolworths", "coles"]  # complete baskets first


def test_split_only_shown_when_it_saves_money():
    # Woolworths is cheapest for coke; Coles' 3L milk works out cheapest for milk.
    result = basket(("milk 2L", MILK), ("coke", COKE))
    assert result.split is not None
    assert set(result.split.stores) == {"woolworths", "coles"}  # Coles' 3L milk scaled to 2L is $3.30
    assert result.split.total == pytest.approx(25.30)
    assert result.split.saving == pytest.approx(0.10)
    assert result.split.picks == ["coles", "woolworths"]

    same_everywhere = [offer("woolworths", "Bread", 3.00, "700g"), offer("coles", "Bread", 3.00, "700g")]
    assert basket(("bread", same_everywhere)).split is None


def test_a_split_dearer_than_the_best_store_is_not_offered():
    # Aldi is cheapest for both. Coles + Woolworths is a real two-store shop, but dearer.
    bread = [offer("aldi", "Bread", 2.00, "700g"), offer("coles", "Bread", 3.00, "700g"),
             offer("woolworths", "Bread", 4.00, "700g")]
    eggs = [offer("aldi", "Eggs", 4.00, "12 pack"), offer("coles", "Eggs", 6.00, "12 pack"),
            offer("woolworths", "Eggs", 5.00, "12 pack")]
    result = basket(("bread", bread), ("eggs", eggs))
    assert result.best_store == "aldi"
    assert result.split is None


def test_split_when_no_single_store_has_everything():
    result = basket(("milk", [offer("aldi", "Milk", 3.39, "2L")]), ("coke", [offer("costco", "Coke", 31.99, "30 x 375mL")]))
    assert result.best_store is None
    assert result.message == "No single store has every item."
    assert result.split.stores == ["aldi", "costco"] and result.split.saving is None


def test_items_no_store_has_do_not_count_against_stores():
    result = basket(("milk 2L", MILK), ("unicorn steak", []))
    assert result.items[1].message == "Not found at any store."
    assert result.best_store is not None
    assert all("unicorn steak" not in t.missing for t in result.totals)
    if result.split:
        assert result.split.picks[1] is None


def test_store_statuses_are_merged_worst_first():
    a = response("milk", MILK)
    b = response("coke", COKE)
    b.stores[0] = b.stores[0].model_copy(update={"status": "fallback", "error": "blocked"})
    result = compare_basket(["milk", "coke"], [a, b], "auto", NAMES)
    merged = {s.store: s for s in result.stores}
    first = b.stores[0].store
    assert merged[first].status == "fallback" and merged[first].error == "blocked"
    assert merged[first].count == a.stores[0].count + b.stores[0].count


def test_a_listing_with_no_size_and_no_unit_price_has_no_quantity():
    assert offer_quantity(Offer(store="coles", store_product_id="1", name="Mystery Box", price=5.0)) is None


def test_quantity_falls_back_to_the_unit_price():
    loose = Offer(store="coles", store_product_id="1", name="Loose Bananas", price=1.20,
                  unit_price={"price": 0.40, "per": "each", "dimension": "count"})
    assert offer_quantity(loose) == Quantity(3, "count")


def test_no_compare_size_without_unit_prices():
    assert compare_size("milk", []) is None
    no_unit = Offer(store="coles", store_product_id="1", name="Mystery Box", price=5.0)
    assert compare_size("mystery", [no_unit]) is None
    # A zero unit price gives no pack size to scale by.
    free = Offer(store="coles", store_product_id="2", name="Free Sample", price=0.0,
                 unit_price={"price": 0.0, "per": "each", "dimension": "count"})
    assert compare_size("free sample", [free]) is None


def test_items_without_sizes_compare_shelf_prices_keeping_each_stores_cheapest():
    cards = [Offer(store="coles", store_product_id=str(i), name="Gift Card", price=p) for i, p in enumerate([50, 20, 30])]
    item = price_item("gift card", SearchResponse(query="gift card", mode="sample", offers=cards, stores=[]))
    assert item.compare_size is None
    assert [(line.store, line.cost) for line in item.lines] == [("coles", 20.0)]
