"""Product categories from names, and how searches use them."""

import asyncio

import pytest

from pricescout.categories import categorise, category_words, typed_relevance
from pricescout.history import PriceHistory
from pricescout.matching import relevance
from pricescout.models import Offer
from pricescout.sample import SampleCatalog
from pricescout.service import PriceService
from pricescout.stores import StoreAdapter


@pytest.mark.parametrize("name, category", [
    ("Free Range Eggs 12 Pack", "eggs"),
    ("Coles Free Range Egg Fettuccine 375g", "pasta & noodles"),  # the last type word decides
    ("San Remo Egg Noodles", "pasta & noodles"),
    ("Cadbury Mini Eggs 300g", "chocolate & lollies"),  # longer phrase beats "egg"
    ("Milk Chocolate Block 180g", "chocolate & lollies"),
    ("Chocolate Milk 600mL", "milk"),
    ("Peanut Butter Smooth 375g", "butter & spreads"),
    ("Sirena Tuna in Olive Oil 95g", "seafood"),  # "in ..." describes, doesn't name
    ("Cobram Estate Extra Virgin Olive Oil 1L", "oils & vinegar"),
    ("Arnott's Tim Tam Original Chocolate Biscuits", "biscuits & crackers"),
    ("Coca-Cola Classic Soft Drink Cans 24 x 375mL", "soft drinks"),
    ("Quilton 3 Ply Toilet Tissue 24 Rolls", "toilet paper & tissues"),  # "rolls" is packaging
    ("Viva Paper Towel Double Roll 12 x 120 Sheets", "paper towel"),
    ("Kirkland Signature 3 Ply Bath Tissue 48 x 270 Sheets", "toilet paper & tissues"),
    ("Tip Top Bread Rolls 6 pack", "bread & bakery"),
    ("Apple Juice 2L", "juice"),
    ("Rice Crackers", "biscuits & crackers"),
    ("Sanitarium Weet-Bix Breakfast Cereal 1.2kg", "breakfast cereal"),
    ("Glad Wrap 60m", None),
    ("Eggplant", None),  # whole words only
    ("Arnott's Tim Tam", None),
    ("", None),
    (None, None),
])
def test_categorise(name, category):
    assert categorise(name) == category


def test_category_words_are_the_words_naming_the_type():
    assert category_words("toilet paper 3 ply") == {"toilet", "paper"}
    assert category_words("free range eggs") == {"egg"}
    assert category_words("tim tam") == frozenset()


def test_typed_relevance_matches_the_type_however_it_is_worded():
    tissue = Offer(store="coles", store_product_id="1", name="Quilton 3 Ply Toilet Tissue", price=9.0)
    assert relevance("toilet paper", tissue) < 0.6  # "paper" isn't in the name
    assert typed_relevance("toilet paper", tissue) >= 0.8  # well above the 0.6 cut-off

    pasta = Offer(store="coles", store_product_id="2", name="Coles Free Range Egg Fettuccine 375g", price=3.0)
    assert typed_relevance("egg pasta", pasta) >= 0.8
    assert typed_relevance("free range eggs", pasta) == relevance("free range eggs", pasta)  # not an egg


class ListStore(StoreAdapter):
    homepage = "https://example.invalid/"

    def __init__(self, key, names):
        super().__init__(min_interval=0)
        self.key, self.name = key, key.title()
        self.offers = [Offer(store=key, store_product_id=str(i), name=n, price=3.0 + i) for i, n in enumerate(names)]

    async def search(self, query, limit=10):
        return self.offers[:limit]


def search(tmp_path, query, names):
    store = ListStore("coles", names)
    service = PriceService({"coles": store}, SampleCatalog(), PriceHistory(tmp_path / "h.sqlite3"))
    return asyncio.run(service.search(query, mode="live"))


def test_search_naming_a_type_hides_other_types(tmp_path):
    resp = search(tmp_path, "free range eggs", [
        "Free Range Eggs 12 Pack", "Free Range Egg Fettuccine 375g", "Free Range Mini Eggs Chocolate", "Free Range Mystery Box",
    ])
    assert [o.name for o in resp.offers] == ["Free Range Eggs 12 Pack", "Free Range Mystery Box"]  # unknown type kept
    assert resp.category == "eggs" and resp.hidden_other_categories == 2
    assert resp.offers[0].category == "eggs" and resp.offers[1].category is None


def test_no_filtering_when_the_type_was_not_found(tmp_path):
    resp = search(tmp_path, "chocolate", ["Tim Tam Chocolate Biscuits", "Chocolate Wafers"])
    assert len(resp.offers) == 2 and resp.hidden_other_categories == 0


def test_no_filtering_when_the_search_names_no_type(tmp_path):
    resp = search(tmp_path, "tim tam", ["Tim Tam Chocolate Biscuits", "Tim Tam Ice Cream"])
    assert resp.category is None and len(resp.offers) == 2


def test_sample_catalog_finds_differently_worded_types():
    catalog = SampleCatalog()
    assert catalog.search("coles", "toilet paper")  # Quilton Toilet Tissue
    assert [o.name for o in catalog.search("coles", "egg pasta")] == ["Coles Free Range Egg Fettuccine 375g"]


def test_a_modifier_with_no_type_before_it_doesnt_hide_the_type():
    """Only words after "with" are ignored, and only when the words before it name a type."""
    assert categorise("Made with Love Biscuits") == "biscuits & crackers"
