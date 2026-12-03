"""Parser tests against trimmed copies of each store's real response format."""

import json

import pytest

from pricescout.stores import AldiStore, AmazonStore, ColesStore, CostcoStore, StoreBlockedError, StorePageFormatError, WoolworthsStore

WOOLWORTHS_JSON = {
    "Products": [
        {"Products": [{
            "Stockcode": 888137, "Barcode": "19300633563025", "CupPrice": 1.7, "CupMeasure": "1L",
            "HasCupPrice": True, "Price": 3.4, "WasPrice": 3.4, "IsOnSpecial": False,
            "Name": "Woolworths Full Cream Milk", "DisplayName": "Woolworths Full Cream Milk 2L",
            "UrlFriendlyName": "woolworths-full-cream-milk", "PackageSize": "2L", "Brand": "Woolworths",
            "MediumImageFile": "https://cdn0.woolworths.media/content/wowproductimages/medium/888137.jpg",
            "IsAvailable": True, "CentreTag": {"TagContentText": None},
        }]},
        {"Products": [{
            "Stockcode": 36059, "Barcode": "9310072000213", "CupPrice": 1.5, "CupMeasure": "100G",
            "HasCupPrice": True, "Price": 3.0, "WasPrice": 6.0, "IsOnSpecial": True,
            "DisplayName": "Arnott's Tim Tam Original 200g", "UrlFriendlyName": "arnott-s-tim-tam",
            "PackageSize": "200g", "Brand": "Arnott's", "IsAvailable": True, "CentreTag": {},
        }]},
        {"Products": [{"Stockcode": 1, "Price": None, "DisplayName": "Unavailable thing"}]},
        {"Products": [{
            "Stockcode": 777, "DisplayName": "Bananas Kids 5 pack", "PackageSize": "5 pack", "Price": 3.9,
            "HasCupPrice": True, "CupPrice": 3.9, "CupMeasure": "1EA", "IsAvailable": True,
        }]},
        {"Products": [{
            "Stockcode": 888, "DisplayName": "Quilton White 3 Ply Toilet Paper 24 pack", "PackageSize": "24 pack",
            "Price": 13.8, "HasCupPrice": True, "CupPrice": 0.32, "CupMeasure": "100 sheets", "IsAvailable": True,
        }]},
    ]
}


def test_woolworths_parse():
    offers = WoolworthsStore.parse_search(WOOLWORTHS_JSON)
    assert len(offers) == 4
    milk, timtam, bananas, toilet_paper = offers
    # "$3.90 / 1EA" on a 5 pack is really the pack price; unit price is per banana
    assert (bananas.unit_price.price, bananas.unit_price.per) == (0.78, "each")
    assert (toilet_paper.unit_price.price, toilet_paper.unit_price.per) == (0.32, "100 sheets")
    assert milk.price == 3.4 and milk.was_price is None and not milk.on_special
    assert milk.barcode == "19300633563025"
    assert milk.unit_price.price == 1.7 and milk.unit_price.per == "1L"
    assert milk.url.endswith("/888137/woolworths-full-cream-milk")
    assert timtam.on_special and timtam.was_price == 6.0
    assert timtam.special_text == "Save $3.00"


COLES_RESULTS = [
    {"_type": "SINGLE_TILE", "id": "banner"},
    {
        "_type": "PRODUCT", "id": 8150288, "name": "Full Cream Milk", "brand": "Coles", "size": "3L",
        "availability": True, "imageUris": [{"uri": "/8/8150288.jpg"}],
        "pricing": {"now": 4.95, "was": 0, "unit": {"price": 1.65, "ofMeasureQuantity": 1, "ofMeasureUnits": "l"},
                    "promotionType": None, "offerDescription": None},
    },
    {
        "_type": "PRODUCT", "id": 123, "name": "Tim Tam Original", "brand": "Arnott's", "size": "200g",
        "pricing": {"now": 6, "was": 0, "unit": {"price": 3, "ofMeasureQuantity": 100, "ofMeasureUnits": "g"},
                    "promotionType": "SPECIAL", "offerDescription": "Pick any 2 for $8"},
    },
    {"_type": "PRODUCT", "id": 999, "name": "Not sold online", "brand": "X", "pricing": None},
]


