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
    assert keys == ["woolworths", "coles", "aldi", "amazon"]


def test_search_sample(client):
    r = client.get("/api/search", params={"q": "vegemite 380g", "mode": "sample"})
    assert r.status_code == 200
    data = r.json()
    assert {s["store"] for s in data["stores"]} == {"woolworths", "coles", "aldi", "amazon"}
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


def test_history_unknown_product_is_empty(client):
    assert client.get("/api/history/coles/nope").json() == []


def test_ui_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "PriceScout" in r.text
    assert client.get("/app.js").status_code == 200
