"""Woolworths: JSON search API used by woolworths.com.au. Includes barcodes."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from ..models import Offer
from ..specials import WEDNESDAY
from ..units import parse_quantity, unit_price_for, unit_price_from_measure
from .base import StoreAdapter, StoreBlockedError, StorePageFormatError


class WoolworthsStore(StoreAdapter):
    key = "woolworths"
    name = "Woolworths"
    homepage = "https://www.woolworths.com.au/"
    notes = "Online prices; specials and barcodes come from the site's search API."
    specials_start = WEDNESDAY

    SEARCH_URL = "https://www.woolworths.com.au/apis/ui/Search/products"

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._session_ready = False

    async def _ensure_session(self) -> None:
        # The API needs the cookies the homepage sets.
        if not self._session_ready:
            await self._request("GET", self.homepage)
            self._session_ready = True

    async def search(self, query: str, limit: int = 10) -> list[Offer]:
        payload = {
            "SearchTerm": query,
            "PageSize": min(max(limit, 1), 36),
            "PageNumber": 1,
            "SortType": "TraderRelevance",
            "Location": f"/shop/search/products?searchTerm={quote(query)}",
            "Filters": [],
        }
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://www.woolworths.com.au",
            "Referer": f"https://www.woolworths.com.au/shop/search/products?searchTerm={quote(query)}",
        }
        await self._ensure_session()
        try:
            response = await self._request("POST", self.SEARCH_URL, json=payload, headers=headers)
        except StoreBlockedError:
            # The cookies may have expired: get fresh ones and try once more.
            self._session_ready = False
            await self._ensure_session()
            response = await self._request("POST", self.SEARCH_URL, json=payload, headers=headers)
        try:
            data = response.json()
        except ValueError as exc:
            raise StorePageFormatError("Woolworths returned something other than JSON") from exc
        return self.parse_search(data, limit)

    @staticmethod
    def parse_search(data: dict[str, Any], limit: int = 10) -> list[Offer]:
        offers: list[Offer] = []
        for bundle in data.get("Products") or []:
            for p in bundle.get("Products") or []:
                price = p.get("Price")
                if price is None or p.get("Stockcode") is None:
                    continue  # unavailable or not a product tile
                was = p.get("WasPrice")
                unit = None
                if p.get("HasCupPrice") and p.get("CupPrice") is not None:
                    unit = unit_price_from_measure(p["CupPrice"], p.get("CupMeasure"))
                # Multi-packs sometimes quote the whole pack as "per 1EA" (e.g. bananas 5 pack
                # at $3.90 / 1EA); recompute from the pack size in that case.
                pack = parse_quantity(p.get("PackageSize"))
                if (
                    unit is not None and unit.dimension == "count" and pack is not None
                    and pack.dimension == "count" and pack.amount > 1 and abs(unit.price - price) < 0.005
                ):
                    unit = unit_price_for(price, pack)
                special_text = None
                centre = p.get("CentreTag") or {}
                if centre.get("TagContentText"):
                    special_text = centre["TagContentText"]
                elif p.get("IsOnSpecial") and was and was > price:
                    special_text = f"Save ${was - price:.2f}"
                stockcode = str(p["Stockcode"])
                offers.append(
                    Offer(
                        store="woolworths",
                        store_product_id=stockcode,
                        name=p.get("DisplayName") or p.get("Name") or "",
                        brand=p.get("Brand"),
                        size=p.get("PackageSize"),
                        price=float(price),
                        was_price=float(was) if was and was > price else None,
                        on_special=bool(p.get("IsOnSpecial")),
                        special_text=special_text,
                        unit_price=unit,
                        barcode=p.get("Barcode"),
                        url=f"https://www.woolworths.com.au/shop/productdetails/{stockcode}/{p.get('UrlFriendlyName') or ''}",
                        image_url=p.get("MediumImageFile"),
                        in_stock=bool(p.get("IsAvailable", True)),
                    )
                )
                if len(offers) >= limit:
                    return offers
        return offers