def test_coles_parse_next_data():
    html = (
        '<html><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps({"props": {"pageProps": {"searchResults": {"results": COLES_RESULTS}}}})
        + "</script></html>"
    )
    offers = ColesStore.parse_html(html)
    assert [o.store_product_id for o in offers] == ["8150288", "123"]
    milk, timtam = offers
    assert milk.name == "Coles Full Cream Milk"
    assert milk.unit_price.price == 1.65 and milk.unit_price.per == "1L"
    assert milk.url == "https://www.coles.com.au/product/coles-full-cream-milk-3l-8150288"
    assert milk.image_url == "https://productimages.coles.com.au/productimages/8/8150288.jpg"
    assert timtam.on_special and timtam.special_text == "Pick any 2 for $8"
    assert timtam.unit_price.price == 3.0 and timtam.unit_price.per == "100g"


def test_coles_blocked_page():
    with pytest.raises(StoreBlockedError):
        ColesStore.parse_html("<html>Request unsuccessful. Incapsula incident ID</html>")


ALDI_HTML = """
<div class="product-grid">
<div id="product-tile-000000000000398894" class="product-teaser-item"><div class="product-tile" data-test="product-tile" title="Full Cream Milk 2L">
<a href="/product/farmdale-full-cream-milk-2l-000000000000398894" class="base-link product-tile__link">
<div class="product-tile__image-container"><img class="base-image" src="https://dm.apac.cms.aldi.cx/milk.jpg" alt=""></div>
<div class="product-tile__brandname" data-test="product-tile__brandname"><p>FARMDALE</p></div>
<div class="product-tile__name" data-test="product-tile__name"><p>Full Cream Milk 2L</p></div>
<div class="product-tile__selling-size-and-comparison">
<div data-test="product-tile__unit-of-measurement" class="product-tile__unit-of-measurement"><p>2 l</p></div>
<div data-test="product-tile__comparison-price" class="product-tile__comparison-price"><p>($1.70 per 1 L)</p></div></div>
<div class="base-price base-price--product-tile" data-test="product-tile__price"><span class="base-price__regular"><span>$3.39</span></span></div>
</a></div></div>
<div id="product-tile-000000000000111111" class="product-teaser-item"><div class="product-tile" data-test="product-tile">
<a href="/product/choceur-dark-chocolate-200g-000000000000111111" class="base-link product-tile__link">
<div data-test="product-tile__brandname"><p>ARNOTT'S</p></div>
<div data-test="product-tile__name"><p>Dark Chocolate 200g</p></div>
<div data-test="product-tile__unit-of-measurement"><p>200 g</p></div>
<div data-test="product-tile__price"><span class="base-price__was">$4.99</span><span class="base-price__sale">$3.49</span></div>
</a></div></div>
<div class="product-teaser-item"><div class="product-tile" data-test="product-tile">
<a href="/product/sorbent-toilet-paper-000000000000222222" class="base-link product-tile__link">
<div data-test="product-tile__brandname"><p>SORBENT</p></div>
<div data-test="product-tile__name"><p>Sorbent Toilet Paper 3 Ply 32 Pack</p></div>
<div data-test="product-tile__unit-of-measurement"><p>5,760 sheets</p></div>
<div data-test="product-tile__price"><span>$13.49</span></div>
</a></div></div>
<div class="product-teaser-item"><div class="product-tile" data-test="product-tile">
<a href="/product/cucina-egg-pappardelle-000000000000333333" class="base-link product-tile__link">
<div data-test="product-tile__brandname"><p>CUCINA</p></div>
<div data-test="product-tile__name"><p>Free Range Egg Pappardelle 375g</p></div>
<div data-test="product-tile__unit-of-measurement"><p>100 g</p></div>
<div data-test="product-tile__comparison-price"><p>($4.49 per 100 g)</p></div>
<div data-test="product-tile__price"><span>$4.49</span></div>
</a></div></div>
</div>
"""


