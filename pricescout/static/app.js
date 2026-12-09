// PriceScout front end: plain JS, no build step.
// Every string from a store is inserted with textContent (via h()), never as HTML.

const $ = (sel) => document.querySelector(sel);
const money = (n) => (n == null ? "" : `$${n.toFixed(2)}`);
// Tiny unit prices get a third decimal ($0.047 each), but only when it carries information.
const unitMoney = (n) => (n < 1 && Math.round(n * 1000) % 10 !== 0 ? n.toFixed(3) : n.toFixed(2));
const unitText = (u) => (u ? `$${unitMoney(u.price)} / ${u.per}` : "");
let stores = {};      // key -> StoreInfo
let lastResponse = null;
let currentSearch = null; // {query, kind, stores} of the search on screen
let watches = [];         // tracked searches from /api/watchlist

// Where a price came from when it isn't live: sample data, or the store's last real prices
// (shown while the store is blocking us or down).
const fallbackText = (s) => (s.source === "cached" ? "showing prices last seen there" : "showing sample");
const seenDate = (iso) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function sourceTag(o, short = false) {
  if (o.source === "sample") return h("span", { class: "tag sample" }, short ? "sample" : "Sample data");
  if (o.source === "cached") {
    return h("span", { class: "tag sample", title: "The store couldn't be reached, so this is the last price PriceScout saw there." },
      `Last seen ${seenDate(o.fetched_at)}`);
  }
  return null;
}

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

const storeName = (key) => stores[key]?.name ?? key;

async function loadStores() {
  const list = await fetch("/api/stores").then((r) => r.json());
  const box = $("#store-toggles");
  for (const s of list) {
    stores[s.key] = s;
    box.append(h("label", { title: s.notes || "" },
      h("input", { type: "checkbox", name: "store", value: s.key, checked: true }),
      h("span", {}, s.name)));
  }
}

function selectedStores() {
  return [...document.querySelectorAll('input[name="store"]:checked')].map((i) => i.value);
}

async function runSearch(query) {
  query = query.trim();
  if (query.length < 2) return;
  const mode = document.querySelector('input[name="mode"]:checked').value;
  const params = new URLSearchParams({ mode });
  const chosen = selectedStores();
  if (chosen.length && chosen.length < Object.keys(stores).length) params.set("stores", chosen.join(","));

  const digits = query.replace(/[\s-]/g, "");
  const isBarcode = /^\d{8,14}$/.test(digits);
  const url = isBarcode ? `/api/barcode/${digits}?${params}` : `/api/search?${params}&q=${encodeURIComponent(query)}`;

  $("#results").hidden = true;
  $("#loading").hidden = false;
  $("#go").disabled = true;
  try {
    const res = await fetch(url);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail?.[0]?.msg || data.detail || res.statusText);
    lastResponse = data;
    currentSearch = { query: isBarcode ? digits : query, kind: isBarcode ? "barcode" : "search", stores: chosen.length < Object.keys(stores).length ? chosen : null };
    render(data);
    updateTrackButton();
    history.replaceState(null, "", `?q=${encodeURIComponent(query)}&mode=${mode}`);
  } catch (err) {
    lastResponse = null;
    renderError(err.message);
  } finally {
    $("#loading").hidden = true;
    $("#go").disabled = false;
  }
}

function renderError(msg) {
  $("#results").hidden = false;
  $("#store-status").replaceChildren();
  $("#summary").replaceChildren();
  $("#groups-section").hidden = true;
  $("#all-section").hidden = true;
  showMessage(`Something went wrong: ${msg}`);
}

function showMessage(text) {
  const m = $("#message");
  m.hidden = !text;
  m.textContent = text || "";
}

function render(data) {
  $("#results").hidden = false;

  $("#store-status").replaceChildren(...data.stores.map((s) => {
    const label = s.status === "ok"
      ? `${s.source === "sample" ? "sample" : "live"} · ${s.count} found · ${(s.elapsed_ms / 1000).toFixed(1)}s`
      : s.status === "fallback" ? `live failed (${s.error}), ${fallbackText(s)}` : `failed: ${s.error}`;
    return h("span", { class: `chip ${s.status}` }, h("strong", {}, s.name), " ", h("small", {}, label));
  }));

  const notes = [];
  if (data.barcode) notes.push(data.barcode_product ? `Barcode ${data.barcode}: searching for “${data.barcode_product}”.` : "");
  if (data.message) notes.push(data.message);
  showMessage(notes.filter(Boolean).join(" "));

  renderSummary(data);
  renderGroups(data.groups);
  renderOffers();
}

