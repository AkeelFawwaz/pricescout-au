# TODO

Planned work for PriceScout AU, roughly in priority order. Tick items off as they land.

## Next up

### New stores ✅
- [x] **Costco AU** (`costco.com.au`): uses the online shop's product search JSON API.
  - Business Delivery items (codes ending `_BD`) hide their price without a business login, so they're skipped.
  - Costco's `pricePerUnit` is unreliable (`ML` can mean per 100 mL, per mL or per bottle), so unit prices come from the pack size in the name; only `HG` and `EA` are used as a fallback.
  - Unit parsing now handles `12 x 120 Sheets`, `12 x 80 Wipes`, `2 x 27 Pants` and `200 Nappies`.
- [ ] ~~**Chemist Warehouse**~~: skipped for now. The site sits behind Cloudflare bot protection, so a scraper would be blocked most of the time.

### Dark mode ✅
- [x] Follow the system setting by default (`prefers-color-scheme: dark`)
- [x] Add a dark mode switch in the header, remembered in `localStorage` (until it is used, the page follows the system setting)
- [x] Use a dark palette through the existing CSS variables in `static/styles.css`, and check the contrast of the special, sample and best-value tags
- [x] Make the price history chart readable on a dark background
- [x] UI test: the page renders in dark mode with no hard-coded light colours left

### Daily automatic price check ✅
- [x] **Watchlist**: save searches or specific products to track (new SQLite table plus "Track this" buttons in the UI)
- [x] **CLI job** `python -m pricescout.track` that runs every watchlist search once, records prices to history, and exits
  - Space requests out, and retry later in the day if a store blocks the app
  - Log a short summary (stores ok or blocked, prices recorded)
- [x] **Scheduling**: Windows Task Scheduler running the CLI once a day (document the setup in the README)
  - GitHub Actions cron is not a good fit: stores tend to block cloud IPs, and the database would need to live somewhere
- [x] Show "last checked" times and a price-change summary (cheaper or dearer since yesterday) in the UI

## Later

- [x] **Is this special real?**: judge each price and special against the listing's own history (lowest in N weeks, not a real saving, inflated "was" price)
- [ ] **Price drop alerts**: notify when a tracked item falls below a target price or goes on special (email or push)
- [x] **Shopping-list mode**: cheapest store for a whole basket, or the cheapest split across two stores
- [ ] **Camera barcode scanning** in the web UI (`BarcodeDetector` API, with a fallback library for Safari). *On hold for now.*
- [x] **Product categories**, to stop false matches like "free range eggs" finding egg pasta. Done from product names (the last product-type word decides), which works the same for every store and the sample data. Stores' own category data could refine it later, but Woolworths and Coles were blocking requests, so their response formats couldn't be checked.
- [x] **CI**: GitHub Actions runs the tests (UI tests included) on Python 3.11 to 3.13 for every PR, with a status badge in the README
- [ ] **Docker** image and a deployment guide
- [x] **Documentation**: an architecture guide with UML class, sequence and database diagrams (a test checks the class diagrams against the code), an API reference, a development guide and design decisions, all in `docs/`
- [x] **More rigorous unit tests**: property-based tests (Hypothesis) for units, matching, categories, insights and baskets; every store adapter end to end; 100% line and branch coverage, checked by planting bugs. They found three real bugs: a crash on some Unicode titles, repeat searches counting as extra price history, and stored history that would sort wrongly if a time ever arrived in another time zone.
- [x] **Weekly specials in last-seen prices**: Woolworths and Coles change their specials every Wednesday, so a special saved from an earlier week is no longer shown as a current price when the store is blocked (`specials.py`). Other stores' saved specials are trusted for a week.
- [ ] **Specials seen only once**: a special price is assumed to last until the next observation, so with sparse history (a special seen once, months ago) a regular price can look "above usual". `specials.special_ends()` could now end a special at the close of its week in the daily price series too.
- [x] **Coles blocking**: Coles (Imperva) now answers every automated request with a JavaScript challenge, so a slower rate doesn't help, and getting past bot protection (a disguised headless browser) is off the table. Instead: a cool-down after a block (10 min, doubling to 2 h), and Auto mode shows the store's last-seen real prices before falling back to sample data.
