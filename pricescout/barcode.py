"""Barcode -> product name, using the free Open Food Facts database."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import httpx

from . import __version__

log = logging.getLogger(__name__)

OFF_URL = "https://world.openfoodfacts.org/api/v2/product/{code}.json"
# Open Food Facts asks API clients to identify themselves.
USER_AGENT = f"PriceScoutAU/{__version__} (portfolio project)"


@dataclass
class BarcodeProduct:
    code: str
    name: str
    brand: str | None
    quantity: str | None

    @property
    def search_query(self) -> str:
        brand = self.brand or ""
        name = self.name
        # avoid "Arnott's Arnott's Tim Tam" when the name already starts with the brand
        if brand and name.lower().startswith(brand.lower()):
            brand = ""
        return " ".join(part for part in (brand, name, self.quantity or "") if part).strip()


def clean_barcode(code: str) -> str | None:
    digits = re.sub(r"\D", "", code)
    return digits if 8 <= len(digits) <= 14 else None


async def lookup_barcode(
    code: str, timeout: float = 8.0, transport: httpx.AsyncBaseTransport | None = None
) -> BarcodeProduct | None:
    try:
        async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent": USER_AGENT}, transport=transport) as client:
            response = await client.get(
                OFF_URL.format(code=code), params={"fields": "product_name,brands,quantity"}
            )
        if response.status_code != 200:
            return None
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.info("Open Food Facts lookup failed for %s: %s", code, exc)
        return None
    if data.get("status") != 1:
        return None
    product = data.get("product") or {}
    name = (product.get("product_name") or "").strip()
    if not name:
        return None
    brand = (product.get("brands") or "").split(",")[0].strip() or None
    return BarcodeProduct(code=code, name=name, brand=brand, quantity=(product.get("quantity") or "").strip() or None)
