"""FastAPI app: JSON API under /api, web UI at /.

Run with:  uvicorn pricescout.main:app --reload
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles

from .barcode import clean_barcode
from .config import Settings
from .history import PriceHistory
from .models import DataSource, Mode, PricePoint, SearchResponse, StoreInfo
from .sample import SampleCatalog
from .service import PriceService
from .stores import ALL_STORES

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC_DIR = Path(__file__).parent / "static"


def build_service(settings: Settings) -> PriceService:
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.service = build_service(Settings())
    yield
    await app.state.service.aclose()


app = FastAPI(title="PriceScout AU", version="0.1.0", lifespan=lifespan)


def _service(request: Request) -> PriceService:
    return request.app.state.service


def _stores(request: Request, stores: str | None) -> list[str] | None:
    if not stores:
        return None
    keys = [s.strip().lower() for s in stores.split(",") if s.strip()]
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


@app.get("/api/history/{store}/{product_id}", response_model=list[PricePoint])
def price_history(request: Request, store: str, product_id: str, source: DataSource = DataSource.LIVE):
    return _service(request).price_history(store, product_id, source)


app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
