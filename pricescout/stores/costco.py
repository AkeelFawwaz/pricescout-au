"""Costco Australia: the product search API behind costco.com.au's online shop.

The API is undocumented and may change. Only items with a public price are returned:
"Business Delivery" items (product codes ending in _BD) hide their price unless you are
signed in with a business membership, so they are skipped.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ..models import Offer
from ..units import parse_quantity, unit_price_for, unit_price_from_measure
from .base import StoreAdapter, StorePageFormatError

BASE = "https://www.costco.com.au"

# Costco's pricePerUnit is inconsistent: "ML" means per 100 mL on some products and per mL or
# per bottle on others. Only these codes checked out, and they are used only when the product
# name has no pack size to work the unit price out from.
_TRUSTED_UNIT_TYPES = {"HG": "100g", "EA": "1 each"}


def _value(node: Any) -> float | None:
    return float(node["value"]) if isinstance(node, dict) and node.get("value") is not None else None


def _image(images: list[dict] | None) -> str | None:
    by_format = {img.get("format"): img.get("url") for img in images or [] if img.get("url")}
    url = by_format.get("product") or by_format.get("results") or next(iter(by_format.values()), None)
    return f"{BASE}{url}" if url and url.startswith("/") else url


class CostcoStore(StoreAdapter):
    key = "costco"
    name = "Costco"
    homepage = "https://www.costco.com.au/"
    notes = "Online shop prices (bulk sizes). Business Delivery items hide their price unless signed in, so they're skipped."

    SEARCH_URL = f"{BASE}/rest/v2/australia/products/search"

    async def search(self, query: str, limit: int = 10) -> list[Offer]:
        # Many results are price-hidden Business Delivery items, so ask for more than we need.
        params = {"query": query, "pageSize": 48, "fields": "FULL", "lang": "en_AU", "curr": "AUD"}
        response = await self._request("GET", self.SEARCH_URL, params=params, headers={"Accept": "application/json"})
        try:
            data = response.json()
        except ValueError as exc:
            raise StorePageFormatError("Costco returned something other than JSON") from exc
        return self.parse_search(data, limit)

    @staticmethod
    def parse_search(data: dict[str, Any], limit: int = 10) -> list[Offer]:
        if "products" not in data:
            raise StorePageFormatError("Costco search response had no products list")
        offers: list[Offer] = []
        seen: set[str] = set()
        for p in data["products"] or []:
            price = _value(p.get("price"))
            if price is None or p.get("hidePriceValue"):
                continue  # Business Delivery or members-only price
            code = str(p.get("code") or "")
            if not code or code in seen:
                continue
            seen.add(code)
            name = (p.get("name") or "").strip()

            base = _value(p.get("basePrice"))
            was = base if base and base > price + 0.005 else None
            special_text = None
            coupon = p.get("couponDiscount") or {}
            if coupon.get("discountValue"):
                special_text = f"Save ${float(coupon['discountValue']):.2f}"
                end = coupon.get("discountEndDate")
                if end:
                    try:
                        special_text += f" until {datetime.fromisoformat(end.replace('Z', '+00:00')):%d %b}"
                    except ValueError:
                        pass
            elif was:
                special_text = f"Save ${was - price:.2f}"

            unit = unit_price_for(price, parse_quantity(name))
            per_unit = _value(p.get("pricePerUnit"))
            measure = _TRUSTED_UNIT_TYPES.get(str(p.get("unitType") or "").upper())
            if unit is None and p.get("hasPricePerUnit") and per_unit is not None and measure:
                unit = unit_price_from_measure(per_unit, measure)

            stock = (p.get("stock") or {}).get("stockLevelStatus")
            url = p.get("url")
            offers.append(
                Offer(
                    store="costco",
                    store_product_id=code,
                    name=name,
                    price=price,
                    was_price=was,
                    on_special=bool(was or coupon.get("discountValue")),
                    special_text=special_text,
                    unit_price=unit,
                    url=f"{BASE}{url}" if url and url.startswith("/") else url,
                    image_url=_image(p.get("images")),
                    in_stock=stock != "outOfStock",
                )
            )
            if len(offers) >= limit:
                break
        return offers
