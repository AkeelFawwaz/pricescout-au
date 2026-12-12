# Development guide

Setting up, testing and changing PriceScout AU. For how the code is organised, see
[architecture](architecture.md); for why it's built this way, see [design decisions](decisions.md).

- [Setup](#setup)
- [Project layout](#project-layout)
- [Tests](#tests)
- [Continuous integration](#continuous-integration)
- [Common changes](#common-changes)
- [Workflow](#workflow)

## Setup

Python 3.11 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python -m playwright install chromium   # once, for the browser UI tests and screenshots
uvicorn pricescout.main:app --reload    # http://127.0.0.1:8000, API docs at /docs
```

Use **Sample** mode in the UI (or `mode=sample` in the API) to work without contacting any
store. Settings are environment variables, listed in the [README](../README.md#settings-environment-variables-all-optional).

## Project layout

```
pricescout/
  main.py            FastAPI app: /api endpoints and the static UI
  service.py         PriceService: search every store, fall back, filter, rank, summarise
  stores/            one StoreAdapter per store (base.py has the shared HTTP plumbing)
  units.py           pack sizes and unit prices
  matching.py        relevance, barcode keys, same-product grouping
  categories.py      product type from a name
  insights.py        is this special real?
  basket.py          shopping list totals and two-store split
  history.py         price history (SQLite)
  watchlist.py       tracked searches (SQLite)
  track.py           daily check, also a command line (python -m pricescout.track)
  sample.py          sample catalog and simulated history
  barcode.py         Open Food Facts lookup
  models.py          Pydantic models shared by every layer
  config.py          settings from environment variables
  data/sample_prices.json
  static/            index.html, app.js, basket.js, styles.css
tests/               pytest suite (see below)
scripts/             screenshots, daily-check scheduling
docs/                these documents and the README screenshots
```

## Tests

```powershell
pytest                              # everything: about 500 tests, under a minute
pytest -m "not ui"                  # skip the browser tests (about 30 seconds)
pytest --cov=pricescout             # with line and branch coverage
pytest tests/test_units.py -k sheets
```

Nothing in the suite touches the real store websites: `tests/conftest.py` fails any test that
tries to make an outside network request. Tests that need a response use a saved copy of a real
one (the parser tests) or an `httpx.MockTransport`.

The suite has three kinds of test:

- **Example tests** pin down real cases: a real product title, a real store response, a price
  history that should get a particular verdict.
- **Property-based tests** (`test_*_properties.py`, using [Hypothesis](https://hypothesis.readthedocs.io))
  generate hundreds of inputs and check rules that must always hold, such as "the two-store
  split is never dearer than the cheapest two-store shop" or "searching twice in a day doesn't
  change a verdict". When one fails, Hypothesis shrinks it to the smallest failing input and
  remembers it in `.hypothesis/`, so the next run tries it first.
- **Browser tests** (`test_ui.py`, marked `ui`) drive the real UI in headless Chromium.

Coverage is 100% of lines and branches. That only shows every line ran, so the tests were also
checked by planting bugs in the core logic (a wrong comparison, a dropped rounding step, the
wrong end of a slice) and confirming that a test fails for each.

| File | Covers |
|---|---|
| `test_units.py`, `test_units_properties.py` | Pack-size parsing (`24 x 375mL`, `5,760 sheets`, nappy weight ratings) in every spelling, case and spacing; unit-price arithmetic; never crashing on any text |
| `test_matching.py`, `test_matching_properties.py` | Relevance and its size bonus, GTIN keys (EAN-13, GTIN-14, UPC-A), same-product grouping (symmetric, one listing per store, flavour variants and house brands kept apart) |
| `test_categories.py`, `test_categories_properties.py` | Product types from names (egg pasta vs eggs, "rolls" as packaging), the last-word and "in"/"with" rules, filtering |
| `test_insights.py`, `test_insights_properties.py` | Special verdicts, and that every verdict agrees with its own numbers whatever the history looks like |
| `test_basket.py`, `test_basket_properties.py` | Shopping lists: compare sizes, scaled costs, totals, the best store, and the two-store split checked against brute force |
| `test_parsers.py` | Each store's parser against trimmed copies of real responses |
| `test_adapters.py` | Each store's `search()` end to end: the request it sends, prices in cents, missing fields, result limits, blocked and changed pages |
| `test_http.py` | Rate limiting, block detection, Woolworths session retry, barcode lookup (mocked HTTP) |
| `test_service.py` | Best value vs cheapest, sample fallback, caching, history recording, how store failures are described |
| `test_blocking.py` | Blocked stores: cool-down and backoff, last-seen prices before sample data, old-database upgrade |
| `test_specials.py` | When a saved special has ended: Wednesday cycles in Sydney time, daylight saving, stores without a cycle |
| `test_history.py` | What gets recorded, repeat prices, and reading history back in time order whatever its time zone |
| `test_sample.py` | The sample data's promises: in-store barcode range, no misleading verdicts, simulated history |
| `test_watchlist.py` | Tracked searches, the daily check (retrying only what failed, price moves) and its command line |
| `test_api.py` | Endpoints and input validation |
| `test_theme_css.py` | Light and dark palettes: no stray colours, WCAG contrast for every text/background pair |
| `test_docs.py` | The UML diagrams match the code; links in the docs resolve |
| `test_ui.py` | Headless-browser tests: search, sorting, filters, barcode, basket, history chart, dark mode, tracking, markup injection, mobile layout |

`test_ui.py` is skipped if Playwright isn't installed. Set `UI_SCREENSHOTS=<folder>` to save a
screenshot at each step.

## Continuous integration

`.github/workflows/tests.yml` runs the whole suite, UI tests included, on Python 3.11, 3.12 and
3.13 for every pull request and every push to `main`. It runs the property tests with more
examples (`HYPOTHESIS_PROFILE=ci`), fails if coverage drops below 97%, and puts the line and
branch coverage on the run page. A pull request should only be merged when all three pass.

## Common changes

### Add a store

1. Create `pricescout/stores/<store>.py` with a `StoreAdapter` subclass. Set `key`, `name`,
   `homepage` and `notes`, and implement `search()` with `self._request()`, which spaces requests
   out and turns refusals into `StoreBlockedError`.
2. Put the parsing in a separate method (`parse_html()` or `parse_search()`) that takes the page
   or JSON, returns `Offer`s and doesn't touch the network
   ([why](decisions.md#2-store-adapters-with-separate-parse-functions)). Raise
   `StorePageFormatError` if the page doesn't look as expected.
3. Register it in `stores/__init__.py` (`ALL_STORES`) and add its key to the default in `config.py`.
4. Save a real response, trim it to a few products, and add parser tests to `test_parsers.py`:
   a normal item, a special, an item without a price, and anything unusual about the store.
5. Add a few illustrative items to `data/sample_prices.json`. Their barcodes, if any, must start
   with 2 (the GS1 internal-use range), so they can't collide with real products.
6. Add the class to diagram 1 in [architecture](architecture.md#1-service-and-store-adapters).
   `test_docs.py` fails until you do.
7. Update the store list in the README and the store counts in `test_ui.py`.

Check the store's terms first, and don't try to get past bot protection
([why](decisions.md#4-dont-get-around-bot-protection)).

### Add a product type or keyword

Add it to `CATEGORIES` in `categories.py`. Write keywords in the singular when a plain "s" or
"es" makes the plural. Avoid words that are also packaging ("roll", "pack", "wrap") or a common
modifier. Add cases to the table in `test_categories.py`, including at least one name the new
word must **not** change.

### Change an API model

Change it in `models.py`, then draw the field in [diagram 2](architecture.md#2-domain-model) and
describe it in [the API reference](api.md). `test_docs.py` checks the diagram has exactly the
model's fields.

### Update the README screenshots

```powershell
python scripts/screenshots.py
```

It starts the app in Sample mode against a throwaway database and writes `docs/images/*.png`.
Look at the images before committing them.

## Workflow

- Branch from `main` for each change and open a pull request back into `main`. Avoid basing one
  pull request on another's branch: if the first is merged elsewhere, the second goes with it.
- Keep commits small and about one thing, with a message that says why.
- Don't commit `.claude/settings.local.json`, databases (`*.sqlite3`), `logs/` or coverage output;
  `.gitignore` covers them.
