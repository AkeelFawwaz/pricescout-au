"""Store scrapers. To add a store, subclass StoreAdapter and register it here."""

from .aldi import AldiStore
from .amazon import AmazonStore
from .base import StoreAdapter, StoreBlockedError, StorePageFormatError
from .coles import ColesStore
from .woolworths import WoolworthsStore

ALL_STORES: dict[str, type[StoreAdapter]] = {
    cls.key: cls for cls in (WoolworthsStore, ColesStore, AldiStore, AmazonStore)
}

__all__ = [
    "ALL_STORES",
    "AldiStore",
    "AmazonStore",
    "ColesStore",
    "StoreAdapter",
    "StoreBlockedError",
    "StorePageFormatError",
    "WoolworthsStore",
]
