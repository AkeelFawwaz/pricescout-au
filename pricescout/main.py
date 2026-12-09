"""FastAPI app: JSON API under /api, web UI at /.

Run with:  uvicorn pricescout.main:app --reload
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .barcode import clean_barcode
from .config import Settings
from .basket import MAX_ITEMS as MAX_BASKET_ITEMS
from .models import BasketResponse, DataSource, Mode, PricePoint, SearchResponse, StoreInfo
from .service import PriceService, build_service
from .track import run_watchlist
from .watchlist import Watch, WatchKind, Watchlist, WatchlistFullError, WatchResult

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings()
    app.state.service = build_service(settings)
    app.state.watchlist = Watchlist(settings.db_path)
    yield
    await app.state.service.aclose()
    app.state.watchlist.close()


app = FastAPI(title="PriceScout AU", version="0.1.0", lifespan=lifespan)


def _service(request: Request) -> PriceService:
    return request.app.state.service


def _watchlist(request: Request) -> Watchlist:
    return request.app.state.watchlist


def _stores(request: Request, stores: str | list[str] | None) -> list[str] | None:
    if not stores:
        return None
    parts = stores.split(",") if isinstance(stores, str) else stores
    keys = [s.strip().lower() for s in parts if s.strip()]
    known = _service(request).adapters
    unknown = [k for k in keys if k not in known]
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown store(s): {', '.join(unknown)}. Choose from: {', '.join(known)}.",
        )
    return keys or None


@app.get("/api/stores", response_model=list[StoreInfo])
def list_stores(request: Request):
    return _service(request).stores()


@app.get("/api/search", response_model=SearchResponse)
async def search(
    request: Request,
    q: str = Query(..., min_length=2, max_length=100, description="What to search for, e.g. 'full cream milk 2L'"),
    mode: Mode = Query("auto", description="live, sample, or auto (live with sample fallback)"),
    stores: str | None = Query(None, description="Comma-separated store keys; default all"),
    limit: int = Query(10, ge=1, le=36, description="Results per store"),
):
    return await _service(request).search(q.strip(), mode, _stores(request, stores), limit)


@app.get("/api/barcode/{code}", response_model=SearchResponse)
async def search_barcode(
    request: Request,
    code: str,
    mode: Mode = Query("auto"),
    stores: str | None = Query(None),
    limit: int = Query(10, ge=1, le=36),
):
    cleaned = clean_barcode(code)
    if cleaned is None:
        raise HTTPException(status_code=422, detail="A barcode has 8 to 14 digits.")
    return await _service(request).search_barcode(cleaned, mode, _stores(request, stores), limit)


class BasketIn(BaseModel):
    items: list[str] = Field(min_length=1, max_length=MAX_BASKET_ITEMS, description="Product names or barcodes")
    mode: Mode = "auto"
    stores: list[str] | None = None


@app.post("/api/basket", response_model=BasketResponse)
async def basket(request: Request, body: BasketIn):
    """Price a shopping list at every store, with the cheapest single store and two-store split."""
    items = [item for item in body.items if len(item.strip()) >= 2]
    if not items:
        raise HTTPException(status_code=422, detail="Add at least one item (2 characters or more).")
    if any(len(item) > 100 for item in items):
        raise HTTPException(status_code=422, detail="Each item can be at most 100 characters.")
    return await _service(request).basket(items, body.mode, _stores(request, body.stores))


@app.get("/api/history/{store}/{product_id}", response_model=list[PricePoint])
def price_history(request: Request, store: str, product_id: str, source: DataSource = DataSource.LIVE):
    return _service(request).price_history(store, product_id, source)


# ---- watchlist (tracked searches, checked daily by `python -m pricescout.track`) ----

class WatchIn(BaseModel):
    query: str = Field(min_length=2, max_length=100)
    kind: WatchKind = "search"
    stores: list[str] | None = None


def _get_watch(request: Request, watch_id: int) -> Watch:
    watch = _watchlist(request).get(watch_id)
    if watch is None:
        raise HTTPException(status_code=404, detail="No tracked search with that id.")
    return watch


@app.get("/api/watchlist", response_model=list[Watch])
def list_watches(request: Request):
    return _watchlist(request).list()


@app.post("/api/watchlist", response_model=Watch, status_code=201)
def add_watch(request: Request, body: WatchIn):
    query = body.query.strip()
    if body.kind == "barcode":
        query = clean_barcode(query) or ""
        if not query:
            raise HTTPException(status_code=422, detail="A barcode has 8 to 14 digits.")
    stores = _stores(request, body.stores)
    if stores and set(stores) == set(_service(request).adapters):
        stores = None  # all stores: store as "all" so stores added later are included
    try:
        return _watchlist(request).add(query, body.kind, stores)
    except WatchlistFullError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.delete("/api/watchlist/{watch_id}", status_code=204)
def remove_watch(request: Request, watch_id: int):
    if not _watchlist(request).remove(watch_id):
        raise HTTPException(status_code=404, detail="No tracked search with that id.")
    return Response(status_code=204)


@app.post("/api/watchlist/{watch_id}/check", response_model=Watch)
async def check_watch(request: Request, watch_id: int):
    """Check one tracked search right now with live prices (no retry)."""
    _get_watch(request, watch_id)
    await run_watchlist(_service(request), _watchlist(request), retries=0, only=[watch_id])
    return _get_watch(request, watch_id)


@app.get("/api/watchlist/{watch_id}/history", response_model=list[WatchResult])
def watch_history(request: Request, watch_id: int):
    _get_watch(request, watch_id)
    return _watchlist(request).history(watch_id)


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
