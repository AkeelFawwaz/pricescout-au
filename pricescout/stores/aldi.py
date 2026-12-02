"""Aldi: parses the product tiles on aldi.com.au's search results page.

Aldi Australia does not sell groceries online; these are its advertised in-store prices.
"""

from __future__ import annotations

import re
import string
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from ..models import Offer
from ..units import parse_quantity, unit_price_for, unit_price_from_measure
from .base import StoreAdapter, StorePageFormatError

_MONEY = re.compile(r"\$\s*(\d+(?:\.\d{1,2})?)")
_CENTS = re.compile(r"(\d+)\s*c\b")
_COMPARISON = re.compile(r"\$\s*(\d+(?:\.\d+)?)\s*per\s*([\d.]+\s*[a-zA-Z]+)")


def _text(node) -> str | None:
    return node.get_text(" ", strip=True) if node else None


def _prices(text: str) -> list[float]:
    values = [float(v) for v in _MONEY.findall(text)]
    if not values:  # prices under $1 are shown like "89c"
        values = [int(v) / 100 for v in _CENTS.findall(text)]
    return values


class AldiStore(StoreAdapter):
    key = "aldi"
    name = "Aldi"
    homepage = "https://www.aldi.com.au/"
    notes = "In-store prices from the website (Aldi has no online grocery ordering)."

    async def search(self, query: str, limit: int = 10) -> list[Offer]:
        response = await self._request("GET", f"https://www.aldi.com.au/results?q={quote(query)}")
        return self.parse_html(response.text, limit)

    @staticmethod
    def parse_html(html: str, limit: int = 10) -> list[Offer]:
        soup = BeautifulSoup(html, "html.parser")
        tiles = soup.select("div.product-tile")
        if not tiles and "product-grid" not in html and "no results" not in html.lower():
            raise StorePageFormatError("Aldi page had no product tiles")

        offers: list[Offer] = []
        for tile in tiles:
            price_node = tile.select_one('[data-test="product-tile__price"]')
            prices = _prices(_text(price_node) or "")
            if not prices:
                continue
            # A tile on special shows the old and new price; the lower one is what you pay.
            price = min(prices)
            was = max(prices) if len(prices) > 1 and max(prices) > price else None

            brand = _text(tile.select_one('[data-test="product-tile__brandname"]'))
            name = _text(tile.select_one('[data-test="product-tile__name"]')) or tile.get("title") or ""
            size = _text(tile.select_one('[data-test="product-tile__unit-of-measurement"]'))
            # The size field is sometimes a serving size ("100 g" on a 375g pack); trust the
            # pack size in the product name when the two disagree.
            name_qty, size_qty = parse_quantity(name), parse_quantity(size)
            size_is_wrong = bool(
                name_qty and size_qty and name_qty.dimension == size_qty.dimension and not name_qty.same_size(size_qty)
            )
            if size_is_wrong:
                size = None

            unit = None
            comparison = _text(tile.select_one('[data-test="product-tile__comparison-price"]'))
            # A comparison price worked out from a wrong size is wrong too, so skip it then.
            if comparison and not size_is_wrong and (m := _COMPARISON.search(comparison)):
                unit = unit_price_from_measure(float(m.group(1)), m.group(2))
            if unit is None:
                unit = unit_price_for(price, parse_quantity(size) or parse_quantity(name))

            link = tile.select_one("a.product-tile__link") or tile.find("a", href=True)
            href = link.get("href") if link else None
            # Product URLs end in the Aldi article number, e.g. /product/farmdale-full-cream-milk-2l-000000000000398894
            id_match = re.search(r"(\d{6,})/?$", href or "")
            img = tile.select_one("img")

            # "ARNOTT'S" -> "Arnott's" (str.title would give "Arnott'S")
            display_brand = string.capwords(brand.lower()) if brand and brand.isupper() else brand
            offers.append(
                Offer(
                    store="aldi",
                    store_product_id=id_match.group(1).lstrip("0") if id_match else (href or name),
                    name=(
                        f"{display_brand} {name}"
                        if display_brand and not name.lower().startswith(display_brand.lower())
                        else name
                    ),
                    brand=display_brand,
                    size=size,
                    price=price,
                    was_price=was,
                    on_special=was is not None,
                    unit_price=unit,
                    url=urljoin("https://www.aldi.com.au/", href) if href else None,
                    image_url=img.get("src") if img else None,
                )
            )
            if len(offers) >= limit:
                break
        return offers