function renderSummary(data) {
  const cards = [];
  if (data.best_value) {
    const o = data.best_value;
    cards.push(h("div", { class: "card best" },
      h("h3", {}, `Best value (per ${data.compare_per})`),
      h("div", { class: "store-name" }, storeName(o.store)),
      h("div", { class: "big" }, unitText(o.unit_price)),
      h("div", {}, `${o.name} — ${money(o.price)} `, sourceTag(o, true))));
  }
  const sameListing = (a, b) => a && b && a.store === b.store && a.store_product_id === b.store_product_id;
  if (data.cheapest && !sameListing(data.cheapest, data.best_value)) {
    const o = data.cheapest;
    cards.push(h("div", { class: "card" },
      h("h3", {}, "Lowest shelf price"),
      h("div", { class: "store-name" }, storeName(o.store)),
      h("div", { class: "big" }, money(o.price)),
      h("div", {}, `${o.name}${o.size ? ` (${o.size})` : ""}`)));
  }
  if (data.store_best.length > 1) {
    const best = data.store_best[0].unit_price.price;
    cards.push(h("div", { class: "card" },
      h("h3", {}, `Cheapest per ${data.compare_per} at each store`),
      h("table", { class: "store-table" }, h("tbody", {}, data.store_best.map((o, i) => h("tr", {},
        h("td", {}, storeName(o.store)),
        h("td", {}, unitText(o.unit_price)),
        h("td", { class: "muted" }, i === 0 ? "cheapest" : `+${Math.round((o.unit_price.price / best - 1) * 100)}%`)))))));
  }
  $("#summary").replaceChildren(...cards);
}

function renderGroups(groups) {
  $("#groups-section").hidden = !groups.length;
  $("#groups").replaceChildren(...groups.map((g) => h("div", { class: "card group" },
    h("div", { class: "title" }, g.name, g.size && !g.name.includes(g.size) ? ` · ${g.size}` : ""),
    h("table", { class: "store-table" }, h("tbody", {}, g.offers.map((o, i) => h("tr", {},
      h("td", {}, storeName(o.store), o.on_special ? h("span", { class: "tag special" }, " special") : null),
      h("td", {}, i === 0 ? h("strong", {}, money(o.price)) : money(o.price)))))),
    g.saving > 0 ? h("div", { class: "saving" }, `Save ${money(g.saving)} at ${storeName(g.cheapest_store)}`) : null)));
}

function sortedOffers() {
  const offers = [...(lastResponse?.offers ?? [])];
  const by = $("#sort").value;
  if (by === "price") offers.sort((a, b) => a.price - b.price);
  else if (by === "relevance") offers.sort((a, b) => b.relevance - a.relevance || a.rank - b.rank);
  else if (by === "store") offers.sort((a, b) => a.store.localeCompare(b.store) || a.rank - b.rank);
  return offers; // "unit" is the server's order
}

// Verdict on today's price from the listing's own history (pricescout/insights.py).
const WARNING_VERDICTS = new Set(["no_real_saving", "inflated_was", "above_usual"]);

function insightTag(insight) {
  if (!insight) return null;
  const basis = `Based on ${insight.weeks} weeks of ${insight.simulated ? "simulated (sample data)" : "recorded"} price history. ` +
    `Usual price ${money(insight.usual)}, lowest ${money(insight.lowest)}.`;
  const kind = WARNING_VERDICTS.has(insight.verdict) ? "insight-warn" : "insight-good";
  return h("span", { class: `tag ${kind}`, title: basis, "data-verdict": insight.verdict }, insight.text);
}

function renderOffers() {
  const offers = sortedOffers();
  $("#all-section").hidden = !offers.length;
  const hidden = lastResponse?.hidden_other_categories || 0;
  $("#count").textContent = `(${offers.length})` + (hidden
    ? ` · ${lastResponse.category} only: ${hidden} other product${hidden === 1 ? "" : "s"} hidden`
    : "");
  const best = lastResponse?.best_value;
  $("#offers").replaceChildren(...offers.map((o) => {
    const isBest = best && o.store === best.store && o.store_product_id === best.store_product_id;
    const li = h("li", { class: `offer${isBest ? " is-best" : ""}` },
      o.image_url ? h("img", { src: o.image_url, alt: "", loading: "lazy", referrerpolicy: "no-referrer" }) : h("div", { class: "noimg" }),
      h("div", {},
        h("div", { class: "name" }, o.url ? h("a", { href: o.url, target: "_blank", rel: "noopener noreferrer" }, o.name) : o.name),
        h("div", { class: "meta" },
          h("span", { class: "tag store" }, storeName(o.store)),
          isBest ? h("span", { class: "tag best" }, "Best value") : null,
          o.size ? h("span", {}, o.size) : null,
          o.on_special ? h("span", { class: "tag special" }, o.special_text || "Special") : (o.special_text ? h("span", { class: "tag special" }, o.special_text) : null),
          insightTag(o.insight),
          o.matched_by === "barcode" ? h("span", { class: "tag barcode" }, "Barcode match") : null,
          sourceTag(o),
          o.in_stock ? null : h("span", { class: "tag oos" }, "Unavailable"))),
      h("div", { class: "prices" },
        h("div", {}, o.was_price ? h("span", { class: "was" }, money(o.was_price)) : null, h("span", { class: "price" }, money(o.price))),
        h("div", { class: "unit" }, unitText(o.unit_price)),
        h("button", { type: "button", class: "history-btn", onclick: () => toggleHistory(li, o) }, "Price history")));
    return li;
  }));
}

