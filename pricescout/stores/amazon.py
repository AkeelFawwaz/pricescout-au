"""Amazon Australia: parses amazon.com.au search results.

Amazon's conditions of use prohibit automated scraping, and the site often answers
with a captcha. For anything beyond personal experimentation, use the Amazon
Product Advertising API instead (it needs an Associates account). Turn this
adapter off by leaving "amazon" out of PRICESCOUT_STORES.
"""

from __future__ import annotations

import re
from urllib.parse import quote_plus

from bs4 import BeautifulSoup

from ..models import Offer
from ..units import parse_quantity, unit_price_for
from .base import StoreAdapter, StoreBlockedError, StorePageFormatError

_MONEY = re.compile(r"\$\s*([\d,]+(?:\.\d{1,2})?)")


def _money(text: str | None) -> float | None:
    m = _MONEY.search(text or "")
    return float(m.group(1).replace(",", "")) if m else None


class AmazonStore(StoreAdapter):
    key = "amazon"
    name = "Amazon AU"
    homepage = "https://www.amazon.com.au/"
    notes = "Scraping is against Amazon's terms and is often captcha-blocked; prefer the Product Advertising API."

    def __init__(self, **kwargs) -> None:
        kwargs.setdefault("min_interval", 3.0)
        super().__init__(**kwargs)

    async def search(self, query: str, limit: int = 10) -> list[Offer]:
        # i=grocery limits results to the Grocery department (otherwise "bananas" finds toy bananas).
        response = await self._request("GET", f"https://www.amazon.com.au/s?k={quote_plus(query)}&i=grocery")
        return self.parse_html(response.text, limit)

    @staticmethod
    def parse_html(html: str, limit: int = 10) -> list[Offer]:
        soup = BeautifulSoup(html, "html.parser")
        results = soup.select('div[data-component-type="s-search-result"]')
        if not results:
            lowered = html.lower()
            if "captcha" in lowered or "api-services-support@amazon.com" in lowered:
                raise StoreBlockedError("Amazon asked for a captcha")
            if "no results for" in lowered:
                return []
            if len(html) < 400_000:
                # Amazon sometimes answers bots with a stripped-down page that has no results.
                raise StoreBlockedError("Amazon served a page without results (likely bot detection)")
            raise StorePageFormatError("Amazon page had no search results")

        offers: list[Offer] = []
        for r in results:
            asin = r.get("data-asin")
            if not asin:
                continue
            # Some layouts put the brand in a small <h2> above the title <h2>.
            headings = r.select("h2")
            title_h2 = r.select_one("h2.a-text-normal") or (headings[-1] if headings else None)
            title = (title_h2.get("aria-label") or title_h2.get_text(" ", strip=True)) if title_h2 else None
            if not title:
                continue
            brand_h2 = r.select_one("h2.a-size-mini")
            brand = brand_h2.get_text(" ", strip=True) if brand_h2 and brand_h2 is not title_h2 else None
            if brand and brand.lower() not in title.lower():
                title = f"{brand} {title}"
            # The main price is the first a-price that is neither a struck-out "was"
            # price nor the small unit price shown in brackets.
            price = None
            for node in r.select("span.a-price:not(.a-text-price) span.a-offscreen"):
                price = _money(node.get_text())
                if price is not None:
                    break
            if price is None:
                continue  # no buy-box price (e.g. "see options")
            was_node = r.select_one('span.a-price[data-a-strike="true"] span.a-offscreen')
            was = _money(was_node.get_text()) if was_node else None
            img = r.select_one("img.s-image")
            offers.append(
                Offer(
                    store="amazon",
                    store_product_id=asin,
                    name=title,
                    price=price,
                    was_price=was if was and was > price else None,
                    on_special=bool(was and was > price),
                    unit_price=unit_price_for(price, parse_quantity(title)),
                    url=f"https://www.amazon.com.au/dp/{asin}",
                    image_url=img.get("src") if img else None,
                )
            )
            if len(offers) >= limit:
                break
        return offers
