# API reference

PriceScout's web UI is built entirely on this JSON API, so anything the UI does can be scripted.
While the app is running, interactive docs generated from the code are at
http://127.0.0.1:8000/docs (Swagger UI) and http://127.0.0.1:8000/redoc.

The examples below are real responses from Sample mode, shortened where marked `…`; the
`insight` and tracked-search results are illustrative, since they need live price history.
Every response type is drawn in the [domain model diagram](architecture.md#2-domain-model).

- [Conventions](#conventions)
- [Stores](#stores): `GET /api/stores`
- [Search](#search): `GET /api/search`
- [Barcode search](#barcode-search): `GET /api/barcode/{code}`
- [Shopping list](#shopping-list): `POST /api/basket`
- [Price history](#price-history): `GET /api/history/{store}/{product_id}`
- [Tracked searches](#tracked-searches): `/api/watchlist`

## Conventions

| Parameter | Values | Meaning |
|---|---|---|
| `mode` | `auto` (default), `live`, `sample` | `live`: real prices only; a failing store returns no results. `sample`: bundled demo data, no store is contacted. `auto`: live, and for a failing store its last-seen real prices (up to 14 days old; specials only until their special week ends), else sample data. |
| `stores` | store keys, e.g. `coles,aldi` | Which stores to search. Default: every configured store. In query strings it's comma separated; in JSON bodies it's a list. |
| `limit` | 1 to 36, default 10 | Results per store, before filtering. |

**Where a listing came from.** Each listing's `source` is `live`, `cached` (the last live price
seen at a store that is failing right now; `fetched_at` says when) or `sample`.

**Errors.** Invalid input returns HTTP 422. Errors raised by PriceScout's own checks have a
string `detail`:

```json
{ "detail": "Unknown store(s): bunnings. Choose from: woolworths, coles, aldi, costco, amazon." }
```

Errors from FastAPI's request validation have a list:

```json
{ "detail": [ { "type": "string_too_short", "loc": ["query", "q"], "msg": "String should have at least 2 characters" } ] }
```

A store failing is **not** an HTTP error. The search still returns 200, and that store's entry in
`stores` explains what happened (see [Search](#search)).

## Stores

`GET /api/stores` lists the configured stores (set with `PRICESCOUT_STORES`).

```json
[
  {
    "key": "woolworths",
    "name": "Woolworths",
    "homepage": "https://www.woolworths.com.au/",
    "notes": "Online prices; specials and barcodes come from the site's search API."
  },
  …
]
```

## Search

`GET /api/search?q={text}&mode={mode}&stores={keys}&limit={n}`

| Parameter | Required | Rules |
|---|---|---|
| `q` | yes | 2 to 100 characters, e.g. `full cream milk 2L` |
| `mode`, `stores`, `limit` | no | see [Conventions](#conventions) |

Example: `GET /api/search?q=free range eggs&mode=sample`

```json
{
  "query": "free range eggs",
  "mode": "sample",
  "barcode": null,
  "barcode_product": null,
  "stores": [
    { "store": "woolworths", "name": "Woolworths", "status": "ok", "source": "sample", "count": 1, "elapsed_ms": 3, "error": null },
    …
  ],
  "offers": [
    {
      "store": "aldi",
      "store_product_id": "s-al-003",
      "name": "Lodge Farms Free Range Eggs 12 Pack 700g",
      "brand": "Lodge Farms",
      "size": "12 pack",
      "price": 5.99,
      "was_price": null,
      "on_special": false,
      "special_text": null,
      "unit_price": { "price": 0.4992, "per": "each", "dimension": "count" },
      "barcode": null,
      "url": null,
      "image_url": null,
      "in_stock": true,
      "source": "sample",
      "fetched_at": "2026-12-01T00:00:00Z",
      "relevance": 1.0,
      "rank": 0,
      "matched_by": "name",
      "category": "eggs",
      "insight": null
    },
    …
  ],
  "compare_per": "each",
  "best_value": { … },
  "cheapest": { … },
  "store_best": [ … ],
  "groups": [ … ],
  "message": null,
  "category": "eggs",
  "hidden_other_categories": 1
}
```

| Field | Meaning |
|---|---|
| `stores[]` | One entry per store searched. `status` is `ok`, `fallback` (live failed; `source` says whether `cached` or `sample` results are shown, and `error` why) or `error` (live failed and nothing was shown). |
| `offers[]` | Relevant listings, best unit price first. Listings in a different unit (e.g. $/100g when comparing $/L) come last. |
| `offers[].unit_price` | Price per standard unit: `100g`, `1L`, `each` or `100 sheets`. `null` if the pack size couldn't be read. |
| `offers[].relevance` | 0 to 1: how well the listing matches the search. `rank` is the store's own ordering. |
| `offers[].category` | Product type read from the name, e.g. `eggs`, `pasta & noodles`, or `null`. |
| `offers[].insight` | Verdict on the price from the listing's own history, or `null`: see below. |
| `compare_per` | The unit the comparison uses, e.g. `1L`. |
| `best_value` | Lowest unit price. `cheapest`: lowest shelf price among comparable listings. |
| `store_best[]` | Each store's best unit price, best first. |
| `groups[]` | The same product found at two or more stores: `name`, `size`, `offers` (cheapest per store, cheapest first), `cheapest_store`, `saving` (dearest minus cheapest shelf price). |
| `category`, `hidden_other_categories` | The product type the search named, and how many matching listings of other types were left out. |
| `message` | e.g. `"No matching products found."` |

**`insight`**, when there's enough history (prices seen on at least three different days, spanning
two weeks):

```json
{
  "verdict": "inflated_was",
  "text": "Real saving $0.50, not $1.50: usually $4.00",
  "usual": 4.0,
  "lowest": 3.2,
  "weeks": 9,
  "real_saving": 0.5,
  "simulated": false
}
```

`verdict` is one of `no_real_saving`, `inflated_was`, `lowest`, `genuine`, `above_usual`
([rules](architecture.md#is-this-special-real)). `simulated` is `true` for sample data, whose
history is made up.

## Barcode search

`GET /api/barcode/{code}?mode={mode}&stores={keys}&limit={n}`

`code` is 8 to 14 digits (spaces and dashes are ignored). The barcode is looked up in
[Open Food Facts](https://world.openfoodfacts.org) (or the sample data), then every store is
searched for that product's name. The response is a [search response](#search) with these
fields also set:

| Field | Meaning |
|---|---|
| `barcode` | The barcode searched for. |
| `barcode_product` | The product name searched for, e.g. `"Moccona Classic Medium Roast Freeze Dried Instant Coffee 200g"`. |
| `offers[].matched_by` | `"barcode"` when the store published the same barcode (Woolworths does), else `"name"`. |

An invalid code returns 422 `"A barcode has 8 to 14 digits."`. An unknown barcode returns 200
with no offers and a `message` suggesting a name search.

## Shopping list

`POST /api/basket`

```json
{ "items": ["milk 2L", "weet-bix"], "mode": "sample", "stores": null }
```

| Field | Rules |
|---|---|
| `items` | 1 to 15 product names or barcodes, each at most 100 characters. Blank and 1-character lines are ignored; duplicates (ignoring case and spacing) are merged. |
| `mode` | see [Conventions](#conventions) |
| `stores` | list of store keys, or `null` for all |

Response (offers shortened):

```json
{
  "mode": "sample",
  "items": [
    {
      "query": "milk 2L",
      "compare_size": "2L",
      "lines": [
        { "store": "coles", "offer": { … }, "cost": 3.3, "exact_size": false },
        { "store": "aldi", "offer": { … }, "cost": 3.39, "exact_size": true },
        { "store": "woolworths", "offer": { … }, "cost": 3.4, "exact_size": true }
      ],
      "cheapest_store": "coles",
      "message": null
    },
    …
  ],
  "totals": [
    { "store": "coles", "name": "Coles", "total": 10.8, "found": 2, "missing": [] },
    { "store": "woolworths", "name": "Woolworths", "total": 10.9, "found": 2, "missing": [] },
    { "store": "aldi", "name": "Aldi", "total": 3.39, "found": 1, "missing": ["weet-bix"] },
    …
  ],
  "best_store": "coles",
  "split": { "stores": ["coles", "costco"], "total": 9.3, "saving": 1.5, "picks": ["coles", "costco"] },
  "stores": [ … ],
  "message": null
}
```

| Field | Meaning |
|---|---|
| `items[].compare_size` | The size every store is priced for: from the item text, or the most common pack size. |
| `items[].lines[].cost` | That store's best unit price scaled to `compare_size`. `exact_size` is `false` when the listing is a different pack (the 3L Coles milk above, priced for 2L). |
| `totals[]` | Per store: total of the items it has, how many it `found`, and which are `missing`. Stores with every item come first, cheapest first. |
| `best_store` | Cheapest store that has every item, or `null`. |
| `split` | Cheapest way to buy everything from two stores. `picks[i]` is the store for `items[i]` (`null` for items no store has). Only present when it saves money, or when no single store has everything (`saving` is then `null`). |
| `stores[]` | Each store's status, merged across all items (worst status wins). |

## Price history

`GET /api/history/{store}/{product_id}?source={live|cached|sample}`

Every price recorded for one listing, oldest first. Use the listing's own `source`: `sample`
returns 26 weeks of simulated history, and `live` or `cached` return the recorded history. An
unknown listing returns `[]`.

```json
[
  { "observed_at": "2026-06-02T00:00:00Z", "price": 13.5, "on_special": true },
  { "observed_at": "2026-06-09T00:00:00Z", "price": 18.0, "on_special": false },
  …
  { "observed_at": "2026-12-01T00:00:00Z", "price": 13.0, "on_special": true }
]
```

## Tracked searches

Searches checked with live prices by the [daily check](../README.md#daily-price-check).

| Request | Response |
|---|---|
| `GET /api/watchlist` | 200, every tracked search with its latest and previous result |
| `POST /api/watchlist` `{"query": "weet-bix", "kind": "search", "stores": ["coles", "aldi"]}` | 201, the tracked search. Adding one that exists returns it unchanged. |
| `DELETE /api/watchlist/{id}` | 204, or 404 if there's no such id |
| `POST /api/watchlist/{id}/check` | 200, the tracked search after checking it now with live prices (no retry) |
| `GET /api/watchlist/{id}/history` | 200, every check of it (up to a year), oldest first |

`kind` is `search` (default) or `barcode`. `stores` is optional; naming every store is stored as
"all stores", so stores added later are included. Errors: 422 for a query under 2 or over 100
characters, an invalid barcode or an unknown store; 409 when 50 searches are already tracked;
404 for an unknown id.

```json
{
  "id": 1,
  "query": "weet-bix",
  "kind": "search",
  "stores": ["coles", "aldi"],
  "created_at": "2026-12-09T02:39:22.670265Z",
  "latest": {
    "checked_at": "…",
    "best_store": "coles",
    "best_name": "Sanitarium Weet-Bix Breakfast Cereal",
    "best_price": 7.5,
    "unit_price": 0.625,
    "per": "100g",
    "stores_ok": ["coles"],
    "stores_failed": ["aldi"],
    "offer_count": 1
  },
  "previous": null,
  "change": null
}
```

`change` is the difference in best unit price since the previous check (negative means
cheaper), or `null` when there's nothing to compare.
