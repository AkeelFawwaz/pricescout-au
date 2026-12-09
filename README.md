# PriceScout AU

[![Tests](https://github.com/AkeelFawwaz/pricescout-au/actions/workflows/tests.yml/badge.svg)](https://github.com/AkeelFawwaz/pricescout-au/actions/workflows/tests.yml)

Find the cheapest place to buy groceries in Australia. Search by product name or barcode and
PriceScout checks **Woolworths, Coles, Aldi, Costco and Amazon AU** at the same time. It compares
**unit prices** ($/L, $/100g, $/each), so different pack sizes compare fairly, and it shows you
where each item is cheapest.

Built with Python 3.12, FastAPI, httpx, BeautifulSoup and RapidFuzz, with a plain HTML/JS front
end (no build step) and SQLite for price history.

## Features

- **Searches all stores at once.** Stores are queried concurrently, and a slow or blocked store
  never breaks the search.
- **Fair comparisons.** Sizes like `24 x 375mL`, `365g (Pack of 2)` or `18 pack` are parsed and
  converted to a standard unit price. The app shows the **best value**, the **lowest shelf price**
  and the cheapest option at each store.
- **Barcode search.** A barcode is looked up in [Open Food Facts](https://world.openfoodfacts.org),
  and every store is then searched for that product. Woolworths publishes barcodes, so those
  matches are exact. The other stores are matched by name and size.
- **Same-product matching.** The same item at different stores is grouped together, with the
  saving shown. House brands are kept apart, so Coles milk is not treated as Woolworths milk.
- **Shopping list comparison.** Paste a list and see what the whole basket costs at each store,
  the cheapest single store, and the cheapest way to split it across two stores. Each item is
  priced for the same size everywhere (a Costco 30-pack is scaled to the 24-pack everyone else
  sells), so the totals compare like with like.
- **Daily price checks.** Track a search and a scheduled job checks it with live prices every day,
  retrying stores that blocked it, and shows whether the best price went up or down.
- **Price history.** Every live price seen is stored in SQLite and shown as a chart, with
  lowest, highest and average prices.
- **Live, Sample or Auto mode.** Auto uses live prices and falls back to the bundled sample
  dataset for any store that fails, so the demo always works.
- **Dark mode.** Follows your system setting until you flip the Dark mode switch in the header. Every
  colour pairing is checked against the WCAG contrast minimum by the tests.
- **Polite scraping.** Results are cached (15 min), requests to each store are spaced apart,
  and the app tells you when a store blocks it instead of failing silently.

## Running it

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
uvicorn pricescout.main:app --reload
```

Open http://127.0.0.1:8000. The interactive API docs are at http://127.0.0.1:8000/docs.

### Daily price check

Click **☆ Track daily** on any search to add it to your watchlist. The tracked searches are then
checked with live prices by a small job, which records every price to history and shows the
latest best price (and whether it went up or down) in the **Tracked searches** panel.

```powershell
python -m pricescout.track                # check everything now; retry blocked stores once after 15 min
python -m pricescout.track --retries 0    # no retry
python -m pricescout.track --only 3       # one tracked search (ids come from /api/watchlist)
```

To run it automatically every day, register a Windows scheduled task (no admin rights needed):

```powershell
.\scripts\register_daily_task.ps1              # every day at 7:00 am
.\scripts\register_daily_task.ps1 -Time 18:30  # or pick a time
.\scripts\register_daily_task.ps1 -Remove      # stop it
```

If the PC is off or asleep at that time, the task runs as soon as it's back on. Output goes to
`logs\track.log`. The exit code is 1 only when every store failed, so a failed run shows up in
Task Scheduler's "Last Run Result".

### Tests

```powershell
python -m playwright install chromium   # once, for the browser UI tests
pytest --cov=pricescout
```

About 160 tests, 95% coverage, and nothing touches the real store sites: `tests/conftest.py`
fails any test that tries to make a real network request. GitHub Actions runs the whole suite,
UI tests included, on Python 3.11, 3.12 and 3.13 for every pull request and every push to `main`.

| File | Covers |
|---|---|
| `test_units.py` | Pack-size parsing (`24 x 375mL`, `5,760 sheets`, nappy weight ratings) and unit prices |
| `test_matching.py` | Relevance, GTIN keys, same-product grouping (flavour variants and house brands kept apart) |
| `test_parsers.py` | Each store's parser against trimmed copies of real responses |
| `test_http.py` | Rate limiting, block detection, Woolworths session retry, barcode lookup (mocked HTTP) |
| `test_service.py` | Best value vs cheapest, sample fallback, caching, history recording |
| `test_api.py` | Endpoints and input validation |
| `test_theme_css.py` | Light and dark palettes: no stray colours, WCAG contrast for every text/background pair |
| `test_watchlist.py` | Tracked searches, the daily job (retrying blocked stores, price moves) and its command line |
| `test_basket.py` | Shopping lists: compare sizes, scaled costs, missing items, cheapest store and two-store split |
| `test_ui.py` | Headless-browser tests: search, sorting, filters, barcode, history chart, dark mode, tracking, markup injection, mobile layout |

`test_ui.py` is skipped if Playwright isn't installed. Set `UI_SCREENSHOTS=<folder>` to save screenshots.

### Settings (environment variables, all optional)

| Variable | Default | Meaning |
|---|---|---|
| `PRICESCOUT_STORES` | `woolworths,coles,aldi,costco,amazon` | Stores to search |
| `PRICESCOUT_CACHE_TTL` | `900` | Seconds to reuse a store's results for the same search |
| `PRICESCOUT_MIN_INTERVAL` | `1.5` | Minimum seconds between requests to one store |
| `PRICESCOUT_TIMEOUT` | `15` | HTTP timeout per request |
| `PRICESCOUT_DB` | `pricescout.sqlite3` | Price history database |

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/search?q=milk 2L&mode=auto&stores=coles,aldi` | Compare prices for a search |
| `GET /api/barcode/{code}?mode=auto` | Compare prices for a barcode |
| `POST /api/basket` `{"items": ["milk 2L", "weet-bix"], "mode": "auto"}` | Price a shopping list at every store |
| `GET /api/history/{store}/{product_id}?source=live` | Price history for one listing |
| `GET /api/stores` | Configured stores |
| `GET/POST /api/watchlist`, `DELETE /api/watchlist/{id}` | Tracked searches |
| `POST /api/watchlist/{id}/check` | Check one tracked search now (live) |
| `GET /api/watchlist/{id}/history` | Every check of a tracked search |

## How it works

```
browser ──> FastAPI (main.py)
              └─ PriceService (service.py)
                   ├─ store adapters, run concurrently (stores/*.py)
                   │     Woolworths: site JSON search API (includes barcodes)
                   │     Coles:      search JSON embedded in the page (__NEXT_DATA__)
                   │     Aldi:       product tiles in the search page HTML
                   │     Costco:     online shop product search JSON API
                   │     Amazon AU:  search results page HTML
                   ├─ sample catalog fallback (sample.py, data/sample_prices.json)
                   ├─ matching: relevance, barcode keys, same-product groups (matching.py)
                   ├─ unit parsing and unit prices (units.py)
                   └─ SQLite price history (history.py)
```

**Matching barcodes across stores.** Woolworths reports GTIN-14 codes (e.g. `79310072000281`),
while the pack and Open Food Facts use EAN-13 (`9310072000282`). `gtin_key()` pads every code to
14 digits and drops the packaging-indicator and check digits, so both reduce to the same key.

**Choosing the unit to compare.** A search for "milk" also returns milk chocolate. The service
works out which unit the top-ranked results use (volume, in this case) and only compares
listings in that unit.

**Adding a store.** Subclass `StoreAdapter`, implement `search()` with a static parse method,
register it in `stores/__init__.py`, and add a parser test with a saved response.

## Limitations and responsible use

- This is a personal and portfolio project. It reads each store's public website, and sites
  change, so a scraper can stop working without notice. The parser tests and the Auto-mode
  fallback are there to make that obvious and harmless.
- **Amazon's conditions of use prohibit scraping**, and Amazon often answers automated requests
  with a captcha. For anything beyond personal experimentation, use the Amazon Product Advertising
  API, or remove `amazon` from `PRICESCOUT_STORES`. Check each store's terms and `robots.txt`
  before running this beyond personal use.
- Online prices can differ from in-store prices. Aldi has no online grocery ordering, so its
  prices are the ones advertised on its website.
- Costco prices are its online shop prices, which can differ from the warehouse. "Business
  Delivery" items hide their price unless you sign in with a business membership, so they are
  skipped. Costco's own per-unit figures are inconsistent, so PriceScout works the unit price
  out from the pack size in the product name.
- Coles, Aldi, Costco and Amazon don't publish barcodes in search results, so matches for those stores
  rely on name and size.
- The sample dataset (`pricescout/data/sample_prices.json`) is illustrative and not real quotes.
  Its barcodes use the GS1 internal-use range (starting with 2), so they never collide with real
  products. Price history for sample items is simulated.

## Roadmap

Planned work is tracked in [TODO.md](TODO.md): price-drop alerts, camera
barcode scanning and more.
