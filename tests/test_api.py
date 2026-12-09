"""API tests. Everything runs in sample mode, so no real store is contacted."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    # Starting the app is slow-ish (TLS setup for each store client), so share one per module.
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("PRICESCOUT_DB", str(tmp_path_factory.mktemp("db") / "test.sqlite3"))
        from pricescout.main import app

        with TestClient(app) as c:
            yield c


def test_stores(client):
    keys = [s["key"] for s in client.get("/api/stores").json()]
    assert keys == ["woolworths", "coles", "aldi", "costco", "amazon"]


def test_search_sample(client):
    r = client.get("/api/search", params={"q": "vegemite 380g", "mode": "sample"})
    assert r.status_code == 200
    data = r.json()
    assert {s["store"] for s in data["stores"]} == {"woolworths", "coles", "aldi", "costco", "amazon"}
    assert data["best_value"]["store"] == "amazon"
    assert data["groups"] and data["groups"][0]["cheapest_store"] == "amazon"
    assert all(o["source"] == "sample" for o in data["offers"])


def test_search_store_filter(client):
    data = client.get("/api/search", params={"q": "milk", "mode": "sample", "stores": "Coles, aldi"}).json()
    assert {s["store"] for s in data["stores"]} == {"coles", "aldi"}


@pytest.mark.parametrize(
    "params",
    [
        {"q": "a"},
        {},
        {"q": "milk", "mode": "fast"},
        {"q": "milk", "limit": 500},
        {"q": "milk", "stores": "bunnings"},
    ],
)
def test_search_rejects_bad_input(client, params):
    assert client.get("/api/search", params=params).status_code == 422


def test_unknown_store_message_lists_choices(client):
    detail = client.get("/api/search", params={"q": "milk", "stores": "coles,bunnings"}).json()["detail"]
    assert "bunnings" in detail and "woolworths" in detail


def test_barcode_sample(client):
    data = client.get("/api/barcode/2000000000062", params={"mode": "sample"}).json()
    assert data["barcode"] == "2000000000062"
    assert data["barcode_product"] == "Moccona Classic Medium Roast Freeze Dried Instant Coffee 200g"
    assert {o["store"] for o in data["offers"] if o["matched_by"] == "barcode"} == {"woolworths", "coles"}


@pytest.mark.parametrize("code", ["abc", "1234", "123456789012345"])
def test_barcode_rejects_bad_codes(client, code):
    assert client.get(f"/api/barcode/{code}").status_code == 422


def test_barcode_unknown(client):
    data = client.get("/api/barcode/2999999999999", params={"mode": "sample"}).json()
    assert data["offers"] == [] and "not found" in data["message"]


def test_history_sample_is_simulated_and_ends_at_current_price(client):
    points = client.get("/api/history/woolworths/s-ww-010", params={"source": "sample"}).json()
    assert len(points) == 27
    assert points[-1]["price"] == 13.00
    again = client.get("/api/history/woolworths/s-ww-010", params={"source": "sample"}).json()
    assert points == again  # deterministic


def test_history_sample_discounts_suit_the_store(client):
    def lowest_ratio(store, product_id, regular):
        points = client.get(f"/api/history/{store}/{product_id}", params={"source": "sample"}).json()
        return min(p["price"] for p in points) / regular

    assert lowest_ratio("costco", "s-cc-002", 47.99) >= 0.799  # no half-price weeks at Costco (allow cent rounding)
    assert lowest_ratio("woolworths", "s-ww-010", 18.00) >= 0.5


def test_history_unknown_product_is_empty(client):
    assert client.get("/api/history/coles/nope").json() == []


def test_ui_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "PriceScout" in r.text
    assert client.get("/app.js").status_code == 200


# ---- watchlist -----------------------------------------------------------

@pytest.fixture()
def clean_watchlist(client):
    wl = client.app.state.watchlist
    for w in wl.list():
        wl.remove(w.id)
    yield wl


def test_watchlist_add_list_remove(client, clean_watchlist):
    r = client.post("/api/watchlist", json={"query": "full cream milk 2L"})
    assert r.status_code == 201
    watch = r.json()
    assert watch["query"] == "full cream milk 2L" and watch["kind"] == "search" and watch["latest"] is None

    again = client.post("/api/watchlist", json={"query": "Full Cream Milk 2L"}).json()
    assert again["id"] == watch["id"]
    assert [w["id"] for w in client.get("/api/watchlist").json()] == [watch["id"]]

    assert client.delete(f"/api/watchlist/{watch['id']}").status_code == 204
    assert client.delete(f"/api/watchlist/{watch['id']}").status_code == 404
    assert client.get("/api/watchlist").json() == []


def test_watchlist_all_stores_saved_as_all(client, clean_watchlist):
    every = client.post("/api/watchlist", json={"query": "milk", "stores": ["amazon", "aldi", "costco", "coles", "woolworths"]}).json()
    assert every["stores"] is None
    some = client.post("/api/watchlist", json={"query": "milk", "stores": ["Coles", "aldi"]}).json()
    assert some["stores"] == ["coles", "aldi"]


@pytest.mark.parametrize(
    "body",
    [
        {"query": "m"},
        {"query": "milk", "kind": "recipe"},
        {"query": "milk", "stores": ["bunnings"]},
        {"query": "not a barcode", "kind": "barcode"},
    ],
)
def test_watchlist_rejects_bad_input(client, clean_watchlist, body):
    assert client.post("/api/watchlist", json=body).status_code == 422


def test_watchlist_barcode_is_cleaned(client, clean_watchlist):
    w = client.post("/api/watchlist", json={"query": "9310 0720 00282", "kind": "barcode"}).json()
    assert w["query"] == "9310072000282"


def test_watchlist_unknown_id(client, clean_watchlist):
    assert client.post("/api/watchlist/999/check").status_code == 404
    assert client.get("/api/watchlist/999/history").status_code == 404


def test_check_now_records_a_result(client, clean_watchlist, monkeypatch):
    from pricescout.models import Offer
    from pricescout.stores import StoreAdapter
    from pricescout.units import parse_quantity, unit_price_for

    class FakeStore(StoreAdapter):
        key, name, homepage = "woolworths", "Woolworths", "https://example.invalid/"

        async def search(self, query, limit=10):
            return [Offer(store="woolworths", store_product_id="1", name="Woolworths Full Cream Milk 2L",
                          brand="Woolworths", size="2L", price=3.40,
                          unit_price=unit_price_for(3.40, parse_quantity("2L")))]

    service = client.app.state.service
    monkeypatch.setattr(service, "adapters", {"woolworths": FakeStore(min_interval=0)})
    w = client.post("/api/watchlist", json={"query": "full cream milk"}).json()

    checked = client.post(f"/api/watchlist/{w['id']}/check").json()
    assert checked["latest"]["best_store"] == "woolworths"
    assert checked["latest"]["unit_price"] == 1.7 and checked["latest"]["per"] == "1L"
    history = client.get(f"/api/watchlist/{w['id']}/history").json()
    assert len(history) == 1


# ---- basket ----

EXAMPLE_BASKET = ["full cream milk 2L", "tim tam original", "coca-cola 24 x 375ml", "weet-bix", "vegemite 380g"]


def test_basket_sample(client):
    r = client.post("/api/basket", json={"items": EXAMPLE_BASKET, "mode": "sample"})
    assert r.status_code == 200
    data = r.json()
    assert [i["query"] for i in data["items"]] == EXAMPLE_BASKET
    assert data["best_store"] == "woolworths"
    assert data["totals"][0]["store"] == "woolworths" and data["totals"][0]["missing"] == []
    assert data["split"]["stores"] == ["woolworths", "costco"]
    assert data["split"]["saving"] > 0
    coke = data["items"][2]
    assert coke["compare_size"] == "24 x 375mL" and coke["cheapest_store"] == "woolworths"


def test_basket_dedupes_and_accepts_barcodes(client):
    data = client.post("/api/basket", json={
        "items": ["Vegemite  380g", "vegemite 380g", "2000000000062", "  "], "mode": "sample",
    }).json()
    assert [i["query"] for i in data["items"]] == ["Vegemite 380g", "2000000000062"]
    assert data["items"][1]["lines"]  # the barcode was looked up and found


def test_basket_respects_store_choice(client):
    data = client.post("/api/basket", json={"items": ["vegemite"], "mode": "sample", "stores": ["coles", "amazon"]}).json()
    assert {t["store"] for t in data["totals"]} == {"coles", "amazon"}


@pytest.mark.parametrize("body", [
    {"items": []},
    {"items": [" ", "x"]},
    {"items": [f"item {n}" for n in range(16)]},
    {"items": ["a" * 101]},
    {"items": ["milk"], "stores": ["bunnings"]},
    {"items": ["milk"], "mode": "fast"},
])
def test_basket_validation(client, body):
    assert client.post("/api/basket", json=body).status_code == 422


def test_a_full_watchlist_is_a_conflict(client, monkeypatch):
    import pricescout.watchlist as watchlist_module

    monkeypatch.setattr(watchlist_module, "MAX_WATCHES", len(client.get("/api/watchlist").json()))
    r = client.post("/api/watchlist", json={"query": "one search too many"})
    assert r.status_code == 409
    assert r.json()["detail"].startswith("You can track up to")
