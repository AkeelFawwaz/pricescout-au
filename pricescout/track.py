"""Daily price check: run every tracked search with live prices and record the results.

    python -m pricescout.track                 # check everything once, retry blocked stores once
    python -m pricescout.track --retries 0     # no retry
    python -m pricescout.track --only 3 5      # just these watchlist ids

Meant to be run once a day by Windows Task Scheduler (see scripts/). Exit code is 0 when at
least one store returned prices (or nothing is tracked), and 1 when every store failed.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from .config import Settings
from .models import SearchResponse
from .service import PriceService, build_service
from .watchlist import Watch, Watchlist, WatchResult

log = logging.getLogger("pricescout.track")


@dataclass
class TrackSummary:
    checked: int = 0
    lines: list[str] = field(default_factory=list)
    stores_ok: int = 0
    stores_failed: int = 0

    @property
    def ok(self) -> bool:
        return self.checked == 0 or self.stores_ok > 0


async def _check(service: PriceService, watch: Watch, stores: list[str] | None) -> SearchResponse:
    if watch.kind == "barcode":
        return await service.search_barcode(watch.query, "live", stores)
    return await service.search(watch.query, "live", stores)


def _failed_stores(response: SearchResponse) -> list[str]:
    return [s.store for s in response.stores if s.status != "ok"]


def _merge(service: PriceService, first: SearchResponse, retry: SearchResponse) -> SearchResponse:
    """Combine a check with a retry of the stores that failed the first time."""
    retried = {s.store for s in retry.stores}
    statuses = [s for s in first.stores if s.store not in retried] + list(retry.stores)
    offers = [o for o in first.offers if o.store not in retried] + list(retry.offers)
    merged = service.summarise(first.query, "live", statuses, offers)
    merged.barcode, merged.barcode_product = first.barcode, first.barcode_product
    return merged


def describe(watch: Watch, result: WatchResult, previous: WatchResult | None, store_names: dict[str, str]) -> str:
    name = lambda key: store_names.get(key, key)  # noqa: E731
    text = f"{watch.query!r}: "
    if result.best_store and result.unit_price is not None:
        text += f"best {name(result.best_store)} ${result.unit_price:.2f}/{result.per} (${result.best_price:.2f})"
        if previous and previous.unit_price is not None and previous.per == result.per:
            diff = result.unit_price - previous.unit_price
            if abs(diff) < 0.005:
                text += ", unchanged"
            else:
                text += f", {'down' if diff < 0 else 'up'} ${abs(diff):.2f} since {previous.checked_at:%d %b}"
    else:
        text += "no comparable prices found"
    if result.stores_failed:
        text += f"; failed: {', '.join(name(s) for s in result.stores_failed)}"
    return text


async def run_watchlist(
    service: PriceService,
    watchlist: Watchlist,
    retries: int = 1,
    retry_delay: float = 900.0,
    only: list[int] | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> TrackSummary:
    watches = [w for w in watchlist.list() if not only or w.id in only]
    summary = TrackSummary()
    if not watches:
        summary.lines.append("Nothing is being tracked. Use 'Track this search' in the app to add searches.")
        return summary

    responses: dict[int, SearchResponse] = {}
    for watch in watches:
        log.info("Checking %r", watch.query)
        responses[watch.id] = await _check(service, watch, watch.stores)

    # Stores often block for a while and then recover, so retry only the ones that failed.
    for attempt in range(1, retries + 1):
        pending = {w.id: _failed_stores(responses[w.id]) for w in watches if _failed_stores(responses[w.id])}
        if not pending:
            break
        log.info("Retry %d/%d in %.0fs for %d search(es) with failed stores", attempt, retries, retry_delay, len(pending))
        await sleep(retry_delay)
        # This wait is the deliberate, spaced retry, so let it through any cool-down still running.
        service.clear_cooldown({store for stores in pending.values() for store in stores})
        for watch in watches:
            if watch.id in pending:
                retry = await _check(service, watch, pending[watch.id])
                responses[watch.id] = _merge(service, responses[watch.id], retry)

    names = {info.key: info.name for info in service.stores()}
    for watch in watches:
        result = watchlist.record(watch.id, responses[watch.id])
        summary.checked += 1
        summary.stores_ok += len(result.stores_ok)
        summary.stores_failed += len(result.stores_failed)
        summary.lines.append(describe(watch, result, watch.latest, names))
    return summary


async def _run(args: argparse.Namespace) -> int:
    settings = Settings()
    service = build_service(settings)
    watchlist = Watchlist(settings.db_path)
    try:
        summary = await run_watchlist(service, watchlist, args.retries, args.retry_delay, args.only)
    finally:
        await service.aclose()
        watchlist.close()
    for line in summary.lines:
        print(line)
    print(f"Checked {summary.checked} search(es): {summary.stores_ok} store result(s) ok, {summary.stores_failed} failed.")
    return 0 if summary.ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pricescout.track", description=__doc__.split("\n")[0])
    parser.add_argument("--retries", type=int, default=1, help="times to retry stores that failed (default 1)")
    parser.add_argument("--retry-delay", type=float, default=900, help="seconds to wait before a retry (default 900)")
    parser.add_argument("--only", type=int, nargs="+", metavar="ID", help="check only these watchlist ids")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
