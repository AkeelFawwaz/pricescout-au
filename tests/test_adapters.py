"""Each store adapter end to end: the request it sends, and every way a response can go wrong.

test_parsers.py checks the parsers against real response formats. These drive `search()` through
a mock transport, so the request (URL, parameters, headers) is checked too, and cover the edge
cases: odd prices, missing fields, result limits, and pages that aren't what they should be.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from pricescout.stores import AldiStore, AmazonStore, ColesStore, CostcoStore, StoreBlockedError, StorePageFormatError, WoolworthsStore


def mocked(store_class, handler):
    store = store_class(min_interval=0)
    store._client = httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)
    return store


def search(store, query="milk", limit=10):
    return asyncio.run(store.search(query, limit))


def serving(body: str | dict, status: int = 200, seen: list | None = None):
    """A handler that records each request and answers with `body`."""
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if isinstance(body, dict):
            return httpx.Response(status, json=body)
        return httpx.Response(status, text=body)
    return handler


# ---- Aldi ------------------------------------------------------------------------

def aldi_tile(name: str, price: str, href: str = "/product/x-000000000000123456", size: str = "") -> str:
    return f"""
    <div class="product-tile">
      <a class="product-tile__link" href="{href}"></a>
      <div data-test="product-tile__name">{name}</div>
      <div data-test="product-tile__unit-of-measurement">{size}</div>
      <div data-test="product-tile__price">{price}</div>
    </div>"""


def aldi_page(*tiles: str) -> str:
    return f'<html><div class="product-grid">{"".join(tiles)}</div></html>'


def test_aldi_searches_the_results_page():
    seen = []
    store = mocked(AldiStore, serving(aldi_page(aldi_tile("Farmdale Milk 2L", "$3.39")), seen=seen))
    [offer] = search(store, "full cream milk")
    assert str(seen[0].url) == "https://www.aldi.com.au/results?q=full%20cream%20milk"
    assert (offer.name, offer.price, offer.store_product_id) == ("Farmdale Milk 2L", 3.39, "123456")
    assert offer.unit_price.per == "1L" and offer.unit_price.price == pytest.approx(1.695)


def test_aldi_prices_under_a_dollar_are_written_in_cents():
    [offer] = AldiStore.parse_html(aldi_page(aldi_tile("Bananas Each", "89c")))
    assert offer.price == 0.89


def test_aldi_skips_tiles_without_a_price():
    html = aldi_page(aldi_tile("Coming Soon", ""), aldi_tile("Milk 1L", "$1.79", href="/product/m-000000000000000555"))
    assert [o.name for o in AldiStore.parse_html(html)] == ["Milk 1L"]


def test_aldi_stops_at_the_limit():
    tiles = [aldi_tile(f"Item {i} 1L", "$1.00", href=f"/product/i-{i:012d}") for i in range(5)]
    assert len(AldiStore.parse_html(aldi_page(*tiles), limit=3)) == 3


def test_aldi_no_results_page_is_empty_not_an_error():
    assert AldiStore.parse_html("<html><p>Sorry, no results were found.</p></html>") == []


def test_aldi_page_without_tiles_or_grid_has_changed_format():
    with pytest.raises(StorePageFormatError):
        AldiStore.parse_html("<html><main>something new</main></html>")


# ---- Amazon ------------------------------------------------------------------------

def amazon_result(asin: str, title: str | None, *prices: str) -> str:
    heading = f'<h2 class="a-text-normal" aria-label="{title}"></h2>' if title else ""
    spans = "".join(f'<span class="a-price"><span class="a-offscreen">{p}</span></span>' for p in prices)
    return f'<div data-component-type="s-search-result" data-asin="{asin}">{heading}{spans}</div>'


def test_amazon_searches_the_grocery_department():
    seen = []
    store = mocked(AmazonStore, serving(amazon_result("B01", "Nescafe Blend 43 Coffee 500g", "$22.00"), seen=seen))
    [offer] = search(store, "instant coffee")
    assert str(seen[0].url) == "https://www.amazon.com.au/s?k=instant+coffee&i=grocery"
    assert (offer.store_product_id, offer.price, offer.url) == ("B01", 22.0, "https://www.amazon.com.au/dp/B01")


def test_amazon_skips_results_without_a_title_or_a_price():
    html = (amazon_result("B01", None, "$5.00") + amazon_result("B02", "See Options Coffee")
            + amazon_result("B03", "Real Coffee 200g", "$12.00"))
    assert [o.store_product_id for o in AmazonStore.parse_html(html)] == ["B03"]


def test_amazon_uses_the_first_readable_price():
    [offer] = AmazonStore.parse_html(amazon_result("B01", "Tea Bags 100 pack", "Currently unavailable", "$6.50"))
    assert offer.price == 6.5


def test_amazon_stops_at_the_limit():
    html = "".join(amazon_result(f"B{i}", f"Item {i}", "$1.00") for i in range(5))
    assert len(AmazonStore.parse_html(html, limit=2)) == 2


def test_amazon_no_results_page_is_empty():
    assert AmazonStore.parse_html("<html>No results for xyzzy.</html>") == []


def test_amazon_small_page_without_results_is_treated_as_a_block():
    with pytest.raises(StoreBlockedError, match="bot detection"):
        AmazonStore.parse_html("<html><body>Sorry, something went wrong.</body></html>")


def test_amazon_full_size_page_without_results_has_changed_format():
    with pytest.raises(StorePageFormatError):
        AmazonStore.parse_html("<html>" + "x" * 400_000 + "</html>")


# ---- Coles ------------------------------------------------------------------------

def coles_page(results) -> str:
    data = {"props": {"pageProps": {"searchResults": {"results": results}}}}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></html>'


def coles_product(pid: int, name: str, price: float | None, size: str = "2L", unit: dict | None = None) -> dict:
    pricing = {"now": price}
    if unit is not None:
        pricing["unit"] = unit
    return {"_type": "PRODUCT", "id": pid, "brand": "Coles", "name": name, "size": size, "pricing": pricing}


def test_coles_searches_the_search_page():
    seen = []
    store = mocked(ColesStore, serving(coles_page([coles_product(1, "Full Cream Milk", 3.1)]), seen=seen))
    [offer] = search(store, "milk 2L")
    assert str(seen[0].url) == "https://www.coles.com.au/search/products?q=milk+2L"
    assert (offer.name, offer.price, offer.url) == (
        "Coles Full Cream Milk", 3.1, "https://www.coles.com.au/product/coles-full-cream-milk-2l-1")


def test_coles_works_out_the_unit_price_when_the_page_has_none():
    [offer] = ColesStore.parse_html(coles_page([coles_product(1, "Milk", 3.0, size="2L", unit={})]))
    assert (offer.unit_price.per, offer.unit_price.price) == ("1L", 1.5)


def test_coles_skips_banners_and_items_not_sold_online():
    results = [{"_type": "SINGLE_TILE"}, coles_product(1, "Gone", None), coles_product(2, "Milk", 3.0)]
    assert [o.store_product_id for o in ColesStore.parse_html(coles_page(results))] == ["2"]


def test_coles_stops_at_the_limit():
    results = [coles_product(i, f"Item {i}", 1.0) for i in range(5)]
    assert len(ColesStore.parse_html(coles_page(results), limit=4)) == 4


def test_coles_page_without_search_data_has_changed_format():
    with pytest.raises(StorePageFormatError, match="no embedded search data"):
        ColesStore.parse_html("<html><body>A new Coles website</body></html>")


def test_coles_search_data_without_results_has_changed_format():
    page = '<script id="__NEXT_DATA__">{"props": {"pageProps": {}}}</script>'
    with pytest.raises(StorePageFormatError, match="no results list"):
        ColesStore.parse_html(page)


# ---- Costco ------------------------------------------------------------------------

def costco_product(code: str, name: str, price: float, **extra) -> dict:
    return {"code": code, "name": name, "price": {"value": price}, **extra}


def test_costco_searches_the_product_api():
    seen = []
    body = {"products": [costco_product("1", "Kirkland Coffee 1.13kg", 39.99, url="/p/1")]}
    store = mocked(CostcoStore, serving(body, seen=seen))
    [offer] = search(store, "coffee")
    request = seen[0]
    assert request.url.path == "/rest/v2/australia/products/search"
    assert request.url.params["query"] == "coffee" and request.url.params["curr"] == "AUD"
    assert request.headers["accept"] == "application/json"
    assert offer.url == "https://www.costco.com.au/p/1"


def test_costco_answer_that_isnt_json_has_changed_format():
    store = mocked(CostcoStore, serving("<html>maintenance</html>"))
    with pytest.raises(StorePageFormatError, match="other than JSON"):
        search(store)


def test_costco_coupon_with_an_unreadable_end_date_still_shows_the_saving():
    product = costco_product("1", "Tea 100 pack", 10.0, couponDiscount={"discountValue": 2, "discountEndDate": "soon"})
    [offer] = CostcoStore.parse_search({"products": [product]})
    assert offer.special_text == "Save $2.00" and offer.on_special


def test_costco_coupon_end_date_is_shown():
    coupon = {"discountValue": 3, "discountEndDate": "2026-12-24T12:59:59Z"}
    [offer] = CostcoStore.parse_search({"products": [costco_product("1", "Tea", 10.0, couponDiscount=coupon)]})
    assert offer.special_text == "Save $3.00 until 24 Dec"


def test_costco_coupon_without_an_end_date():
    [offer] = CostcoStore.parse_search({"products": [costco_product("1", "Tea", 10.0, couponDiscount={"discountValue": 1.5})]})
    assert offer.special_text == "Save $1.50"


def test_costco_reduced_price_without_a_coupon_shows_the_saving():
    product = costco_product("1", "Olive Oil 3L", 25.0, basePrice={"value": 30.0})
    [offer] = CostcoStore.parse_search({"products": [product]})
    assert (offer.was_price, offer.special_text, offer.on_special) == (30.0, "Save $5.00", True)


def test_costco_stops_at_the_limit_and_skips_repeats():
    products = [costco_product("1", "A", 1.0), costco_product("1", "A again", 1.0)] + [
        costco_product(str(i), f"Item {i}", 1.0) for i in range(2, 8)]
    offers = CostcoStore.parse_search({"products": products}, limit=3)
    assert [o.store_product_id for o in offers] == ["1", "2", "3"]


# ---- Woolworths ------------------------------------------------------------------------

def woolworths_product(code: int, name: str, price: float, **extra) -> dict:
    return {"Products": [{"Stockcode": code, "DisplayName": name, "Price": price, **extra}]}


def woolworths(body, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, text="<html>home</html>")
        return httpx.Response(200, json=body) if isinstance(body, dict) else httpx.Response(200, text=body)
    return mocked(WoolworthsStore, handler)


def test_woolworths_gets_cookies_once_for_several_searches():
    seen = []
    store = woolworths({"Products": [woolworths_product(1, "Milk 2L", 3.4)]}, seen)
    search(store)
    search(store)
    assert seen == ["GET", "POST", "POST"]


def test_woolworths_answer_that_isnt_json_has_changed_format():
    with pytest.raises(StorePageFormatError, match="other than JSON"):
        search(woolworths("<html>Sorry</html>"))


def test_woolworths_special_tag_text_is_shown():
    body = {"Products": [woolworths_product(1, "Tim Tam 200g", 3.0, WasPrice=6.0, IsOnSpecial=True,
                                            CentreTag={"TagContentText": "1/2 Price"})]}
    [offer] = search(woolworths(body))
    assert offer.special_text == "1/2 Price"


def test_woolworths_stops_at_the_limit():
    body = {"Products": [woolworths_product(i, f"Item {i}", 1.0) for i in range(6)]}
    assert len(search(woolworths(body), limit=4)) == 4
