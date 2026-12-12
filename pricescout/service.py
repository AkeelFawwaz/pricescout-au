"""Search every store at once, fall back to sample data, and work out the cheapest option."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timedelta, timezone

import httpx

from .barcode import BarcodeProduct, clean_barcode, lookup_barcode
from .basket import MAX_ITEMS as MAX_BASKET_ITEMS, compare_basket
from .categories import categorise, typed_relevance
from .config import Settings
from .history import PriceHistory
from .insights import assess
from .matching import dominant_dimension, gtin_key, group_offers, normalise
from .models import (
    BasketResponse, DataSource, Mode, Offer, PriceInsight, PricePoint, SearchResponse, StoreInfo, StoreStatus,
)
from .sample import SampleCatalog
from .specials import still_current
from .stores import ALL_STORES, StoreAdapter, StoreBlockedError, StorePageFormatError

log = logging.getLogger(__name__)


def describe_error(exc: BaseException) -> str:
    if isinstance(exc, StoreBlockedError):
        return str(exc)
    if isinstance(exc, (asyncio.TimeoutError, httpx.TimeoutException)):
        return "timed out"
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.HTTPError):
        return f"network error ({type(exc).__name__})"
    if isinstance(exc, StorePageFormatError):
        return f"page format changed: {exc}"
    return f"could not read results ({type(exc).__name__})"


class StoreCoolingDown(StoreBlockedError):
    """Not asked at all: the store blocked us recently and its cool-down hasn't finished."""


