# PriceScout AU

[![Tests](https://github.com/AkeelFawwaz/pricescout-au/actions/workflows/tests.yml/badge.svg)](https://github.com/AkeelFawwaz/pricescout-au/actions/workflows/tests.yml)

Find the cheapest place to buy groceries in Australia. Search by product name or barcode and
PriceScout checks **Woolworths, Coles, Aldi, Costco and Amazon AU** at the same time. It compares
**unit prices** ($/L, $/100g, $/each), so different pack sizes compare fairly, and it shows you
where each item is cheapest.

![PriceScout comparing a 24-pack of Coca-Cola across five stores, with the best unit price, each store's cheapest option and the same product grouped across stores](docs/images/search-light.png)

Built with Python 3.11+, FastAPI, httpx, BeautifulSoup and RapidFuzz, with a plain HTML/JS front
end (no build step) and SQLite for price history.

## Engineering highlights

- **Five different data sources behind one interface.** Each store exposes prices differently: a
  JSON API (Woolworths, Costco), JSON embedded in a Next.js page (Coles), or plain HTML (Aldi,
  Amazon). Each is a small `StoreAdapter` with a pure, separately tested parse function.
- **Comparing like with like.** Pack sizes are parsed from messy product titles (`2 x 27 Pants`,
  `Arnotts-6 PackX 200G`, `5,760 sheets`, `Size 2 Nappies 4-8kg 56pk`) and converted to a standard
  unit price. Products are matched across stores by barcode where one exists, and by brand, size
  and fuzzy name similarity where it doesn't.
- **Built for unreliable sources.** Stores are searched concurrently with per-store rate limits.
  Blocked or changed sites are detected and reported, and Auto mode falls back to sample data
  per store, so one failing store never breaks a search.
- **Tested end to end.** About 165 tests at 95% coverage: parsers against trimmed real responses,
  matching rules, the API, WCAG contrast for both colour themes, and headless-browser UI tests.
  GitHub Actions runs them on Python 3.11 to 3.13, and a guard fails any test that touches the
  real network.

## Features

- **Searches all stores at once.** Stores are queried concurrently, and a slow or blocked store
  never breaks the search.
- **Fair comparisons.** Sizes like `24 x 375mL`, `365g (Pack of 2)` or `18 pack` are parsed and
  converted to a standard unit price. The app shows the **best value**, the **lowest shelf price**
  and the cheapest option at each store.
- **Barcode search.** A barcode is looked up in [Open Food Facts](https://world.openfoodfacts.org),
  and every store is then searched for that product. Woolworths publishes barcodes, so those
  matches are exact. The other stores are matched by name and size.
- **Product types.** A search that names a type of product ("free range eggs") shows only that
  type: no egg pasta or Easter eggs. It also finds the type however a store words it, so
  "toilet paper" finds "Toilet Tissue" and "egg pasta" finds "Egg Fettuccine". The results
  say how many other products were hidden.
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
- **Is this special real?** Each listing's price is checked against its own history. Badges
  flag a special that is really the usual price, a "was" price that was raised before the
  discount ("Real saving $0.50, not $1.50"), the lowest price in months, or a price above
  normal. Hover a badge to see what it's based on.
- **Live, Sample or Auto mode.** Auto uses live prices and falls back to the bundled sample
  dataset for any store that fails, so the demo always works.
- **Dark mode.** Follows your system setting until you flip the Dark mode switch in the header. Every
  colour pairing is checked against the WCAG contrast minimum by the tests.
- **Polite scraping.** Results are cached (15 min), requests to each store are spaced apart,
  and the app tells you when a store blocks it instead of failing silently. A store that blocks
  a request is left alone for 10 minutes (doubling on repeat blocks, up to 2 hours) instead of
  being asked again on every search.
- **Last-seen prices when a store is down.** In Auto mode a blocked or failing store shows the
  real prices it last returned (up to 14 days old, dated "Last seen 3 Dec"). Sample data is
  only used when there are none.

## Screenshots

| Dark mode | Barcode search |
|---|---|
| ![Dark mode, comparing Moccona coffee by price per 100g](docs/images/search-dark.png) | ![Searching by barcode finds the product name, then compares it at every store](docs/images/barcode.png) |

**Shopping list:** the whole basket at every store, with the cheapest two-store split

![Shopping list comparison: totals per store, the cheapest single store, the best two-store split and an item-by-item table](docs/images/basket.png)

**Specials checked against price history**

![Results list: a half-price special marked as the lowest price in 26 weeks](docs/images/specials.png)

| Price history | Mobile |
|---|---|
| ![Price history chart with specials marked, plus lowest, highest and average price](docs/images/history.png) | ![The same search on a phone-sized screen](docs/images/mobile.png) |

Screenshots use the bundled sample data. Regenerate them with `python scripts/screenshots.py`.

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

About 165 tests, 95% coverage, and nothing touches the real store sites: `tests/conftest.py`
fails any test that tries to make a real network request. GitHub Actions runs the whole suite,
UI tests included, on Python 3.11, 3.12 and 3.13 for every pull request and every push to `main`.

| File | Covers |
|---|---|
| `test_units.py` | Pack-size parsing (`24 x 375mL`, `5,760 sheets`, nappy weight ratings) and unit prices |
| `test_categories.py` | Product types from names (egg pasta vs eggs, "rolls" as packaging), filtering and differently worded types |
| `test_matching.py` | Relevance, GTIN keys, same-product grouping (flavour variants and house brands kept apart) |
| `test_parsers.py` | Each store's parser against trimmed copies of real responses |
| `test_http.py` | Rate limiting, block detection, Woolworths session retry, barcode lookup (mocked HTTP) |
| `test_service.py` | Best value vs cheapest, sample fallback, caching, history recording |
| `test_api.py` | Endpoints and input validation |
| `test_theme_css.py` | Light and dark palettes: no stray colours, WCAG contrast for every text/background pair |
| `test_watchlist.py` | Tracked searches, the daily job (retrying blocked stores, price moves) and its command line |
| `test_insights.py` | Special verdicts: not a real saving, inflated "was" price, lowest in N weeks, above usual |
| `test_blocking.py` | Blocked stores: cool-down and backoff, last-seen prices before sample data, old-database upgrade |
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

```mermaid
flowchart LR
    UI["Browser UI<br/>static/app.js"] --> API["FastAPI<br/>main.py"]
    CLI["Daily job<br/>track.py"] --> SVC
    API --> SVC["PriceService<br/>service.py"]
    SVC -->|concurrent, rate-limited| Stores
    subgraph Stores["Store adapters (stores/)"]
        WW["Woolworths<br/>JSON API, barcodes"]
        CO["Coles<br/>Next.js page data"]
        AL["Aldi<br/>HTML tiles"]
        CC["Costco<br/>JSON API"]
        AM["Amazon AU<br/>HTML"]
    end
    SVC -. store failed or blocked .-> SAMPLE["Sample catalog<br/>sample.py"]
    SVC --> MATCH["Matching and unit prices<br/>matching.py, units.py"]
    SVC --> DB[("SQLite<br/>price history, watchlist")]
    SVC -->|barcode lookup| OFF["Open Food Facts"]
```

**Matching barcodes across stores.** Woolworths reports GTIN-14 codes (e.g. `79310072000281`),
while the pack and Open Food Facts use EAN-13 (`9310072000282`). `gtin_key()` pads every code to
14 digits and drops the packaging-indicator and check digits, so both reduce to the same key.

**Telling product types apart.** Grocery names put the product type last: "Free Range
**Eggs**", "Egg **Pasta**", "Milk **Chocolate**", "Chocolate **Milk**". `categories.py` finds the
last product-type word in a name (longer phrases win ties, so "peanut butter" beats "butter";
anything after "in" or "with" is ignored, so "Tuna in Olive Oil" is seafood). It works from
names alone, so it treats every store and the sample data the same. Names with no known type
word get no category and are never hidden. If none of the results is the type the search
names ("chocolate" finding only chocolate biscuits), nothing is hidden.

**Choosing the unit to compare.** A search for "milk" also returns milk chocolate. The service
works out which unit the top-ranked results use (volume, in this case) and only compares
listings in that unit.

**Judging specials.** Prices are recorded whenever they're seen, which can be ten times one
day and then not for a week. `insights.py` turns the history into a daily series (each price
holds until the next one is seen), so the *usual price* is what the product cost on most days,
not what it cost when it was searched most. Today's price is then compared with the usual
price, the usual non-special price and the lowest price over the last 26 weeks. With fewer than
three observations or two weeks of history, no verdict is given. Sample data uses simulated
history, and its badges say so.

**Adding a store.** Subclass `StoreAdapter`, implement `search()` with a static parse method,
register it in `stores/__init__.py`, and add a parser test with a saved response.

## Limitations and responsible use

- This is a personal and portfolio project. It reads each store's public website, and sites
  change, so a scraper can stop working without notice. The parser tests and the Auto-mode
  fallback are there to make that obvious and harmless.
- **Bot protection.** Coles (Imperva) answers automated requests with a JavaScript challenge,
  and Woolworths sometimes refuses them with HTTP 503. PriceScout does not try to get past bot
  protection: it reports the block, waits before asking again, and shows last-seen or sample
  prices. A store that blocks you will usually work again later, or from a different network.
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