def test_aldi_parse_tiles():
    offers = AldiStore.parse_html(ALDI_HTML)
    assert len(offers) == 4
    milk, choc, paper, pasta = offers
    assert paper.name == "Sorbent Toilet Paper 3 Ply 32 Pack"  # brand not repeated
    assert paper.unit_price.per == "100 sheets" and paper.unit_price.price == pytest.approx(0.2342, abs=1e-4)
    assert pasta.size is None  # "100 g" contradicts the 375g in the name
    assert pasta.unit_price.price == pytest.approx(1.1973, abs=1e-4)
    assert milk.name == "Farmdale Full Cream Milk 2L" and milk.brand == "Farmdale"
    assert milk.price == 3.39 and milk.store_product_id == "398894"
    assert milk.unit_price.price == 1.7 and milk.unit_price.per == "1L"
    assert milk.url == "https://www.aldi.com.au/product/farmdale-full-cream-milk-2l-000000000000398894"
    assert choc.brand == "Arnott's"
    assert choc.price == 3.49 and choc.was_price == 4.99 and choc.on_special
    assert choc.unit_price.price == pytest.approx(1.745)


AMAZON_HTML = """
<div data-component-type="s-search-result" data-asin="B0FHVFN7VT">
  <img class="s-image" src="https://m.media-amazon.com/images/I/timtam.jpg">
  <a class="a-link-normal" href="/Arnotts-Chocolate-Biscuits/dp/B0FHVFN7VT/ref=sr_1_1">
    <h2 aria-label="Arnotts Tim Tam Chocolate Biscuits Family Pack, 365g (Pack of 2)"><span>Arnotts Tim Tam Chocolate Biscuits Family Pack, 365g (Pack of 2)</span></h2></a>
  <span class="a-price" data-a-size="l"><span class="a-offscreen">$12.80</span><span aria-hidden="true">$12.80</span></span>
  <span class="a-size-base a-color-secondary">(<span class="a-price a-text-price" data-a-size="b"><span class="a-offscreen">$1.75</span></span>/100 g)</span>
  <span class="a-price a-text-price" data-a-strike="true"><span class="a-offscreen">$15.00</span></span>
</div>
<div data-component-type="s-search-result" data-asin="B00IZ4X1EU">
  <h2 class="a-size-mini s-line-clamp-1"><span>Arnott</span></h2>
  <h2 aria-label="Tim Tam Original 7.1 oz (200 g), Set of 3" class="a-size-base-plus a-text-normal"><span>Tim Tam Original</span></h2>
  <span class="a-price"><span class="a-offscreen">$1,299.00</span></span>
</div>
<div data-component-type="s-search-result" data-asin=""></div>
<div data-component-type="s-search-result" data-asin="B000NOPRICE"><h2><span>Something with no price</span></h2></div>
"""


def test_amazon_parse_results():
    offers = AmazonStore.parse_html(AMAZON_HTML)
    assert len(offers) == 2
    o, split = offers
    assert split.name == "Arnott Tim Tam Original 7.1 oz (200 g), Set of 3"
    assert split.price == 1299.00
    assert o.store_product_id == "B0FHVFN7VT"
    assert o.price == 12.80 and o.was_price == 15.00 and o.on_special
    assert o.unit_price.per == "100g" and o.unit_price.price == pytest.approx(1.7534, abs=1e-4)
    assert o.url == "https://www.amazon.com.au/dp/B0FHVFN7VT"


def test_amazon_captcha_is_blocked():
    with pytest.raises(StoreBlockedError):
        AmazonStore.parse_html("<html><form action='/errors/validateCaptcha'>Enter the characters (captcha)</form></html>")


def _costco_price(value):
    return {"currencyIso": "AUD", "formattedValue": f"${value:,.2f}", "priceType": "BUY", "value": value}


