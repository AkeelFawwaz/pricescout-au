"""Data shapes shared by the scrapers, the service layer and the API."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

Dimension = Literal["mass", "volume", "count", "sheets"]
Mode = Literal["auto", "live", "sample"]


class DataSource(str, Enum):
    LIVE = "live"
    SAMPLE = "sample"
    CACHED = "cached"  # last prices a live search returned, shown while the store is failing


class UnitPrice(BaseModel):
    """Price normalised to a standard quantity so different pack sizes compare fairly."""

    price: float
    per: str  # "100g", "1L", "each" or "100 sheets"
    dimension: Dimension


Verdict = Literal["no_real_saving", "inflated_was", "lowest", "genuine", "above_usual"]


class PriceInsight(BaseModel):
    """How today's price compares with the listing's own history (see insights.py)."""

    verdict: Verdict
    text: str
    usual: float  # median daily price over the window
    lowest: float
    weeks: int  # length of the history the verdict is based on
    real_saving: float | None = None  # against the usual regular price, for specials
    simulated: bool = False  # based on the sample data's simulated history


class Offer(BaseModel):
    """One product listing at one store."""

    store: str
    store_product_id: str
    name: str
    brand: str | None = None
    size: str | None = None
    price: float
    was_price: float | None = None
    on_special: bool = False
    special_text: str | None = None
    unit_price: UnitPrice | None = None
    barcode: str | None = None
    url: str | None = None
    image_url: str | None = None
    in_stock: bool = True
    source: DataSource = DataSource.LIVE
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    # Filled in by the service layer
    relevance: float = 0.0
    rank: int = 0
    matched_by: Literal["barcode", "name"] | None = None
    category: str | None = None  # product type from the name, e.g. "eggs" (categories.py)
    insight: PriceInsight | None = None


class StoreInfo(BaseModel):
    key: str
    name: str
    homepage: str
    notes: str | None = None


class StoreStatus(BaseModel):
    store: str
    name: str
    status: Literal["ok", "fallback", "error"]
    source: DataSource | None = None
    count: int = 0
    elapsed_ms: int = 0
    error: str | None = None


class ProductGroup(BaseModel):
    """The same product found at two or more stores."""

    name: str
    size: str | None = None
    offers: list[Offer]
    cheapest_store: str
    saving: float  # dearest price minus cheapest price


class SearchResponse(BaseModel):
    query: str
    mode: Mode
    barcode: str | None = None
    barcode_product: str | None = None
    stores: list[StoreStatus]
    offers: list[Offer]
    compare_per: str | None = None
    best_value: Offer | None = None
    cheapest: Offer | None = None
    store_best: list[Offer] = []
    groups: list[ProductGroup] = []
    message: str | None = None
    category: str | None = None  # product type the search asked for, if it named one
    hidden_other_categories: int = 0  # matching listings left out because they're another type


class BasketLine(BaseModel):
    """One store's option for one basket item."""

    store: str
    offer: Offer
    cost: float  # price of the item's compare size at this store's best unit price
    exact_size: bool  # the listing itself is the compare size, not scaled from another pack


class BasketItem(BaseModel):
    query: str
    compare_size: str | None = None  # e.g. "2L"; None when there are no unit prices to scale by
    lines: list[BasketLine] = []  # cheapest first
    cheapest_store: str | None = None
    message: str | None = None


class BasketStoreTotal(BaseModel):
    store: str
    name: str
    total: float  # cost of the items this store has
    found: int
    missing: list[str] = []  # item queries this store doesn't have


class BasketSplit(BaseModel):
    """The cheapest way to buy the whole basket from two stores."""

    stores: list[str]
    total: float
    saving: float | None = None  # against the cheapest single store, if one has everything
    picks: list[str | None]  # store to buy each item from, in item order


class BasketResponse(BaseModel):
    mode: Mode
    items: list[BasketItem]
    totals: list[BasketStoreTotal]  # stores with every item first, then cheapest first
    best_store: str | None = None
    split: BasketSplit | None = None
    stores: list[StoreStatus] = []
    message: str | None = None


class PricePoint(BaseModel):
    observed_at: datetime
    price: float
    on_special: bool = False
