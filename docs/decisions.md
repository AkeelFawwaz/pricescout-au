# Design decisions

Short records of the choices that shape PriceScout AU: what was decided, why, and what it costs.
New decisions go at the end. A decision that's later replaced is marked as replaced, not deleted.

1. [No build step for the front end](#1-no-build-step-for-the-front-end)
2. [Store adapters with separate parse functions](#2-store-adapters-with-separate-parse-functions)
3. [Compare unit prices, in one unit per search](#3-compare-unit-prices-in-one-unit-per-search)
4. [Don't get around bot protection](#4-dont-get-around-bot-protection)
5. [Sample data can't be mistaken for real prices](#5-sample-data-cant-be-mistaken-for-real-prices)
6. [Product types come from names](#6-product-types-come-from-names)
7. [Shopping lists price one size everywhere](#7-shopping-lists-price-one-size-everywhere)
8. [Costco unit prices come from product names](#8-costco-unit-prices-come-from-product-names)
9. [SQLite with plain SQL](#9-sqlite-with-plain-sql)
10. [The daily check runs on your own computer](#10-the-daily-check-runs-on-your-own-computer)
11. [Diagrams are checked by tests, not generated](#11-diagrams-are-checked-by-tests-not-generated)

## 1. No build step for the front end

**Decision.** The UI is plain HTML, CSS and JavaScript served by FastAPI. There's no framework,
bundler or npm.

**Why.** The UI is a search box, a results list, a chart and two panels. A framework would add a
second toolchain, a build step in CI and more dependencies to keep up to date, for little gain.
`pip install` is the only setup.

**Trade-off.** Without components, the code builds the DOM itself. The small `h()` helper keeps
that short and safe: it only ever sets text with `textContent`, so a product name from a store
can't inject markup. The Playwright UI tests catch what a framework's tooling otherwise would.

## 2. Store adapters with separate parse functions

**Decision.** Each store is a `StoreAdapter` subclass. `search()` makes the requests. A separate
parse method (`parse_html()`, `parse_results()` or `parse_search()`) turns a page or JSON into
`Offer`s without touching the network. The base class handles what every store needs: spacing
requests and recognising refusals.

**Why.** Store sites change without notice, and tests can't contact them. A parse function can
be tested against a saved, trimmed copy of a real response. When a site changes, saving the new
response reproduces the failure in a test.

**Trade-off.** Saved responses go stale. A passing parser test shows the parser handles the format
as it was when the response was saved, not that the site still uses it. A changed site shows up
at run time as `StorePageFormatError` in that store's status.

## 3. Compare unit prices, in one unit per search

**Decision.** Every listing gets a price per standard unit ($/100g, $/1L, $/each or $/100
sheets). A search compares listings in one unit only, chosen by a relevance-weighted vote of each
store's three best-ranked results.

**Why.** Shelf prices of different pack sizes mislead: 3L of milk costs more than 2L but less per
litre. And results mix units: a search for "milk" also returns milk chocolate, priced per 100g.

**Trade-off.** A listing whose size can't be read has no unit price and sorts last. Listings in
another unit are shown but not compared.

## 4. Don't get around bot protection

**Decision.** When a store refuses a request (HTTP 401, 403, 429 or 503, or a challenge page),
PriceScout says so, leaves that store alone for a while (10 minutes, doubling on each repeat
block up to 2 hours), and shows the last real prices it saw there, or sample data. It doesn't
solve challenges, drive a disguised headless browser, rotate IP addresses or reuse cookies from
a real browser session.

**Why.** A store that puts up bot protection has said it doesn't want automated visitors, and
most stores' terms say the same. Getting around it would ignore that, and it's an arms race a
personal project would lose anyway. The engineering problem worth solving is making a block
visible and harmless.

**Trade-off.** From some networks Coles (an Imperva JavaScript challenge) and Woolworths (HTTP
503) are live only some of the time. Requests do send a standard set of browser headers, so
sites serve their normal pages; nothing more is done to look like a person. Amazon's conditions
of use prohibit scraping, which the README says plainly; `PRICESCOUT_STORES` can leave it out.

## 5. Sample data can't be mistaken for real prices

**Decision.**
- The bundled prices are illustrative, and every sample listing is marked "Sample data" in the UI
  and `"source": "sample"` in the API.
- Sample barcodes use the GS1 restricted-circulation range (starting with 2), which is for
  in-store use, so they can't collide with real product barcodes.
- Sample price history is simulated, and verdicts based on it say so ("Simulated history" in the
  UI, `"simulated": true` in the API).
- The simulated history treats each item's "was" price as its regular price. Sample data
  therefore never shows a real store inflating a "was" price or running a special that isn't one.

**Why.** The demo has to work when stores block the scraper, but it shows real stores' names.
Made-up prices next to a real store's name must not read as a claim about that store.

**Trade-off.** Sample mode can't demonstrate the "inflated was price" and "not a real saving"
badges. Unit tests cover those verdicts instead.

## 6. Product types come from names

**Decision.** A listing's product type is read from its name: the last product-type word wins,
longer phrases win ties, and anything after "in" or "with" is ignored. Stores' own category data
isn't used.

**Why.** Category data differs from store to store or isn't in the search results at all, and
sample data has none. Grocery names reliably end with what the product is ("Egg Pasta",
"Chocolate Milk"), so one rule treats every store the same and is easy to test with a table of
names.

**Trade-off.** A name that doesn't follow the pattern gets no type, or the wrong one. Two rules
keep that cheap: listings with no type are never hidden, and a search only filters by type when
at least one result is of that type. The keyword lists are maintained by hand.

## 7. Shopping lists price one size everywhere

**Decision.** Each list item is priced for one *compare size* at every store: the size written in
the item, or else the most common pack size in the results (the smaller on a tie). A store's cost
is its best unit price times that size.

**Why.** Adding up shelf prices penalises a store for selling a bigger pack: Costco's 30-pack would
make its basket look dearer than everyone else's 24-pack.

**Trade-off.** A total isn't what you'd pay at the till when a store only sells a different
size. Those lines are marked with an asterisk and the real pack and price, and `exact_size` is
`false` in the API.

## 8. Costco unit prices come from product names

**Decision.** Costco unit prices are worked out from the pack size in the product name, as for
every other store. Costco's own `pricePerUnit` is used only for the two unit codes that checked
out (per 100g and each), and only when the name has no size.

**Why.** Costco's per-unit figures are inconsistent: "ML" means per 100 mL on some products and
per mL or per bottle on others. A wrong unit price would put a product first or last in every
comparison.

**Trade-off.** A Costco item with no readable size and no trusted unit code has no unit price.

## 9. SQLite with plain SQL

**Decision.** Price history and tracked searches share one SQLite file, accessed through Python's
`sqlite3` with hand-written SQL and a lock per connection. Schema changes are additive and
applied on startup (`ALTER TABLE … ADD COLUMN` when an older database lacks a column).

**Why.** There are three tables and one local user, and there's no server to run. An ORM and a
migration tool would be more code than the queries themselves.

**Trade-off.** There's no migration history. A change that isn't additive needs its own upgrade
code and a test that starts from an old database, as `test_blocking.py` has for the
`offer_json` column.

## 10. The daily check runs on your own computer

**Decision.** The daily price check runs from Windows Task Scheduler on the user's computer
(`scripts/register_daily_task.ps1`), not as a scheduled GitHub Actions workflow.

**Why.**
- Price history and tracked searches are a local SQLite file, which a cloud job would have to
  download and save back every day.
- Bot protection is more likely to refuse requests from data-centre addresses than from a home
  connection.
- GitHub Actions is kept for the tests, which never touch the network.

**Trade-off.** Checks only run while the computer is on (a missed check runs when it's next on),
and the script is for Windows. Elsewhere, `cron` can run `python -m pricescout.track`.

## 11. Diagrams are checked by tests, not generated

**Decision.** The UML class diagrams in [architecture](architecture.md#uml-class-diagrams) are
written by hand, and `tests/test_docs.py` checks them against the code:
- every public class is drawn;
- every drawn member exists;
- API models are drawn with exactly their fields;
- inheritance arrows match the code.

**Why.** Generated diagrams draw everything and become unreadable, while hand-drawn ones drift
out of date. Hand-written and tested, they can leave out detail and still be correct: renaming a
method or adding an API field fails the build until the diagram is updated.

**Trade-off.** The test reads Mermaid with regular expressions and understands only the subset
the diagrams use. It checks names, not types or multiplicities.
