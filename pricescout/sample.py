"""Offline sample dataset, so the demo works even when a store blocks the scraper.

Prices in data/sample_prices.json are illustrative, not quotes. Sample barcodes use
the GS1 "restricted circulation" range (starting with 2), so they can never be
mistaken for real product barcodes.
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .categories import typed_relevance
from .matching import gtin_key
from .models import DataSource, Offer, PricePoint
from .units import parse_quantity, unit_price_for

DEFAULT_PATH = Path(__file__).parent / "data" / "sample_prices.json"


class SampleCatalog:
    def __init__(self, path: Path = DEFAULT_PATH, min_relevance: float = 0.6) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        self.snapshot_date: str = data.get("snapshot_date", "")
        self._min_relevance = min_relevance
        fetched = datetime.fromisoformat(self.snapshot_date).replace(tzinfo=timezone.utc) if self.snapshot_date else None
        self._offers = [self._to_offer(p, fetched) for p in data["products"]]

    @staticmethod
    def _to_offer(p: dict, fetched: datetime | None) -> Offer:
        price = float(p["price"])
        was = p.get("was_price")
        quantity = parse_quantity(p.get("size")) or parse_quantity(p["name"])
        offer = Offer(
            store=p["store"],
            store_product_id=p["id"],
            name=p["name"],
            brand=p.get("brand"),
            size=p.get("size"),
            price=price,
            was_price=was,
            on_special=bool(was and was > price),
            special_text=p.get("special_text"),
            unit_price=unit_price_for(price, quantity),
            barcode=p.get("barcode"),
            source=DataSource.SAMPLE,
        )
        if fetched:
            offer.fetched_at = fetched
        return offer

    def search(self, store: str, query: str, limit: int = 10) -> list[Offer]:
        scored = [(typed_relevance(query, o), o) for o in self._offers if o.store == store]
        hits = [o for s, o in sorted(scored, key=lambda pair: -pair[0]) if s >= self._min_relevance]
        return [o.model_copy(deep=True) for o in hits[:limit]]

    def find_by_barcode(self, code: str) -> Offer | None:
        key = gtin_key(code)
        if key is None:
            return None
        for offer in self._offers:
            if offer.barcode and gtin_key(offer.barcode) == key:
                return offer
        return None

    def history(self, store: str, product_id: str, weeks: int = 26) -> list[PricePoint]:
        """Synthetic weekly price history for a sample product (deterministic per product)."""
        offer = next((o for o in self._offers if o.store == store and o.store_product_id == product_id), None)
        if offer is None:
            return []
        rng = random.Random(f"{store}:{product_id}")
        regular = offer.was_price or offer.price
        end = offer.fetched_at
        # Half-price weeks are a Woolworths and Coles habit; other stores discount more gently.
        discounts = (0.5, 0.7, 0.75, 0.8) if store in ("woolworths", "coles") else (0.8, 0.85, 0.9)
        points = []
        for week in range(weeks, 0, -1):
            on_special = rng.random() < 0.18
            price = round(regular * rng.choice(discounts), 2) if on_special else regular
            # occasional shelf-price increase in the older half of the history
            if week > weeks // 2 and not on_special and rng.random() < 0.3:
                price = round(regular * 0.95, 2)
            points.append(PricePoint(observed_at=end - timedelta(weeks=week), price=price, on_special=on_special))
        points.append(PricePoint(observed_at=end, price=offer.price, on_special=offer.on_special))
        return points
