# TODO

Planned work for PriceScout AU, roughly in priority order. Tick items off as they land.

## Next up

### New stores
- [ ] **Costco AU** (`costco.com.au`)
  - Find out whether prices show without a membership login. If they don't, Costco can only use sample data.
  - Find how search results are delivered (JSON API, embedded page data, or HTML tiles) and pick the matching adapter style.
  - Bulk packs are the norm, so check the unit-price parsing on sizes like `2 x 3L` and `48 pack`.
  - Add a parser test from a saved response, plus sample entries in `data/sample_prices.json`.
- [ ] **Chemist Warehouse** (`chemistwarehouse.com.au`)
  - Mostly health, beauty and household items, which overlap with Woolworths and Coles on toiletries, baby products and vitamins.
  - Check whether its search page exposes structured data (JSON or embedded state) or needs HTML parsing.
  - New size formats to parse: tablets and capsules (`100 tablets`), `mL` liquids, multi-packs.
  - Decide whether it should be searched for every query or only when a "health & beauty" toggle is on, so grocery searches don't fill up with pharmacy results.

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

- [ ] **Price drop alerts**: notify when a tracked item falls below a target price or goes on special (email or push)
- [ ] **Shopping-list mode**: cheapest store for a whole basket, or the cheapest split across two stores
- [ ] **Camera barcode scanning** in the web UI (`BarcodeDetector` API, with a fallback library for Safari)
- [ ] **Product categories**, to stop false matches like "free range eggs" finding egg pasta (use the stores' category data where they provide it)
- [ ] **CI**: GitHub Actions to run the tests on every push, plus a status badge in the README
- [ ] **Docker** image and a deployment guide
- [ ] **Coles blocking**: investigate a slower request rate or a real-browser (Playwright) fallback for stores with bot protection