async function toggleHistory(li, offer) {
  const existing = li.querySelector(".history");
  if (existing) { existing.remove(); return; }
  const box = h("div", { class: "history" }, "Loading history…");
  li.append(box);
  const url = `/api/history/${encodeURIComponent(offer.store)}/${encodeURIComponent(offer.store_product_id)}?source=${offer.source}`;
  const points = await fetch(url).then((r) => r.json()).catch(() => []);
  if (points.length < 2) {
    box.textContent = points.length
      ? `Seen once so far at ${money(points[0].price)}. History builds up each time this product appears in a live search.`
      : "No history yet. Live searches record prices over time.";
    return;
  }
  const prices = points.map((p) => p.price);
  const min = Math.min(...prices), max = Math.max(...prices);
  const avg = prices.reduce((a, b) => a + b, 0) / prices.length;
  const current = prices[prices.length - 1];
  box.replaceChildren(
    sparkline(points, min, max),
    h("div", { class: "stats" },
      h("span", {}, `Now ${money(current)}`),
      h("span", {}, `Lowest ${money(min)}`),
      h("span", {}, `Highest ${money(max)}`),
      h("span", {}, `Average ${money(avg)}`),
      h("span", {}, current <= min ? "At its lowest recorded price" : `${money(current - min)} above its lowest`),
      offer.source === "sample" ? h("span", { class: "tag sample" }, "Simulated history") : null));
}

function sparkline(points, min, max) {
  const W = 600, H = 120, P = 8;
  const t0 = new Date(points[0].observed_at).getTime();
  const t1 = new Date(points[points.length - 1].observed_at).getTime();
  const x = (p) => P + ((new Date(p.observed_at).getTime() - t0) / Math.max(1, t1 - t0)) * (W - 2 * P);
  const y = (p) => H - P - ((p.price - min) / Math.max(0.01, max - min)) * (H - 2 * P);
  // step line: a price holds until the next observation
  let d = `M${x(points[0])},${y(points[0])}`;
  for (let i = 1; i < points.length; i++) d += ` H${x(points[i])} V${y(points[i])}`;
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `Price history from ${money(min)} to ${money(max)}`);
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", d);
  path.setAttribute("fill", "none");
  path.setAttribute("stroke", "var(--accent)");
  path.setAttribute("stroke-width", "2");
  path.setAttribute("vector-effect", "non-scaling-stroke");
  svg.append(path);
  for (const p of points.filter((p) => p.on_special)) {
    const c = document.createElementNS(ns, "circle");
    c.setAttribute("cx", x(p)); c.setAttribute("cy", y(p)); c.setAttribute("r", 3.5);
    c.setAttribute("fill", "var(--special)");
    const title = document.createElementNS(ns, "title");
    title.textContent = `${new Date(p.observed_at).toLocaleDateString()} special ${money(p.price)}`;
    c.append(title);
    svg.append(c);
  }
  return svg;
}

// ---- theme ---------------------------------------------------------------
// The <head> script already applied the theme. One switch flips between light and dark;
// until it's used, the page follows the operating system's setting.
const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");

function savedTheme() {
  try {
    const value = localStorage.getItem("pricescout-theme");
    return value === "light" || value === "dark" ? value : null;
  } catch (e) {
    return null;
  }
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  $("#theme-toggle").setAttribute("aria-checked", theme === "dark" ? "true" : "false");
}

$("#theme-toggle").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  try { localStorage.setItem("pricescout-theme", next); } catch (e) { /* private mode: not remembered */ }
  applyTheme(next);
});
darkQuery.addEventListener("change", (e) => {
  if (!savedTheme()) applyTheme(e.matches ? "dark" : "light");
});
applyTheme(document.documentElement.dataset.theme === "dark" ? "dark" : "light");

// ---- watchlist -----------------------------------------------------------
// Tracked searches are checked with live prices by the daily job (python -m pricescout.track).
const norm = (s) => s.toLowerCase().replace(/[^a-z0-9.]+/g, " ").trim();
const sameStores = (a, b) => (a ?? []).slice().sort().join() === (b ?? []).slice().sort().join();