COSTCO_JSON = {
    "pagination": {"totalResults": 6},
    "products": [
        {   # Business Delivery: no public price
            "code": "107563_BD", "name": "Arnott's Tim Tam 6 x 200g", "hidePriceValue": False,
            "hasPricePerUnit": False, "stock": {"stockLevelStatus": "inStock"},
            "url": "/Business-Delivery/Nuts-Snacks-Confectionery/Chocolates/Arnotts-Tim-Tam-6-x-200g/p/107563_BD",
        },
        {
            "code": "276040", "name": "Arnott's Tim Tam Original Gift Pouch 720g",
            "price": _costco_price(21.99), "basePrice": _costco_price(21.99), "hidePriceValue": False,
            "hasPricePerUnit": True, "pricePerUnit": _costco_price(3.06), "unitType": "HG",
            "couponDiscount": {"discountType": "default", "hideDiscountCalculation": False},
            "stock": {"stockLevelStatus": "inStock"},
            "url": "/c/Arnotts-Tim-Tam-Original-Gift-Pouch-720g/p/276040",
            "images": [
                {"format": "thumbnail", "url": "/medias/thumb.jpg"},
                {"format": "product", "url": "/medias/product.jpg"},
            ],
        },
        {   # duplicate of the one above
            "code": "276040", "name": "Arnott's Tim Tam Original Gift Pouch 720g", "price": _costco_price(21.99),
        },
        {   # on special, with a coupon end date
            "code": "1200", "name": "Viva Paper Towel Double Roll 12 x 120 Sheets",
            "price": _costco_price(21.48), "basePrice": _costco_price(27.98),
            "couponDiscount": {"discountValue": 6.5, "discountEndDate": "2026-12-20T12:59:59.999Z"},
            "stock": {"stockLevelStatus": "outOfStock"}, "url": "/c/viva/p/1200",
        },
        {   # Costco's "ML" per-unit figure is unreliable; the size in the name wins
            "code": "2", "name": "Palmolive Luminous Oils Shower Gel 3x750ml", "price": _costco_price(24.99),
            "hasPricePerUnit": True, "pricePerUnit": _costco_price(8.33), "unitType": "ML",
        },
        {   # no size in the name: fall back to a trusted per-unit code
            "code": "3", "name": "Kirkland Signature Mixed Nuts", "price": _costco_price(29.99),
            "hasPricePerUnit": True, "pricePerUnit": _costco_price(2.0), "unitType": "HG",
        },
        {   # price hidden for members
            "code": "4", "name": "Members only TV", "price": _costco_price(999.0), "hidePriceValue": True,
        },
    ],
}


def test_costco_parse_search():
    offers = CostcoStore.parse_search(COSTCO_JSON)
    assert [o.store_product_id for o in offers] == ["276040", "1200", "2", "3"]
    timtam, towel, gel, nuts = offers

    assert timtam.price == 21.99 and not timtam.on_special and timtam.was_price is None
    assert timtam.unit_price.per == "100g" and timtam.unit_price.price == pytest.approx(3.0542, abs=1e-4)
    assert timtam.url == "https://www.costco.com.au/c/Arnotts-Tim-Tam-Original-Gift-Pouch-720g/p/276040"
    assert timtam.image_url == "https://www.costco.com.au/medias/product.jpg"

    assert towel.on_special and towel.was_price == 27.98
    assert towel.special_text == "Save $6.50 until 20 Dec"
    assert towel.unit_price.per == "100 sheets" and towel.unit_price.price == pytest.approx(1.4917, abs=1e-4)
    assert not towel.in_stock

    assert gel.unit_price.per == "1L" and gel.unit_price.price == pytest.approx(11.1067, abs=1e-4)
    assert (nuts.unit_price.price, nuts.unit_price.per) == (2.0, "100g")


def test_costco_unexpected_response():
    with pytest.raises(StorePageFormatError):
        CostcoStore.parse_search({"error": "something changed"})
