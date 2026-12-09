"""The sample catalog, and the promises docs/decisions.md (5) makes about it.

Sample data names real stores, so it must never be mistaken for real prices or read as a claim
about a store: barcodes stay in the GS1 range reserved for in-store use, and the simulated price
history never makes a store's special look misleading.
"""

from __future__ import annotations

import json

import pytest

from pricescout.insights import assess
from pricescout.matching import gtin_key
from pricescout.models import DataSource
from pricescout.sample import DEFAULT_PATH, SampleCatalog

PRODUCTS = json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))["products"]
CATALOG = SampleCatalog()


def _offer(product: dict):
    """The catalog's listing for one product in the JSON file, found through the public search."""
    hits = CATALOG.search(product["store"], product["name"], limit=50)
    return next(o for o in hits if o.store_product_id == product["id"])


@pytest.mark.parametrize("product", [p for p in PRODUCTS if p.get("barcode")], ids=lambda p: p["id"])
def test_sample_barcodes_are_in_the_in_store_range(product):
    code = str(product["barcode"])
    assert gtin_key(code) is not None, "not a valid barcode length"
    assert code.zfill(13).startswith("2"), "real-looking barcode: use the GS1 restricted range (2...)"


@pytest.mark.parametrize("product", PRODUCTS, ids=lambda p: p["id"])
def test_sample_history_never_makes_a_special_look_misleading(product):
    offer = _offer(product)
    insight = assess(offer.price, offer.was_price, offer.on_special,
                     CATALOG.history(offer.store, offer.store_product_id), offer.fetched_at, simulated=True)
    assert insight is None or insight.verdict not in {"inflated_was", "no_real_saving"}


def test_every_sample_listing_is_marked_as_sample():
    assert all(_offer(p).source == DataSource.SAMPLE for p in PRODUCTS)


def test_simulated_history_is_26_weeks_ending_at_todays_price():
    product = PRODUCTS[0]
    offer = _offer(product)
    points = CATALOG.history(offer.store, offer.store_product_id)
    assert len(points) == 27
    assert points[-1].price == offer.price and points[-1].observed_at == offer.fetched_at
    assert [p.observed_at for p in points] == sorted(p.observed_at for p in points)
    assert points == CATALOG.history(offer.store, offer.store_product_id), "the same every time"


def test_history_of_an_unknown_listing_is_empty():
    assert CATALOG.history("coles", "no-such-id") == []


def test_barcode_lookup():
    product = next(p for p in PRODUCTS if p.get("barcode"))
    assert CATALOG.find_by_barcode(str(product["barcode"])).store_product_id == product["id"]
    assert CATALOG.find_by_barcode("2999999999999") is None  # valid, but not in the sample data
    assert CATALOG.find_by_barcode("12") is None  # not a barcode at all


def test_a_catalog_without_a_snapshot_date_is_dated_now(tmp_path):
    path = tmp_path / "sample.json"
    path.write_text(json.dumps({"products": [
        {"store": "coles", "id": "x1", "name": "Test Full Cream Milk 2L", "price": 3.0},
    ]}), encoding="utf-8")
    catalog = SampleCatalog(path)
    [offer] = catalog.search("coles", "full cream milk")
    assert catalog.snapshot_date == ""
    assert offer.fetched_at.tzinfo is not None
