// Basket comparison: price a whole shopping list at every store (POST /api/basket).
// Loaded after app.js and uses its helpers: $, h, money, storeName, selectedStores, stores.

const BASKET_KEY = "pricescout-basket";
const EXAMPLE_BASKET = ["full cream milk 2L", "tim tam original", "coca-cola 24 x 375ml", "weet-bix", "vegemite 380g"];

function basketItems() {
  return $("#basket-items").value.split("\n").map((s) => s.trim()).filter((s) => s.length >= 2);
}

async function runBasket() {
  const items = basketItems();
  if (!items.length) { $("#basket-items").focus(); return; }
  localStorage.setItem(BASKET_KEY, $("#basket-items").value);

  const chosen = selectedStores();
  const body = {
    items: items.slice(0, 15),
    mode: document.querySelector('input[name="mode"]:checked').value,
    stores: chosen.length && chosen.length < Object.keys(stores).length ? chosen : null,
  };
  $("#results").hidden = true;
  $("#basket-results").hidden = true;
  $("#loading").hidden = false;
  $("#basket-go").disabled = true;
  try {
    const res = await fetch("/api/basket", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : data.detail?.[0]?.msg || res.statusText);
    renderBasket(data);
  } catch (err) {
    $("#basket-results").hidden = false;
    for (const id of ["#basket-status", "#basket-summary", "#basket-table"]) $(id).replaceChildren();
    showBasketMessage(`Something went wrong: ${err.message}`);
  } finally {
    $("#loading").hidden = true;
    $("#basket-go").disabled = false;
  }
}

function showBasketMessage(text) {
  const m = $("#basket-message");
  m.hidden = !text;
  m.textContent = text || "";
}

function renderBasket(data) {
  $("#basket-results").hidden = false;
  $("#basket-status").replaceChildren(...data.stores.map((s) => {
    const label = s.status === "ok" ? (s.source === "sample" ? "sample" : "live")
      : s.status === "fallback" ? `live failed (${s.error}), ${fallbackText(s)}` : `failed: ${s.error}`;
    return h("span", { class: `chip ${s.status}` }, h("strong", {}, s.name), " ", h("small", {}, label));
  }));
  const notFound = data.items.filter((i) => !i.lines.length).map((i) => `“${i.query}”`);
  const notes = [data.message, notFound.length ? `Not found at any store: ${notFound.join(", ")}.` : null];
  showBasketMessage(notes.filter(Boolean).join(" "));
  renderBasketSummary(data);
  renderBasketTable(data);
}

function renderBasketSummary(data) {
  const cards = [];
  const found = data.items.filter((i) => i.lines.length).length;
  const best = data.totals.find((t) => t.store === data.best_store);
  if (best) {
    cards.push(h("div", { class: "card best" },
      h("h3", {}, "Cheapest single store"),
      h("div", { class: "store-name" }, best.name),
      h("div", { class: "big" }, money(best.total)),
      h("div", {}, `All ${found} item${found === 1 ? "" : "s"}`)));
  }
  if (data.split) {
    const s = data.split;
    cards.push(h("div", { class: "card split" },
      h("h3", {}, "Best two-store split"),
      h("div", { class: "store-name" }, s.stores.map(storeName).join(" + ")),
      h("div", { class: "big" }, money(s.total)),
      h("div", {}, s.saving != null ? `Save ${money(s.saving)} on ${storeName(data.best_store)} alone. ` : "",
        h("span", { class: "muted" }, "● marks where to buy each item."))));
  }
  const runnersUp = data.totals.filter((t) => t.store !== data.best_store && t.found);
  if (runnersUp.length) {
    cards.push(h("div", { class: "card" },
      h("h3", {}, "Other stores"),
      h("table", { class: "store-table" }, h("tbody", {}, runnersUp.map((t) => h("tr", {},
        h("td", {}, t.name),
        h("td", {}, money(t.total)),
        h("td", { class: "muted" }, t.missing.length ? `missing ${t.missing.length}` : best ? `+${money(t.total - best.total)}` : "")))))));
  }
  $("#basket-summary").replaceChildren(...cards);
}

function renderBasketTable(data) {
  const columns = data.totals.map((t) => t.store);
  const head = h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Item"), columns.map((s) => h("th", { scope: "col" }, storeName(s)))));

  const rows = data.items.map((item, i) => {
    const label = h("th", { scope: "row" }, item.query, item.compare_size ? h("small", {}, `priced for ${item.compare_size}`) : null);
    if (!item.lines.length) {
      return h("tr", { class: "not-found-row" }, label, h("td", { class: "not-found", colspan: columns.length }, "Not found at any store"));
    }
    const byStore = Object.fromEntries(item.lines.map((l) => [l.store, l]));
    const pick = data.split?.picks[i];
    return h("tr", {}, label, columns.map((store) => {
      const line = byStore[store];
      if (!line) return h("td", { class: "missing", title: "Not found at this store" }, "—");
      const o = line.offer;
      const classes = [store === item.cheapest_store ? "cheapest" : "", store === pick ? "pick" : ""].filter(Boolean).join(" ");
      const packNote = line.exact_size ? null : h("small", {}, `${o.size || "pack"} for ${money(o.price)}`);
      return h("td", { class: classes || null, title: `${o.name} — ${money(o.price)}${o.size ? ` (${o.size})` : ""}` },
        `${money(line.cost)}${line.exact_size ? "" : "*"}`, packNote);
    }));
  });

  const foot = h("tfoot", {}, h("tr", {}, h("th", { scope: "row" }, "Total"), data.totals.map((t) =>
    h("td", { class: t.store === data.best_store ? "best-total" : null },
      money(t.total), t.missing.length ? h("small", {}, `missing ${t.missing.length}`) : null))));

  $("#basket-table").replaceChildren(head, h("tbody", {}, rows), foot);
}

// A normal search replaces the basket on screen, and vice versa.
new MutationObserver(() => { if (!$("#results").hidden) $("#basket-results").hidden = true; })
  .observe($("#results"), { attributes: true, attributeFilter: ["hidden"] });

$("#basket-form").addEventListener("submit", (e) => { e.preventDefault(); runBasket(); });
$("#basket-example").addEventListener("click", () => { $("#basket-items").value = EXAMPLE_BASKET.join("\n"); runBasket(); });
$("#basket-items").value = localStorage.getItem(BASKET_KEY) || "";
