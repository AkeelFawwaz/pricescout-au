"""Store scrapers. To add a store, subclass StoreAdapter and register it here."""

from .aldi import AldiStore
from .amazon import AmazonStore
from .base import StoreAdapter, StoreBlockedError, StorePageFormatError
from .coles import ColesStore
from .costco import CostcoStore
from .woolworths import WoolworthsStore

ALL_STORES: dict[str, type[StoreAdapter]] = {
    cls.key: cls for cls in (WoolworthsStore, ColesStore, AldiStore, CostcoStore, AmazonStore)
}

__all__ = [
    "ALL_STORES",
    "AldiStore",
    "AmazonStore",
    "ColesStore",
    "CostcoStore",
    "StoreAdapter",
    "StoreBlockedError",
    "StorePageFormatError",
    "WoolworthsStore",
]
