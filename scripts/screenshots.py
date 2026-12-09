"""Regenerate the README screenshots in docs/images/.

Runs the app in Sample mode against a throwaway database, so the pictures are the same every
time and no store is contacted. Needs Playwright (`python -m playwright install chromium`).

    python scripts/screenshots.py
"""

from __future__ import annotations

import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images"
sys.path.insert(0, str(ROOT))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_server(db_path: Path):
    os.environ["PRICESCOUT_DB"] = str(db_path)
    import uvicorn

    from pricescout.main import app

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:
            raise SystemExit("server did not start")
        time.sleep(0.05)
    return server, thread, f"http://127.0.0.1:{port}"


def _search(page, base_url: str, query: str) -> None:
    page.goto(f"{base_url}/?q={query}&mode=sample")
    page.wait_for_selector("#results:not([hidden])")
    page.wait_for_timeout(400)  # let the fade-in finish


def main() -> None:
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        server, thread, base_url = _start_server(Path(tmp) / "shots.sqlite3")
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()

                def new_page(scheme: str = "light", **kwargs):
                    ctx = browser.new_context(color_scheme=scheme, device_scale_factor=1, **kwargs)
                    return ctx.new_page()

                page = new_page(viewport={"width": 1280, "height": 1000})
                _search(page, base_url, "coca-cola 24 x 375ml")
                page.screenshot(path=OUT / "search-light.png")
                print("search-light.png")

                page = new_page("dark", viewport={"width": 1280, "height": 1000})
                _search(page, base_url, "moccona coffee")
                page.screenshot(path=OUT / "search-dark.png")
                print("search-dark.png")

                page = new_page(viewport={"width": 1280, "height": 1000})
                _search(page, base_url, "moccona coffee")
                page.locator(".offer .history-btn").first.click()
                page.wait_for_selector(".history svg path")
                page.locator(".history").first.scroll_into_view_if_needed()
                page.locator(".offer", has=page.locator(".history")).first.screenshot(path=OUT / "history.png")
                print("history.png")

                page = new_page(viewport={"width": 1280, "height": 1000})
                _search(page, base_url, "tim tam")
                page.locator("#offers").screenshot(path=OUT / "specials.png")
                print("specials.png")

                page = new_page(viewport={"width": 1280, "height": 1000})
                page.goto(f"{base_url}/?mode=sample")
                page.check('input[name="mode"][value="sample"]', force=True)
                page.click("#basket-panel summary")
                page.click("#basket-example")
                page.wait_for_selector("#basket-results:not([hidden]) #basket-table tbody tr")
                page.wait_for_timeout(300)
                page.locator("#basket-results").screenshot(path=OUT / "basket.png")
                print("basket.png")

                page = new_page(viewport={"width": 1280, "height": 1000})
                _search(page, base_url, "2000000000062")
                page.screenshot(path=OUT / "barcode.png")
                print("barcode.png")

                page = new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
                _search(page, base_url, "weet-bix")
                page.screenshot(path=OUT / "mobile.png")
                print("mobile.png")

                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    main()
