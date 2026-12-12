"""Coles: reads the search results JSON that coles.com.au embeds in its page (__NEXT_DATA__)."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote_plus

from ..models import Offer
from ..specials import WEDNESDAY
from ..units import unit_price_for, unit_price_from_measure, parse_quantity
from .base import StoreAdapter, StoreBlockedError, StorePageFormatError

_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


class ColesStore(StoreAdapter):
    key = "coles"
    name = "Coles"
    homepage = "https://www.coles.com.au/"
    notes = (
        "Online prices from the search page. Coles does not publish barcodes there, and its bot "
        "protection often turns away automated requests; Auto mode then shows the last prices seen."
    )
    specials_start = WEDNESDAY

    async def search(self, query: str, limit: int = 10) -> list[Offer]:
        url = f"https://www.coles.com.au/search/products?q={quote_plus(query)}"
        response = await self._request("GET", url)
        return self.parse_html(response.text, limit)

    @classmethod
    def parse_html(cls, html: str, limit: int = 10) -> list[Offer]:
        match = _NEXT_DATA.search(html)
        if not match:
            if "incapsula" in html.lower() or "imperva" in html.lower():
                raise StoreBlockedError("Coles bot protection blocked the request")
            raise StorePageFormatError("Coles page had no embedded search data")
        data = json.loads(match.group(1))
        results = (((data.get("props") or {}).get("pageProps") or {}).get("searchResults") or {}).get("results")
        if results is None:
            raise StorePageFormatError("Coles search data had no results list")
        return cls.parse_results(results, limit)

    @staticmethod
    def parse_results(results: list[dict[str, Any]], limit: int = 10) -> list[Offer]:
        offers: list[Offer] = []
        for p in results:
            if p.get("_type") != "PRODUCT":
                continue
            pricing = p.get("pricing") or {}
            price = pricing.get("now")
            if price is None:
                continue  # not currently sold online
            brand = p.get("brand") or ""
            name = f"{brand} {p.get('name', '')}".strip()
            size = p.get("size")
            was = pricing.get("was") or None

            unit = None
            u = pricing.get("unit") or {}
            if u.get("price") is not None and u.get("ofMeasureUnits"):
                unit = unit_price_from_measure(u["price"], f"{u.get('ofMeasureQuantity') or 1}{u['ofMeasureUnits']}")
            if unit is None:
                unit = unit_price_for(price, parse_quantity(size))

            images = p.get("imageUris") or []
            image = f"https://productimages.coles.com.au/productimages{images[0]['uri']}" if images else None
            product_id = str(p.get("id"))
            offers.append(
                Offer(
                    store="coles",
                    store_product_id=product_id,
                    name=name,
                    brand=brand or None,
                    size=size,
                    price=float(price),
                    was_price=float(was) if was and was > price else None,
                    on_special=pricing.get("promotionType") == "SPECIAL" or bool(was and was > price),
                    special_text=pricing.get("offerDescription"),
                    unit_price=unit,
                    url=f"https://www.coles.com.au/product/{_slug(name + ' ' + (size or ''))}-{product_id}",
                    image_url=image,
                    in_stock=bool(p.get("availability", True)),
                )
            )
            if len(offers) >= limit:
                break
        return offers