function findWatch(search) {
  return search && watches.find((w) => w.kind === search.kind && norm(w.query) === norm(search.query) && sameStores(w.stores, search.stores));
}

function updateTrackButton() {
  const btn = $("#track-btn");
  const tracked = findWatch(currentSearch);
  btn.textContent = tracked ? "★ Tracking daily" : "☆ Track daily";
  btn.classList.toggle("is-tracking", Boolean(tracked));
  btn.setAttribute("aria-pressed", tracked ? "true" : "false");
}

async function loadWatchlist() {
  watches = await fetch("/api/watchlist").then((r) => (r.ok ? r.json() : [])).catch(() => []);
  renderWatchlist();
  updateTrackButton();
}

async function api(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : res.statusText);
  }
  return res.status === 204 ? null : res.json();
}

async function toggleTrack() {
  if (!currentSearch) return;
  const existing = findWatch(currentSearch);
  try {
    if (existing) await api("DELETE", `/api/watchlist/${existing.id}`);
    else await api("POST", "/api/watchlist", currentSearch);
  } catch (err) {
    alert(`Could not update tracked searches: ${err.message}`);
  }
  await loadWatchlist();
}

const shortDate = (iso) => new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const dayMonth = (iso) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function watchSummary(w) {
  const r = w.latest;
  if (!r) return [h("span", { class: "muted" }, "Not checked yet. It runs with the daily check, or use Check now.")];
  const parts = [];
  if (r.best_store && r.unit_price != null) {
    parts.push(h("span", {}, "Best ", h("strong", {}, storeName(r.best_store)), ` $${r.unit_price.toFixed(2)} / ${r.per}`));
    if (w.change != null) {
      if (Math.abs(w.change) < 0.005) parts.push(h("span", { class: "tag" }, "no change"));
      else parts.push(h("span", { class: `tag ${w.change < 0 ? "barcode" : "special"}` },
        `${w.change < 0 ? "▼" : "▲"} $${Math.abs(w.change).toFixed(2)} since ${dayMonth(w.previous.checked_at)}`));
    }
  } else {
    parts.push(h("span", { class: "muted" }, "No comparable prices found"));
  }
  if (r.stores_failed.length) parts.push(h("span", { class: "tag oos" }, `failed: ${r.stores_failed.map(storeName).join(", ")}`));
  parts.push(h("span", { class: "muted" }, `checked ${shortDate(r.checked_at)}`));
  return parts;
}

function renderWatchlist() {
  $("#watchlist-section").hidden = watches.length === 0;
  $("#watchlist").replaceChildren(...watches.map((w) => {
    const checkBtn = h("button", {
      type: "button", class: "link-btn check-btn",
      onclick: async () => {
        checkBtn.disabled = true;
        checkBtn.textContent = "Checking…";
        try { await api("POST", `/api/watchlist/${w.id}/check`); } catch (err) { alert(`Check failed: ${err.message}`); }
        await loadWatchlist();
      },
    }, "Check now");
    const removeBtn = h("button", {
      type: "button", class: "link-btn danger remove-btn",
      onclick: async () => {
        await api("DELETE", `/api/watchlist/${w.id}`).catch(() => {});
        await loadWatchlist();
      },
    }, "Remove");
    return h("li", { class: "watch", "data-watch-id": w.id },
      h("div", { class: "watch-main" },
        h("button", {
          type: "button", class: "watch-query", title: "Search this now",
          onclick: () => { $("#q").value = w.query; runSearch(w.query); },
        }, w.kind === "barcode" ? `Barcode ${w.query}` : w.query),
        w.stores ? h("span", { class: "muted" }, ` · ${w.stores.map(storeName).join(", ")}`) : null,
        h("div", { class: "meta" }, watchSummary(w))),
      h("div", { class: "watch-actions" }, checkBtn, removeBtn));
  }));
}

$("#track-btn").addEventListener("click", toggleTrack);

// ---- wiring --------------------------------------------------------------
$("#search-form").addEventListener("submit", (e) => { e.preventDefault(); runSearch($("#q").value); });
$("#sort").addEventListener("change", renderOffers);
document.querySelectorAll(".examples button").forEach((b) =>
  b.addEventListener("click", () => { $("#q").value = b.dataset.q; runSearch(b.dataset.q); }));

loadStores().then(() => {
  loadWatchlist();
  const params = new URLSearchParams(location.search);
  const mode = params.get("mode");
  if (mode) document.querySelector(`input[name="mode"][value="${CSS.escape(mode)}"]`)?.click();
  if (params.get("q")) { $("#q").value = params.get("q"); runSearch(params.get("q")); }
});