class PriceService:
    RELEVANCE_WINDOW = 0.3

    def __init__(
        self,
        adapters: dict[str, StoreAdapter],
        catalog: SampleCatalog,
        history: PriceHistory,
        cache_ttl: float = 900,
        store_timeout: float = 25,
        min_relevance: float = 0.6,
        block_cooldown: float = 600,
        max_block_cooldown: float = 7200,
        last_seen_days: float = 14,
    ) -> None:
        self.adapters = adapters
        self.catalog = catalog
        self.history = history
        self._cache_ttl = cache_ttl
        self._store_timeout = store_timeout
        self._min_relevance = min_relevance
        self._cache: dict[tuple[str, str, int], tuple[float, list[Offer]]] = {}
        # A store that blocks us is left alone for a while (doubling on repeat blocks) rather than
        # asked again on every search: it's politer, and searches don't wait on a known failure.
        self._block_cooldown = block_cooldown
        self._max_block_cooldown = max_block_cooldown
        self._blocked_until: dict[str, float] = {}
        self._block_streak: dict[str, int] = {}
        self._last_seen_days = last_seen_days

    def stores(self) -> list[StoreInfo]:
        return [a.info for a in self.adapters.values()]

    # ---- searching -------------------------------------------------------

    def _check_cooldown(self, adapter: StoreAdapter) -> None:
        remaining = self._blocked_until.get(adapter.key, 0) - time.monotonic()
        if remaining > 0:
            until = datetime.now().astimezone() + timedelta(seconds=remaining)
            raise StoreCoolingDown(f"{adapter.name} blocked recent requests; trying again after {until:%H:%M}")

    def _start_cooldown(self, key: str) -> None:
        streak = self._block_streak.get(key, 0) + 1
        self._block_streak[key] = streak
        delay = min(self._block_cooldown * 2 ** (streak - 1), self._max_block_cooldown)
        self._blocked_until[key] = time.monotonic() + delay

    def clear_cooldown(self, keys: set[str]) -> None:
        """Allow the next search to try these stores again (a repeat block still doubles the wait)."""
        for key in keys:
            self._blocked_until.pop(key, None)

    def _last_seen(self, key: str, query: str, limit: int) -> list[Offer]:
        """Recent real prices from this store that match the query, newest listing per product.

        A listing saved while on special is left out once that special has ended: its price
        after the special isn't known.
        """
        now = datetime.now(timezone.utc)
        week_starts = self.adapters[key].specials_start
        current = [o for o in self.history.last_seen(key, now - timedelta(days=self._last_seen_days))
                   if still_current(o, now, week_starts)]
        scored = [(typed_relevance(query, o), o) for o in current]
        matches = sorted((pair for pair in scored if pair[0] >= self._min_relevance), key=lambda pair: -pair[0])
        return [o for _, o in matches[:limit]]

    async def _live_search(self, adapter: StoreAdapter, query: str, limit: int) -> list[Offer]:
        key = (adapter.key, normalise(query), limit)
        cached = self._cache.get(key)
        if cached and cached[0] > time.monotonic():
            return [o.model_copy(deep=True) for o in cached[1]]
        offers = await asyncio.wait_for(adapter.search(query, limit), self._store_timeout)
        self._cache[key] = (time.monotonic() + self._cache_ttl, offers)
        return [o.model_copy(deep=True) for o in offers]

    async def _search_store(self, key: str, query: str, mode: Mode, limit: int) -> tuple[StoreStatus, list[Offer]]:
        adapter = self.adapters[key]
        started = time.perf_counter()

        def status(**kw) -> StoreStatus:
            return StoreStatus(store=key, name=adapter.name, elapsed_ms=int((time.perf_counter() - started) * 1000), **kw)

        if mode == "sample":
            offers = self.catalog.search(key, query, limit)
            return status(status="ok", source=DataSource.SAMPLE, count=len(offers)), offers
        try:
            self._check_cooldown(adapter)
            offers = await self._live_search(adapter, query, limit)
            self._block_streak.pop(key, None)
            return status(status="ok", source=DataSource.LIVE, count=len(offers)), offers
        except Exception as exc:  # one broken store must not break the whole search
            message = describe_error(exc)
            if isinstance(exc, StoreBlockedError) and not isinstance(exc, StoreCoolingDown):
                self._start_cooldown(key)
            if isinstance(exc, StoreCoolingDown):
                log.info("%s skipped for %r: %s", adapter.name, query, message)
            else:
                log.warning("%s live search failed for %r: %s", adapter.name, query, message, exc_info=not isinstance(exc, (StoreBlockedError, httpx.HTTPError, asyncio.TimeoutError)))
            if mode == "auto":
                # Prefer the real prices this store last showed us over illustrative sample data.
                seen = self._last_seen(key, query, limit)
                if seen:
                    return status(status="fallback", source=DataSource.CACHED, count=len(seen), error=message), seen
                offers = self.catalog.search(key, query, limit)
                return status(status="fallback", source=DataSource.SAMPLE, count=len(offers), error=message), offers
            return status(status="error", error=message), []

    async def search(
        self, query: str, mode: Mode = "auto", stores: list[str] | None = None, limit: int = 10
    ) -> SearchResponse:
        keys = [k for k in (stores or list(self.adapters)) if k in self.adapters]
        results = await asyncio.gather(*(self._search_store(k, query, mode, limit) for k in keys))

        # A search that names a product type ("free range eggs") only wants that type, not egg
        # pasta or Easter eggs. Listings whose type can't be told from the name are kept.
        category = categorise(query)

        statuses: list[StoreStatus] = []
        offers: list[Offer] = []
        for store_status, store_offers in results:
            statuses.append(store_status)
            for rank, offer in enumerate(store_offers):
                offer.rank = rank
                offer.category = categorise(offer.name)
                offer.relevance = typed_relevance(query, offer)
                offer.matched_by = "name"
                offers.append(offer)

        self.history.record([o for o in offers if o.source == DataSource.LIVE])
        hidden = 0
        # Only when that type was found at all: "chocolate" with only chocolate biscuits in the
        # results should show the biscuits rather than nothing.
        if category and any(o.category == category for o in offers):
            other = [o for o in offers if o.category not in (None, category)]
            hidden = sum(1 for o in other if o.relevance >= self._min_relevance)
            offers = [o for o in offers if o.category in (None, category)]
        # Keep results close to the best match: when some listings match every search word,
        # drop ones that only match half (e.g. other brands' coffee when searching "moccona coffee").
        top = max((o.relevance for o in offers), default=0.0)
        floor = max(self._min_relevance, top - self.RELEVANCE_WINDOW)
        relevant = [o for o in offers if o.relevance >= floor]
        for o in relevant:
            o.insight = self.price_insight(o)
        response = self.summarise(query, mode, statuses, relevant)
        response.category, response.hidden_other_categories = category, hidden
        return response

    def summarise(self, query: str, mode: Mode, statuses: list[StoreStatus], offers: list[Offer]) -> SearchResponse:
        dimension = dominant_dimension(offers)
        comparable = [o for o in offers if o.in_stock and o.unit_price and o.unit_price.dimension == dimension]
        best_value = min(comparable, key=lambda o: o.unit_price.price, default=None)  # type: ignore[union-attr]
        # Lowest shelf price among the comparable listings, so a 95g tin of "salmon in olive oil"
        # can't win a search for olive oil.
        cheapest = min(comparable or [o for o in offers if o.in_stock], key=lambda o: o.price, default=None)

        store_best: dict[str, Offer] = {}
        for o in comparable:
            if o.store not in store_best or o.unit_price.price < store_best[o.store].unit_price.price:  # type: ignore[union-attr]
                store_best[o.store] = o

        def sort_key(o: Offer) -> tuple:
            same_unit = o.unit_price is not None and o.unit_price.dimension == dimension
            return (not same_unit, o.unit_price.price if same_unit else o.price)  # type: ignore[union-attr]

        message = None
        if not offers:
            message = "No matching products found."
        return SearchResponse(
            query=query,
            mode=mode,
            stores=statuses,
            offers=sorted(offers, key=sort_key),
            compare_per=best_value.unit_price.per if best_value and best_value.unit_price else None,
            best_value=best_value,
            cheapest=cheapest,
            store_best=sorted(store_best.values(), key=lambda o: o.unit_price.price),  # type: ignore[union-attr]
            groups=group_offers(offers),
            message=message,
        )

    async def search_barcode(
        self, code: str, mode: Mode = "auto", stores: list[str] | None = None, limit: int = 10
    ) -> SearchResponse:
        """Find a barcode's product name, search every store for it, and flag exact barcode matches."""
        product: BarcodeProduct | None = None
        if mode != "sample":
            product = await lookup_barcode(code)
        if product is None:
            sample = self.catalog.find_by_barcode(code)
            if sample:
                size = sample.size if sample.size and sample.size.lower() not in sample.name.lower() else None
                product = BarcodeProduct(code=code, name=sample.name, brand=None, quantity=size)
        if product is None:
            return SearchResponse(
                query=code, mode=mode, barcode=code, stores=[], offers=[],
                message="Barcode not found in Open Food Facts or the sample data. Try searching by name.",
            )

        response = await self.search(product.search_query, mode, stores, limit)
        key = gtin_key(code)
        for offer in response.offers:
            if offer.barcode and gtin_key(offer.barcode) == key:
                offer.matched_by = "barcode"
                offer.relevance = 1.0
        response.barcode = code
        response.barcode_product = product.search_query
        return response

    # ---- basket ----------------------------------------------------------

    async def basket(self, items: list[str], mode: Mode = "auto", stores: list[str] | None = None) -> BasketResponse:
        """Price a shopping list at every store. Items can be product names or barcodes."""
        def as_barcode(text: str) -> str | None:
            return clean_barcode(text) if re.fullmatch(r"[\d\s-]+", text) else None

        queries: list[str] = []
        seen: set[str] = set()
        for item in items:
            text = " ".join(item.split())
            key = as_barcode(text) or normalise(text)
            if len(text) >= 2 and key not in seen:
                seen.add(key)
                queries.append(text)
        queries = queries[:MAX_BASKET_ITEMS]

        async def one(query: str) -> SearchResponse:
            code = as_barcode(query)
            return await (self.search_barcode(code, mode, stores) if code else self.search(query, mode, stores))

        responses = await asyncio.gather(*(one(q) for q in queries))
        names = {k: a.name for k, a in self.adapters.items() if not stores or k in stores}
        return compare_basket(queries, list(responses), mode, names)

    # ---- history ---------------------------------------------------------

    def price_insight(self, offer: Offer) -> PriceInsight | None:
        """Judge the listing's price (and any special) against its own history."""
        points = self.price_history(offer.store, offer.store_product_id, offer.source)
        return assess(
            offer.price, offer.was_price, offer.on_special, points, offer.fetched_at,
            simulated=offer.source == DataSource.SAMPLE,
        )

    def price_history(self, store: str, product_id: str, source: DataSource) -> list[PricePoint]:
        if source == DataSource.SAMPLE:
            return self.catalog.history(store, product_id)
        return self.history.get(store, product_id)

    async def aclose(self) -> None:
        await asyncio.gather(*(a.aclose() for a in self.adapters.values()))
        self.history.close()


def build_service(settings: Settings) -> PriceService:
    """Create the service with the stores and settings configured for this run."""
    adapters = {
        key: ALL_STORES[key](timeout=settings.request_timeout, min_interval=settings.min_interval)
        for key in settings.stores
        if key in ALL_STORES
    }
    return PriceService(
        adapters=adapters,
        catalog=SampleCatalog(),
        history=PriceHistory(settings.db_path),
        cache_ttl=settings.cache_ttl,
    )
