# Architecture

How PriceScout AU is put together: the layers, the classes (UML), what happens during a search,
the database, and the algorithms behind the comparisons.

- [Layers](#layers)
- [Module map](#module-map)
- [UML class diagrams](#uml-class-diagrams)
  - [1. Service and store adapters](#1-service-and-store-adapters)
  - [2. Domain model](#2-domain-model)
  - [3. Tracking and the web API](#3-tracking-and-the-web-api)
  - [4. Comparison logic](#4-comparison-logic)
- [A search, step by step](#a-search-step-by-step)
- [Storage](#storage)
- [Key algorithms](#key-algorithms)
- [Front end](#front-end)

## Layers

```mermaid
flowchart TB
    subgraph Presentation
        UI["Browser UI<br/>static/index.html, app.js, basket.js"]
        API["Web API<br/>main.py (FastAPI)"]
        CLI["Daily check<br/>track.py (command line)"]
    end
    subgraph Application
        SVC["PriceService<br/>service.py"]
    end
    subgraph Logic["Comparison logic (pure functions, no I/O)"]
        LOGIC["units · matching · categories<br/>insights · basket"]
    end
    subgraph Infrastructure
        STORES["Store adapters<br/>stores/*.py"]
        DB[("SQLite<br/>history.py, watchlist.py")]
        SAMPLE["Sample catalog<br/>sample.py"]
        OFF["Open Food Facts<br/>barcode.py"]
    end
    UI --> API --> SVC
    CLI --> SVC
    SVC --> LOGIC
    SVC --> STORES & DB & SAMPLE & OFF
```

Dependencies point downwards only. The comparison logic modules do no I/O at all: they take
models in and return models out, which is why most of the test suite can exercise them directly
without a network, a database or a browser.

## Module map

| Module | Responsibility | I/O |
|---|---|---|
| `main.py` | FastAPI app: JSON endpoints under `/api`, static UI at `/` | HTTP in |
| `track.py` | Daily check of tracked searches, with a spaced retry for stores that failed | — |
| `service.py` | `PriceService`: searches stores concurrently, falls back, filters, ranks and summarises | via adapters |
| `stores/*.py` | One `StoreAdapter` per store: fetch a search page or API, parse it into `Offer`s | HTTP out |
| `sample.py` | Bundled illustrative dataset and simulated price history | reads JSON |
| `history.py` | Every live price seen, plus each whole listing for the last-seen fallback | SQLite |
| `watchlist.py` | Tracked searches and the result of each check | SQLite |
| `barcode.py` | Barcode to product name via Open Food Facts | HTTP out |
| `units.py` | Pack sizes from text, standard unit prices | — |
| `matching.py` | Relevance score, barcode keys, same-product grouping, the unit to compare in | — |
| `categories.py` | Product type from a name ("Egg **Pasta**" vs "Free Range **Eggs**") | — |
| `insights.py` | Verdict on a price or special from the listing's own history | — |
| `basket.py` | Shopping list totals, cheapest store and two-store split | — |
| `specials.py` | When a saved special has ended (weekly cycles, Sydney time) | — |
| `models.py` | Pydantic models shared by every layer and returned by the API | — |
| `config.py` | `Settings` from environment variables | env |

## UML class diagrams

The diagrams use standard UML notation, drawn with Mermaid so GitHub renders them:

| Notation | Meaning |
|---|---|
| `A <\|-- B` (hollow triangle) | B inherits from A |
| `A *-- B` (filled diamond) | A is made of B; B doesn't exist without A |
| `A o-- B` (hollow diamond) | A holds B, but B has a life of its own |
| `A --> B` | A refers to B |
| `A ..> B` (dashed) | A uses B (calls it, creates it, raises it) |
| `+` / `-` / `#` | public / private / protected (leading underscore in Python) |
| underlined, or `$` | class-level (static) member |
| italic, or `*` | abstract method |
| `?` after a type | may be `None` |
| `«module»` | a Python module of functions, drawn as a class |

`tests/test_docs.py` checks these diagrams against the code: every class in the package must
appear, every member drawn must exist, and every inheritance arrow must match the real base
class. A rename that isn't reflected here fails the build.

### 1. Service and store adapters

`PriceService` is the core. It owns the store adapters, the price history and the sample
catalog, and everything else talks to it. Each store is a subclass of `StoreAdapter` whose
parsing is a static method, so it can be tested against a saved response without any HTTP.

```mermaid
classDiagram
    direction LR
    class PriceService {
        +RELEVANCE_WINDOW: float$
        +adapters: dict~str, StoreAdapter~
        +catalog: SampleCatalog
        +history: PriceHistory
        -_cache: dict
        -_blocked_until: dict~str, float~
        -_block_streak: dict~str, int~
        +stores() list~StoreInfo~
        +search(query, mode, stores, limit) SearchResponse
        +search_barcode(code, mode, stores, limit) SearchResponse
        +basket(items, mode, stores) BasketResponse
        +summarise(query, mode, statuses, offers) SearchResponse
        +price_history(store, product_id, source) list~PricePoint~
        +price_insight(offer) PriceInsight?
        +clear_cooldown(keys)
        +aclose()
        -_search_store(key, query, mode, limit) tuple
        -_live_search(adapter, query, limit) list~Offer~
        -_last_seen(key, query, limit) list~Offer~
        -_check_cooldown(adapter)
        -_start_cooldown(key)
    }
    class service {
        <<module>>
        +build_service(settings) PriceService
        +describe_error(exc) str
    }
    class Settings {
        <<dataclass>>
        +stores: list~str~
        +db_path: Path
        +cache_ttl: float
        +min_interval: float
        +request_timeout: float
    }
    class StoreAdapter {
        <<abstract>>
        +key: str$
        +name: str$
        +homepage: str$
        +notes: str?$
        +specials_start: int?$
        -_client: AsyncClient
        -_min_interval: float
        -_last_request: float
        +info: StoreInfo
        +search(query, limit)* list~Offer~
        +aclose()
        #_request(method, url) Response
    }
    class WoolworthsStore {
        +SEARCH_URL: str$
        -_session_ready: bool
        +search(query, limit) list~Offer~
        +parse_search(data, limit)$ list~Offer~
        -_ensure_session()
    }
    class ColesStore {
        +search(query, limit) list~Offer~
        +parse_html(html, limit)$ list~Offer~
        +parse_results(results, limit)$ list~Offer~
    }
    class AldiStore {
        +search(query, limit) list~Offer~
        +parse_html(html, limit)$ list~Offer~
    }
    class CostcoStore {
        +SEARCH_URL: str$
        +search(query, limit) list~Offer~
        +parse_search(data, limit)$ list~Offer~
    }
    class AmazonStore {
        +search(query, limit) list~Offer~
        +parse_html(html, limit)$ list~Offer~
    }
    class StoreBlockedError {
        <<exception>>
    }
    class StorePageFormatError {
        <<exception>>
    }
    class StoreCoolingDown {
        <<exception>>
    }
    class SampleCatalog {
        +snapshot_date: str
        -_offers: list~Offer~
        -_min_relevance: float
        +search(store, query, limit) list~Offer~
        +find_by_barcode(code) Offer?
        +history(store, product_id, weeks) list~PricePoint~
    }
    class PriceHistory {
        -_conn: Connection
        -_min_gap: timedelta
        +record(offers) int
        +get(store, product_id, limit) list~PricePoint~
        +last_seen(store, since) list~Offer~
        +close()
    }

    StoreAdapter <|-- WoolworthsStore
    StoreAdapter <|-- ColesStore
    StoreAdapter <|-- AldiStore
    StoreAdapter <|-- CostcoStore
    StoreAdapter <|-- AmazonStore
    StoreBlockedError <|-- StoreCoolingDown

    PriceService "1" o-- "1..*" StoreAdapter : adapters
    PriceService "1" *-- "1" PriceHistory : history
    PriceService "1" --> "1" SampleCatalog : catalog
    service ..> Settings : reads
    service ..> PriceService : builds
    StoreAdapter ..> StoreBlockedError : raises
    StoreAdapter ..> StorePageFormatError : raises
    PriceService ..> StoreCoolingDown : raises
```

`StoreBlockedError` and `StorePageFormatError` are `RuntimeError`s. The adapters are aggregated
rather than composed because `build_service()` creates them and the service only borrows them
(tests pass in fakes); the service does close the price history it was given.

### 2. Domain model

These are the Pydantic models in `models.py`. They are passed between layers and returned by
the API as JSON, so this diagram is also the shape of every API response. The «enumeration»
classes other than `DataSource` are `Literal` type aliases.

```mermaid
classDiagram
    direction TB
    class Offer {
        +store: str
        +store_product_id: str
        +name: str
        +brand: str?
        +size: str?
        +price: float
        +was_price: float?
        +on_special: bool
        +special_text: str?
        +unit_price: UnitPrice?
        +barcode: str?
        +url: str?
        +image_url: str?
        +in_stock: bool
        +source: DataSource
        +fetched_at: datetime
        +relevance: float
        +rank: int
        +matched_by: str?
        +category: str?
        +insight: PriceInsight?
    }
    class UnitPrice {
        +price: float
        +per: str
        +dimension: Dimension
    }
    class PriceInsight {
        +verdict: Verdict
        +text: str
        +usual: float
        +lowest: float
        +weeks: int
        +real_saving: float?
        +simulated: bool
    }
    class PricePoint {
        +observed_at: datetime
        +price: float
        +on_special: bool
    }
    class StoreInfo {
        +key: str
        +name: str
        +homepage: str
        +notes: str?
    }
    class StoreStatus {
        +store: str
        +name: str
        +status: str
        +source: DataSource?
        +count: int
        +elapsed_ms: int
        +error: str?
    }
    class ProductGroup {
        +name: str
        +size: str?
        +offers: list~Offer~
        +cheapest_store: str
        +saving: float
    }
    class SearchResponse {
        +query: str
        +mode: Mode
        +barcode: str?
        +barcode_product: str?
        +stores: list~StoreStatus~
        +offers: list~Offer~
        +compare_per: str?
        +best_value: Offer?
        +cheapest: Offer?
        +store_best: list~Offer~
        +groups: list~ProductGroup~
        +message: str?
        +category: str?
        +hidden_other_categories: int
    }
    class BasketResponse {
        +mode: Mode
        +items: list~BasketItem~
        +totals: list~BasketStoreTotal~
        +best_store: str?
        +split: BasketSplit?
        +stores: list~StoreStatus~
        +message: str?
    }
    class BasketItem {
        +query: str
        +compare_size: str?
        +lines: list~BasketLine~
        +cheapest_store: str?
        +message: str?
    }
    class BasketLine {
        +store: str
        +offer: Offer
        +cost: float
        +exact_size: bool
    }
    class BasketStoreTotal {
        +store: str
        +name: str
        +total: float
        +found: int
        +missing: list~str~
    }
    class BasketSplit {
        +stores: list~str~
        +total: float
        +saving: float?
        +picks: list~str?~
    }
    class DataSource {
        <<enumeration>>
        LIVE
        SAMPLE
        CACHED
    }
    class Dimension {
        <<enumeration>>
        mass
        volume
        count
        sheets
    }
    class Mode {
        <<enumeration>>
        auto
        live
        sample
    }
    class Verdict {
        <<enumeration>>
        no_real_saving
        inflated_was
        lowest
        genuine
        above_usual
    }

    Offer "1" *-- "0..1" UnitPrice
    Offer "1" *-- "0..1" PriceInsight
    Offer --> DataSource
    UnitPrice --> Dimension
    PriceInsight --> Verdict
    SearchResponse "1" *-- "*" StoreStatus : stores
    SearchResponse "1" *-- "*" Offer : offers
    SearchResponse "1" *-- "*" ProductGroup : groups
    SearchResponse --> Mode
    ProductGroup "1" o-- "2..*" Offer
    StoreStatus --> DataSource
    BasketResponse "1" *-- "*" BasketItem : items
    BasketResponse "1" *-- "*" BasketStoreTotal : totals
    BasketResponse "1" *-- "0..1" BasketSplit : split
    BasketResponse "1" *-- "*" StoreStatus : stores
    BasketItem "1" *-- "*" BasketLine : lines
    BasketLine "*" --> "1" Offer : offer
```

`DataSource` says where a listing came from: `LIVE` (fetched just now), `CACHED` (the last live
price seen at a store that is currently failing) or `SAMPLE` (bundled illustrative data).

### 3. Tracking and the web API

The web API and the daily check are thin layers over `PriceService`. Tracked searches live in
their own SQLite tables, managed by `Watchlist`.

```mermaid
classDiagram
    direction LR
    class main {
        <<module>>
        +lifespan(app)
        +list_stores(request)
        +search(request, q, mode, stores, limit)
        +search_barcode(request, code, mode, stores, limit)
        +basket(request, body)
        +price_history(request, store, product_id, source)
        +list_watches(request)
        +add_watch(request, body)
        +remove_watch(request, watch_id)
        +check_watch(request, watch_id)
        +watch_history(request, watch_id)
    }
    class BasketIn {
        +items: list~str~
        +mode: Mode
        +stores: list~str~?
    }
    class WatchIn {
        +query: str
        +kind: WatchKind
        +stores: list~str~?
    }
    class track {
        <<module>>
        +run_watchlist(service, watchlist, retries, retry_delay, only, sleep) TrackSummary
        +describe(watch, result, previous, store_names) str
        +main(argv) int
    }
    class TrackSummary {
        <<dataclass>>
        +checked: int
        +lines: list~str~
        +stores_ok: int
        +stores_failed: int
        +ok: bool
    }
    class Watchlist {
        -_conn: Connection
        +add(query, kind, stores) Watch
        +remove(watch_id) bool
        +get(watch_id) Watch?
        +list() list~Watch~
        +history(watch_id, limit) list~WatchResult~
        +record(watch_id, response, checked_at) WatchResult
        +close()
        -_key(query, kind, stores)$ str
    }
    class Watch {
        +id: int
        +query: str
        +kind: WatchKind
        +stores: list~str~?
        +created_at: datetime
        +latest: WatchResult?
        +previous: WatchResult?
        +change: float?
    }
    class WatchResult {
        +checked_at: datetime
        +best_store: str?
        +best_name: str?
        +best_price: float?
        +unit_price: float?
        +per: str?
        +stores_ok: list~str~
        +stores_failed: list~str~
        +offer_count: int
    }
    class WatchKind {
        <<enumeration>>
        search
        barcode
    }
    class WatchlistFullError {
        <<exception>>
    }
    class PriceService

    main ..> PriceService : calls
    main ..> Watchlist : calls
    main ..> BasketIn : accepts
    main ..> WatchIn : accepts
    track ..> PriceService : calls
    track ..> Watchlist : calls
    track ..> TrackSummary : returns
    Watchlist "1" --> "*" Watch : manages
    Watch "1" *-- "0..2" WatchResult : latest, previous
    Watch --> WatchKind
    Watchlist ..> WatchlistFullError : raises
```

### 4. Comparison logic

The pure modules that decide what matches, what's comparable and what's cheapest. None of them
does I/O except `barcode`, which is here because of `BarcodeProduct`.

```mermaid
classDiagram
    direction LR
    class units {
        <<module>>
        +STANDARD_UNITS: dict$
        +parse_quantity(text) Quantity?
        +format_quantity(quantity) str
        +unit_price_for(price, quantity) UnitPrice?
        +unit_price_from_measure(price, measure) UnitPrice?
    }
    class Quantity {
        <<dataclass>>
        +amount: float
        +dimension: Dimension
        +same_size(other, tolerance) bool
    }
    class matching {
        <<module>>
        +normalise(text) str
        +keywords(text) set~str~
        +offer_text(offer) str
        +relevance(query, offer, matched) float
        +gtin_key(code) str?
        +same_product(a, b) bool
        +group_offers(offers) list~ProductGroup~
        +dominant_dimension(offers, top_per_store) Dimension?
    }
    class categories {
        <<module>>
        +CATEGORIES: dict$
        +categorise(name) str?
        +category_words(query) frozenset~str~
        +typed_relevance(query, offer) float
    }
    class insights {
        <<module>>
        +WINDOW_DAYS: int$
        +MIN_DAYS: int$
        +MIN_POINTS: int$
        +daily_prices(points, until) list~tuple~
        +assess(price, was_price, on_special, history, now, simulated) PriceInsight?
    }
    class basket {
        <<module>>
        +MAX_ITEMS: int$
        +offer_quantity(offer) Quantity?
        +compare_size(query, offers) Quantity?
        +price_item(query, response) BasketItem
        +compare_basket(queries, responses, mode, store_names) BasketResponse
    }
    class specials {
        <<module>>
        +WEDNESDAY: int$
        +MAX_SPECIAL_DAYS: int$
        +special_ends(seen_at, week_starts) datetime
        +still_current(offer, now, week_starts) bool
    }
    class barcode {
        <<module>>
        +clean_barcode(code) str?
        +lookup_barcode(code, timeout, transport) BarcodeProduct?
    }
    class BarcodeProduct {
        <<dataclass>>
        +code: str
        +name: str
        +brand: str?
        +quantity: str?
        +search_query: str
    }

    units ..> Quantity : creates
    matching ..> units : parses sizes
    categories ..> matching : scores relevance
    basket ..> units : scales to a size
    barcode ..> BarcodeProduct : returns
```

`PriceService` uses all of these; the arrows are left out to keep the diagram readable.

## A search, step by step

What happens for `GET /api/search?q=free range eggs&mode=auto`:

```mermaid
sequenceDiagram
    actor User
    participant UI as Browser (app.js)
    participant API as main.py
    participant S as PriceService
    participant A as StoreAdapter (x5)
    participant H as PriceHistory
    participant C as SampleCatalog

    User->>UI: searches "free range eggs"
    UI->>API: GET /api/search?q=...&mode=auto
    API->>S: search(query, "auto", stores)
    par every store at once
        S->>S: skip the store if it is cooling down after a block
        S->>A: search(query, limit)
        alt live results
            A-->>S: offers (source LIVE)
        else blocked, timed out or page changed
            A-->>S: error
            S->>S: start a cool-down if it was a block
            S->>H: last_seen(store, since 14 days ago)
            S->>S: drop specials whose week has ended
            alt relevant listings seen recently
                H-->>S: offers (source CACHED)
            else nothing recent
                S->>C: search(store, query)
                C-->>S: offers (source SAMPLE)
            end
        end
    end
    S->>H: record(live offers)
    S->>S: product type, relevance, hide other types, relevance floor
    S->>H: each listing's history
    S->>S: insights.assess() for each listing
    S->>S: summarise: unit to compare, best value, cheapest, same-product groups
    S-->>API: SearchResponse
    API-->>UI: JSON
    UI-->>User: results, badges and groups
```

In `live` mode a failing store simply reports an error; in `sample` mode no store is contacted.

## Storage

One SQLite file (`PRICESCOUT_DB`, default `pricescout.sqlite3`) holds two independent parts:
price history, written by every live search, and the watchlist, written by the daily check.

```mermaid
erDiagram
    observations {
        INTEGER id PK
        TEXT store
        TEXT product_id
        TEXT name
        REAL price
        INTEGER on_special
        TEXT observed_at "ISO 8601, UTC"
        TEXT offer_json "whole listing; NULL in rows from before last-seen"
    }
    watches {
        INTEGER id PK
        TEXT key UK "kind, normalised query and sorted stores"
        TEXT query
        TEXT kind "search or barcode"
        TEXT stores "comma separated; NULL means all stores"
        TEXT created_at
    }
    watch_results {
        INTEGER id PK
        INTEGER watch_id FK
        TEXT checked_at
        TEXT best_store
        TEXT best_name
        REAL best_price
        REAL unit_price
        TEXT per
        TEXT stores_ok
        TEXT stores_failed
        INTEGER offer_count
    }
    watches ||--o{ watch_results : "one row per check"
```

- `observations` skips a row when a product's price is unchanged and was recorded less than six
  hours ago, so repeated searches don't flood it. `offer_json` was added later; older databases
  are upgraded in place when opened.
- `watch_results.watch_id` is a foreign key by convention: `Watchlist.remove()` deletes a
  watch's results itself. Adding the same search twice returns the existing watch (the unique
  `key`), and at most 50 searches can be tracked.

## Key algorithms

### Unit prices and the unit to compare

`units.parse_quantity()` reads pack sizes from messy titles: `24 x 375mL`, `375ml x 24`,
`365g (Pack of 2)`, `Arnotts-6 PackX 200G`, `5,760 sheets`, `12 x 80 Wipes`. It ignores weight
ratings such as "Up to 5kg" and "4-8kg" on nappies, and "Size 2". Prices are converted to a
standard unit per dimension: $/100g, $/1L, $/each, $/100 sheets.

A search for "milk" also returns milk chocolate, and $/L can't be compared with $/100g.
`matching.dominant_dimension()` lets each store's three best-ranked results vote for their unit,
weighted by relevance, and only listings in the winning unit are compared.

### Relevance

`matching.relevance()` scores a listing from 0 to 1: 75% for how many of the search's keywords
it contains (plurals and sizes ignored) and 25% for fuzzy similarity (RapidFuzz token-set ratio).
It gains 0.1 when its size matches a size in the search, and loses 0.15 when it's a different
size of the same kind (1L when the search says 2L).
A result is kept if it scores at least 0.6 and is within 0.3 of the best result, so when some
listings match every word, the ones matching only half are dropped.

### Product types

Grocery names put the product type last: "Free Range **Eggs**", "Egg **Pasta**", "Milk
**Chocolate**", "Chocolate **Milk**". `categories.categorise()` finds the last product-type word
in a name:
- Longer phrases win ties, so "peanut butter" beats "butter" and "mini eggs" beats "egg".
- Anything after "in" or "with" is ignored, so "Tuna in Olive Oil" is seafood.
- Packaging words such as "rolls" and "wrap" don't count as bread.

A search that names a type keeps only that type. Names with no known type word are always kept,
and nothing is hidden if no result is the type searched for ("chocolate" finding only chocolate
biscuits). A listing of the searched type also counts the type words as matched, so "toilet
paper" finds "Toilet Tissue" and "egg pasta" finds "Egg Fettuccine".

### Same product at different stores

Two listings from different stores are the same product if their barcodes match. Woolworths
reports GTIN-14 (`79310072000281`) while packs and Open Food Facts use EAN-13 (`9310072000282`);
`gtin_key()` pads to 14 digits and drops the packaging-indicator and check digits so both give
the same key.

Without barcodes, the listings must have the same size (within 2%) and the same brand, and the
names must agree on both RapidFuzz token-set (90+) and token-sort (88+) ratios. Token-set alone
would match a generic "Moccona Instant Coffee 200g" to every Moccona flavour. House brands are
kept apart, so Coles milk is never "the same" as Woolworths milk. Matches are grouped with
union-find, keeping the cheapest listing per store.

### Shopping lists

Each item is priced for one *compare size* at every store: the size written in the item
("milk 2L"), or else the most common pack size in the results (the smaller one on a tie). A
store's cost is its best unit price scaled to that size, so a Costco 30-pack doesn't inflate
Costco's total against everyone else's 24-pack. Items no store has don't count against any
store. The best two-store split is found by trying every pair of stores and only shown when it
saves money (or when no single store has everything).

### Is this special real?

Prices are recorded whenever they're seen, which can be ten times in one day and then not for a
week. `insights.daily_prices()` turns the history into a daily series (each price holds until
the next one), so the *usual price* is what the product cost on most days. Today's own
observation is left out. Over the last 26 weeks, checked in this order:

| Verdict | Rule |
|---|---|
| `no_real_saving` | on special, but at or above the usual price |
| `inflated_was` | on special and cheaper than usual, but the "was" price is more than 2% above the usual regular price |
| `lowest` | at or below the lowest price in the window |
| `genuine` | on special and cheaper than usual by about what it claims |
| `above_usual` | not on special and more than 5% above usual |

There is no verdict until a price has been seen on at least three different days spanning two
weeks: searching several times in one day counts once.

### Blocked stores

When a store refuses a request (HTTP 401, 403, 429 or 503, or a bot-challenge page), it is left
alone for 10 minutes, doubling on each repeat block up to 2 hours; a success resets it. The daily
check's spaced retry is let through. In Auto mode a failing store shows its last-seen real prices
(up to 14 days old), and sample data only if there are none.

A saved special is only shown while it can still be on. Woolworths and Coles change their
specials overnight into Wednesday (`specials_start` on the adapter), so a special seen there
lasts until the next Wednesday midnight, Sydney time; other stores' specials are trusted for a
week. After that the listing is left out, because its price after the special isn't known.
Shelf prices that weren't on special stay for the full 14 days. See [decisions](decisions.md#4-dont-get-around-bot-protection)
for why the app doesn't try to get past bot protection.

## Front end

Plain HTML, CSS and JavaScript in `pricescout/static/`, served by FastAPI, with no build step.

- `app.js`: search, results, sorting, price history chart (SVG), the theme switch and tracked
  searches. `basket.js`: the shopping list panel. It is loaded after `app.js` and uses its helpers.
- Every string that comes from a store is inserted with `textContent` through the small `h()`
  helper, never as HTML, so a product name can't inject markup (there is a UI test for this).
- The theme is chosen by a small script in `<head>` before first paint, so dark mode never
  flashes white. Colours exist only as CSS variables in two palettes, and a test checks every
  text and background pair against the WCAG contrast minimum.
