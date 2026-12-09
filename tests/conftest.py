"""Shared test setup.

Tests must never reach a real store or Open Food Facts: results would depend on the sites being
up and unchanged, and CI runners get blocked. Any outbound httpx request fails loudly instead.
Tests that need a response pass their own mock transport, which this guard doesn't touch.
"""

import os

import httpx
import pytest
from hypothesis import HealthCheck, settings

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "testserver"}

# Property-based tests (test_*_properties.py). No per-example deadline: timings on shared CI
# runners and Windows are too noisy for it. CI sets HYPOTHESIS_PROFILE=ci to try more examples.
settings.register_profile("default", deadline=None)
settings.register_profile(
    "ci", deadline=None, max_examples=300, print_blob=True, suppress_health_check=[HealthCheck.too_slow]
)
settings.load_profile(os.getenv("HYPOTHESIS_PROFILE", "default"))


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    original = httpx.AsyncHTTPTransport.handle_async_request

    async def guarded(self, request):
        if request.url.host not in _LOCAL_HOSTS:
            raise RuntimeError(f"test tried to reach the real network: {request.url.host}")
        return await original(self, request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", guarded)
