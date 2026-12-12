"""Common plumbing for store scrapers: HTTP client, politeness delay, block detection."""

from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from typing import ClassVar

import httpx

from ..models import Offer, StoreInfo

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-AU,en;q=0.9",
}


class StoreBlockedError(RuntimeError):
    """The site refused the request (bot protection, captcha, rate limit)."""


class StorePageFormatError(RuntimeError):
    """The page loaded but did not look like we expected; the site may have changed."""


class StoreAdapter(ABC):
    key: ClassVar[str]
    name: ClassVar[str]
    homepage: ClassVar[str]
    notes: ClassVar[str | None] = None
    # Weekday the store's specials change (Monday is 0), or None if it has no known weekly cycle.
    specials_start: ClassVar[int | None] = None

    def __init__(self, timeout: float = 15.0, min_interval: float = 1.5) -> None:
        # One client per store keeps each site's cookies separate.
        self._client = httpx.AsyncClient(headers=BROWSER_HEADERS, timeout=timeout, follow_redirects=True)
        self._min_interval = min_interval
        self._lock = asyncio.Lock()
        self._last_request = 0.0

    @property
    def info(self) -> StoreInfo:
        return StoreInfo(key=self.key, name=self.name, homepage=self.homepage, notes=self.notes)

    async def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        """Send one request, spacing requests to the same store at least `min_interval` apart."""
        async with self._lock:
            wait = self._last_request + self._min_interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                response = await self._client.request(method, url, **kwargs)
            finally:
                self._last_request = time.monotonic()
        if response.status_code in (401, 403, 429, 503):
            raise StoreBlockedError(f"{self.name} refused the request (HTTP {response.status_code})")
        response.raise_for_status()
        return response

    @abstractmethod
    async def search(self, query: str, limit: int = 10) -> list[Offer]:
        """Return up to `limit` listings for `query`, in the store's own relevance order."""

    async def aclose(self) -> None:
        await self._client.aclose()
