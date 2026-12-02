"""Network behaviour, using httpx.MockTransport instead of the real sites."""

import asyncio
import json
import time

import httpx
import pytest

from pricescout.barcode import lookup_barcode
from pricescout.stores import ColesStore, StoreBlockedError, WoolworthsStore


def use_transport(store, handler):
    store._client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    return store


def run(coro):
    return asyncio.run(coro)


WOOLWORTHS_RESULT = {"Products": [{"Products": [{
    "Stockcode": 1, "DisplayName": "Milk 2L", "PackageSize": "2L", "Price": 3.4, "IsAvailable": True,
}]}]}


def test_woolworths_gets_cookies_then_searches():
    calls = []

    def handler(request: httpx.Request):
        calls.append((request.method, request.url.path))
        if request.method == "GET":
            return httpx.Response(200, text="<html>home</html>", headers={"set-cookie": "bm=1; Path=/"})
        assert json.loads(request.content)["SearchTerm"] == "milk"
        assert request.headers.get("cookie") == "bm=1"
        return httpx.Response(200, json=WOOLWORTHS_RESULT)

    store = use_transport(WoolworthsStore(min_interval=0), handler)
    offers = run(store.search("milk"))
    assert [o.name for o in offers] == ["Milk 2L"]
    assert calls == [("GET", "/"), ("POST", "/apis/ui/Search/products")]


def test_woolworths_refreshes_session_once_when_blocked():
    posts = 0

    def handler(request):
        nonlocal posts
        if request.method == "GET":
            return httpx.Response(200)
        posts += 1
        return httpx.Response(403) if posts == 1 else httpx.Response(200, json=WOOLWORTHS_RESULT)

    store = use_transport(WoolworthsStore(min_interval=0), handler)
    assert len(run(store.search("milk"))) == 1
    assert posts == 2


def test_woolworths_gives_up_after_second_block():
    store = use_transport(WoolworthsStore(min_interval=0), lambda r: httpx.Response(200 if r.method == "GET" else 403))
    with pytest.raises(StoreBlockedError):
        run(store.search("milk"))


@pytest.mark.parametrize("status", [401, 403, 429, 503])
def test_refusals_raise_store_blocked(status):
    store = use_transport(ColesStore(min_interval=0), lambda r: httpx.Response(status))
    with pytest.raises(StoreBlockedError):
        run(store.search("milk"))


def test_server_error_raises_http_error():
    store = use_transport(ColesStore(min_interval=0), lambda r: httpx.Response(500))
    with pytest.raises(httpx.HTTPStatusError):
        run(store.search("milk"))


def test_requests_to_one_store_are_spaced_out():
    store = use_transport(ColesStore(min_interval=0.2), lambda r: httpx.Response(200, text="ok"))

    async def three_requests():
        start = time.monotonic()
        await asyncio.gather(*(store._request("GET", "https://www.coles.com.au/") for _ in range(3)))
        return time.monotonic() - start

    assert run(three_requests()) >= 0.38  # two gaps of 0.2s


def off_transport(payload, status=200):
    return httpx.MockTransport(lambda r: httpx.Response(status, json=payload))


def test_barcode_lookup_found():
    payload = {"status": 1, "product": {"product_name": "Tim Tam Original", "brands": "Arnott's,Campbell", "quantity": "200 g"}}
    product = run(lookup_barcode("9310072000282", transport=off_transport(payload)))
    assert product.brand == "Arnott's"
    assert product.search_query == "Arnott's Tim Tam Original 200 g"


def test_barcode_query_does_not_repeat_brand():
    payload = {"status": 1, "product": {"product_name": "Vegemite Spread", "brands": "Vegemite", "quantity": "380g"}}
    product = run(lookup_barcode("123456789012", transport=off_transport(payload)))
    assert product.search_query == "Vegemite Spread 380g"


@pytest.mark.parametrize("payload, status", [({"status": 0}, 200), ({}, 404), ({"status": 1, "product": {}}, 200)])
def test_barcode_lookup_not_found(payload, status):
    assert run(lookup_barcode("9310072000282", transport=off_transport(payload, status))) is None


def test_barcode_lookup_network_error_returns_none():
    def boom(request):
        raise httpx.ConnectError("offline")

    assert run(lookup_barcode("9310072000282", transport=httpx.MockTransport(boom))) is None
