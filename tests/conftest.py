"""Shared test setup.

Tests must never reach a real store or Open Food Facts: results would depend on the sites being
up and unchanged, and CI runners get blocked. Any outbound httpx request fails loudly instead.
Tests that need a response pass their own mock transport, which this guard doesn't touch.
"""

import httpx
import pytest

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "testserver"}


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    original = httpx.AsyncHTTPTransport.handle_async_request

    async def guarded(self, request):
        if request.url.host not in _LOCAL_HOSTS:
            raise RuntimeError(f"test tried to reach the real network: {request.url.host}")
        return await original(self, request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", guarded)
