"""End-to-end UI tests in a headless browser (Sample mode, so no store is contacted).

Needs:  pip install playwright && python -m playwright install chromium
Skipped automatically when Playwright isn't installed. Set UI_SCREENSHOTS=<dir> to save screenshots.
"""

import os
import socket
import threading
import time
from pathlib import Path

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.ui
import uvicorn  # noqa: E402

SHOTS = os.getenv("UI_SCREENSHOTS")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("PRICESCOUT_DB", str(tmp_path_factory.mktemp("db") / "ui.sqlite3"))
        from pricescout.main import app

        port = _free_port()
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        deadline = time.monotonic() + 15
        while not server.started:
            if time.monotonic() > deadline:
                pytest.fail("test server did not start")
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}"
        server.should_exit = True
        thread.join(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture()
def page(browser, base_url):
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    pg = context.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    # Product images come from store CDNs; block them so tests stay offline.
    pg.route("**/*", lambda route: route.abort() if not route.request.url.startswith(base_url) else route.continue_())
    pg.goto(base_url)
    pg.wait_for_selector("#store-toggles input")
    yield pg
    assert errors == [], f"browser errors: {errors}"
    context.close()


def shot(page, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"), full_page=True)


def search(page, text):
    page.check('input[name="mode"][value="sample"]', force=True)
    page.fill("#q", text)
    page.click("#go")
    page.wait_for_selector("#results:not([hidden])")


def test_page_loads_with_store_toggles(page):
    assert page.locator("#store-toggles input").count() == 5
    shot(page, "01-home")


def test_search_shows_best_value_groups_and_results(page):
    search(page, "vegemite 380g")
    assert "Amazon AU" in page.inner_text(".card.best")
    assert page.locator("#store-status .chip").count() == 5
    assert page.is_visible("#groups-section")
    assert "Save $0.40 at Amazon AU" in page.inner_text("#groups")
    assert page.locator(".offer").count() == 3
    assert page.locator(".offer.is-best").count() == 1
    assert page.locator(".tag.sample").count() >= 3
    shot(page, "02-search")


def test_sort_by_shelf_price(page):
    search(page, "full cream milk")
    page.select_option("#sort", "price")
    prices = [float(t.strip("$")) for t in page.locator(".offer .price").all_inner_texts()]
    assert prices == sorted(prices)


def test_store_filter(page):
    page.uncheck('input[name="store"][value="amazon"]', force=True)
    page.uncheck('input[name="store"][value="aldi"]', force=True)
    page.uncheck('input[name="store"][value="costco"]', force=True)
    search(page, "toilet paper")
    names = page.locator("#store-status .chip strong").all_inner_texts()
    assert names == ["Woolworths", "Coles"]


def test_basket_compares_a_shopping_list(page):
    page.check('input[name="mode"][value="sample"]', force=True)
    page.click("#basket-panel summary")
    page.click("#basket-example")
    page.wait_for_selector("#basket-results:not([hidden]) #basket-table tbody tr")
    assert "cheapest single store" in page.inner_text("#basket-summary").lower()
    assert "Woolworths + Costco" in page.inner_text("#basket-summary")
    assert page.locator("#basket-table tbody tr").count() == 5
    assert page.locator("#basket-table td.cheapest").count() == 5
    assert page.locator("#basket-table td.pick").count() == 5
    shot(page, "09-basket")

    # The list is remembered, and a normal search replaces the basket on screen.
    page.reload()
    assert "vegemite 380g" in page.input_value("#basket-items")
    search(page, "vegemite")
    assert page.is_hidden("#basket-results")


def test_specials_show_a_history_verdict(page):
    search(page, "moccona coffee")
    tag = page.locator('.offer .tag[data-verdict]').first
    assert tag.inner_text() == "Genuine special: usually $18.00"
    assert "simulated" in tag.get_attribute("title")
    assert "insight-good" in tag.get_attribute("class")


def test_hidden_other_products_are_explained(page):
    search(page, "free range eggs")
    assert "eggs only: 1 other product hidden" in page.inner_text("#count")
    assert "Fettuccine" not in page.inner_text("#offers")


def test_failing_store_shows_its_last_seen_prices(page):
    # Live requests can't leave the test process (see conftest.py), so every store "fails" here.
    from datetime import datetime, timedelta, timezone

    from pricescout.main import app
    from pricescout.models import Offer

    seen = datetime.now(timezone.utc) - timedelta(days=2)
    app.state.service.history.record([Offer(
        store="coles", store_product_id="ui-lam", name="Bakery Lamingtons 6 Pack", size="6 pack",
        price=5.50, fetched_at=seen,
    )])
    page.check('input[name="mode"][value="auto"]', force=True)
    page.fill("#q", "lamingtons")
    page.click("#go")
    page.wait_for_selector("#results:not([hidden]) .offer")
    coles_chip = page.locator("#store-status .chip", has_text="Coles")
    assert "showing prices last seen there" in coles_chip.inner_text()
    tag = page.locator(".offer .tag", has_text="Last seen")
    text = tag.inner_text()  # date format follows the browser locale: "7 Dec" or "Dec 7"
    assert text.startswith("Last seen ") and str(seen.astimezone().day) in text


def test_barcode_example_flags_exact_matches(page):
    page.check('input[name="mode"][value="sample"]', force=True)
    page.click('.examples button[data-q="2000000000062"]')
    page.wait_for_selector("#results:not([hidden])")
    assert "Barcode 2000000000062" in page.inner_text("#message")
    assert page.locator(".tag.barcode").count() == 2
    shot(page, "03-barcode")


def test_price_history_chart_toggles(page):
    search(page, "moccona coffee")
    page.locator(".offer .history-btn").first.click()
    page.wait_for_selector(".history svg path")
    assert "Lowest" in page.inner_text(".history")
    shot(page, "04-history")
    page.locator(".offer .history-btn").first.click()
    assert page.locator(".history").count() == 0


def test_no_results_message(page):
    search(page, "zzqxv plorb")
    assert "No matching products" in page.inner_text("#message")
    assert page.is_hidden("#all-section")


def test_markup_in_query_is_not_executed(page):
    search(page, '<img src=x onerror="window.pwned=1">')
    assert page.evaluate("window.pwned") is None
    assert page.locator("img[src=x]").count() == 0


def test_search_is_restored_from_url(page, base_url):
    page.goto(f"{base_url}/?q=weet-bix&mode=sample")
    page.wait_for_selector(".offer")
    assert page.input_value("#q") == "weet-bix"
    assert page.is_checked('input[name="mode"][value="sample"]')


def _themed_page(browser, base_url, scheme):
    context = browser.new_context(viewport={"width": 1280, "height": 900}, color_scheme=scheme)
    pg = context.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.route("**/*", lambda route: route.abort() if not route.request.url.startswith(base_url) else route.continue_())
    pg.goto(base_url)
    pg.wait_for_selector("#store-toggles input")
    return context, pg, errors


def _theme(pg):
    """[theme on the page, whether the switch reads as on]"""
    return pg.evaluate(
        "[document.documentElement.dataset.theme, document.querySelector('#theme-toggle').getAttribute('aria-checked')]"
    )


def _background(pg):
    return pg.evaluate("getComputedStyle(document.body).backgroundColor")


DARK_BG = "rgb(14, 18, 23)"
LIGHT_BG = "rgb(246, 247, 249)"


def _wait_for_background(pg, colour):
    # the body colours fade over 0.2s
    pg.wait_for_function(f"getComputedStyle(document.body).backgroundColor === '{colour}'")


def test_follows_system_dark_mode(browser, base_url):
    context, pg, errors = _themed_page(browser, base_url, "dark")
    assert _theme(pg) == ["dark", "true"]
    assert _background(pg) == DARK_BG
    pg.check('input[name="mode"][value="sample"]', force=True)
    pg.fill("#q", "moccona coffee")
    pg.click("#go")
    pg.wait_for_selector(".offer")
    pg.locator(".offer .history-btn").first.click()
    pg.wait_for_selector(".history svg path")
    shot(pg, "06-dark")
    assert errors == []
    context.close()


def test_follows_os_changes_until_the_switch_is_used(browser, base_url):
    context, pg, errors = _themed_page(browser, base_url, "light")
    assert _theme(pg) == ["light", "false"]
    pg.emulate_media(color_scheme="dark")
    pg.wait_for_function("document.documentElement.dataset.theme === 'dark'")
    assert _theme(pg) == ["dark", "true"]
    assert errors == []
    context.close()


def test_dark_mode_switch_flips_and_is_remembered(browser, base_url):
    context, pg, errors = _themed_page(browser, base_url, "light")
    switch = pg.locator("#theme-toggle")
    assert switch.get_attribute("role") == "switch" and "Dark mode" in switch.inner_text()

    switch.click()  # one click is enough to see a change
    assert _theme(pg) == ["dark", "true"]
    _wait_for_background(pg, DARK_BG)
    shot(pg, "08-switch-on")

    pg.reload()
    pg.wait_for_selector("#store-toggles input")
    assert _theme(pg) == ["dark", "true"], "choice should survive a reload"

    pg.emulate_media(color_scheme="light")  # once chosen, the OS setting no longer overrides it
    assert _theme(pg) == ["dark", "true"]

    switch.click()
    assert _theme(pg) == ["light", "false"]
    _wait_for_background(pg, LIGHT_BG)

    pg.keyboard.press("Tab")  # the switch is keyboard-operable
    switch.focus()
    pg.keyboard.press("Space")
    assert _theme(pg) == ["dark", "true"]
    assert errors == []
    context.close()


def test_old_three_way_setting_is_ignored(browser, base_url):
    """Browsers that saved "system" from the earlier three-way toggle fall back to the OS setting."""
    context = browser.new_context(color_scheme="dark")
    context.add_init_script("localStorage.setItem('pricescout-theme', 'system')")
    pg = context.new_page()
    pg.route("**/*", lambda route: route.abort() if not route.request.url.startswith(base_url) else route.continue_())
    pg.goto(base_url)
    pg.wait_for_selector("#store-toggles input")
    assert _theme(pg) == ["dark", "true"]
    context.close()


def test_track_search_daily(page):
    search(page, "weet-bix")
    track = page.locator("#track-btn")
    assert track.inner_text() == "☆ Track daily"
    assert page.is_hidden("#watchlist-section")

    track.click()
    page.wait_for_selector("#watchlist .watch")
    assert track.inner_text() == "★ Tracking daily"
    item = page.locator("#watchlist .watch").first
    assert "weet-bix" in item.inner_text() and "Not checked yet" in item.inner_text()
    shot(page, "07-tracked")

    # clicking a tracked search runs it
    search(page, "vegemite")
    assert page.locator("#track-btn").inner_text() == "☆ Track daily"
    item.locator(".watch-query").click()
    page.wait_for_function("document.querySelector('#q').value === 'weet-bix'")
    page.wait_for_function("document.querySelector('#track-btn').textContent.includes('Tracking')")

    # Remove from the panel
    item.locator(".remove-btn").click()
    page.wait_for_selector("#watchlist-section", state="hidden")
    assert track.inner_text() == "☆ Track daily"


def test_mobile_layout(browser, base_url):
    context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
    pg = context.new_page()
    pg.route("**/*", lambda route: route.abort() if not route.request.url.startswith(base_url) else route.continue_())
    pg.goto(f"{base_url}/?q=coca-cola&mode=sample")
    pg.wait_for_selector(".offer")
    overflow = pg.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 0, f"page scrolls sideways by {overflow}px on mobile"
    form, button = pg.locator("#search-form").bounding_box(), pg.locator("#go").bounding_box()
    assert button["x"] + button["width"] <= form["x"] + form["width"], "Compare button sticks out of the search card"
    shot(pg, "05-mobile")
    context.close()


def test_unit_prices_drop_a_meaningless_third_decimal(page):
    search(page, "weet-bix")
    units = page.locator(".offer").all_inner_texts()
    assert any("$0.50 / 100g" in u for u in units)  # Costco 2 x 1.4kg at $13.99, not "$0.500"
    # tiny prices still keep their third decimal
    assert page.evaluate("unitText({price: 0.047, per: 'each'})") == "$0.047 / each"
