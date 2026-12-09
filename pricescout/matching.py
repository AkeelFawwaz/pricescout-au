"""Decide which listings match a search, and which listings are the same product.

Two strategies:
1. Barcode (GTIN): exact and reliable, but only some stores publish it.
2. Name + size: fuzzy text similarity plus an exact pack-size check, used for
   stores without barcodes.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from rapidfuzz import fuzz

from .models import Dimension, Offer, ProductGroup
from .units import parse_quantity

_STOPWORDS = {
    "the", "and", "of", "with", "a", "an", "for", "in", "x", "pack", "per", "set",
    "litre", "litres", "liter", "liters", "gram", "grams",
}
_SIZE_TOKEN = re.compile(
    r"^\d+(\.\d+)?(mg|g|gm|kg|ml|l|lt|ltr|pk|pack|ea|x)?$|^(mg|g|kg|ml|l|ltr|ea|each|pk)$"
)


def normalise(text: str | None) -> str:
    text = (text or "").lower().replace("&", " and ")
    text = re.sub(r"['’`]", "", text)  # arnott's -> arnotts
    text = re.sub(r"[^a-z0-9.]+", " ", text)
    return " ".join(text.split())


def _stem(token: str) -> str:
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def keywords(text: str | None) -> set[str]:
    """Meaningful words in `text`, without sizes, stopwords or plural 's'."""
    return {
        _stem(t)
        for t in normalise(text).split()
        if t not in _STOPWORDS and not _SIZE_TOKEN.match(t)
    }


def offer_text(offer: Offer) -> str:
    return f"{offer.brand or ''} {offer.name} {offer.size or ''}"


def relevance(query: str, offer: Offer, matched: frozenset[str] = frozenset()) -> float:
    """Score 0..1 for how well a listing answers the search query.

    `matched` are query words to count as found even if the listing words them differently
    (the service passes the words naming the product type when the listing is that type).
    """
    q_words = keywords(query)
    o_words = keywords(offer_text(offer))
    if not q_words:
        score = 0.6  # the query was only a size, e.g. "2L"
    else:
        found = sum(1 for w in q_words if w in matched or w in o_words or any(o.startswith(w) for o in o_words))
        coverage = found / len(q_words)
        fuzzy = fuzz.token_set_ratio(" ".join(sorted(q_words)), " ".join(sorted(o_words))) / 100
        score = 0.75 * coverage + 0.25 * fuzzy

    q_qty = parse_quantity(query)
    o_qty = parse_quantity(offer.size) or parse_quantity(offer.name)
    if q_qty and o_qty:
        if q_qty.same_size(o_qty):
            score += 0.1
        elif q_qty.dimension == o_qty.dimension:
            score -= 0.15
    return round(max(0.0, min(1.0, score)), 3)


def gtin_key(code: str | None) -> str | None:
    """Comparable key for EAN-8/UPC-A/EAN-13/GTIN-14 barcodes.

    Pads to GTIN-14 and drops the packaging-indicator and check digits, so the
    EAN-13 on a single item matches a store's GTIN-14 for the same item.
    """
    digits = re.sub(r"\D", "", code or "")
    if not 8 <= len(digits) <= 14:
        return None
    return digits.zfill(14)[1:13]


def same_product(a: Offer, b: Offer) -> bool:
    if a.store == b.store:
        return False
    if a.barcode and b.barcode:
        return gtin_key(a.barcode) == gtin_key(b.barcode)
    qa = parse_quantity(a.size) or parse_quantity(a.name)
    qb = parse_quantity(b.size) or parse_quantity(b.name)
    if not (qa and qb and qa.same_size(qb)):
        return False
    if a.brand and b.brand and normalise(a.brand) != normalise(b.brand):
        return False  # e.g. Woolworths-brand vs Coles-brand milk are different products
    wa, wb = keywords(offer_text(a)), keywords(offer_text(b))
    # A listing without a brand field (Amazon) must still mention the other's brand,
    # otherwise "a2 Full Cream Milk 1L" would match "Devondale Full Cream Milk 1L".
    for x, other_words in ((a, wb), (b, wa)):
        brand_words = keywords(x.brand)
        if brand_words and not brand_words <= other_words:
            return False
    ta, tb = " ".join(sorted(wa)), " ".join(sorted(wb))
    # token_set_ratio alone scores 100 whenever one title's words are a subset of the other's,
    # which would match a generic "Moccona Instant Coffee 200g" to every Moccona flavour.
    # token_sort_ratio also penalises words that only one side has.
    return fuzz.token_set_ratio(ta, tb) >= 90 and fuzz.token_sort_ratio(ta, tb) >= 88


def group_offers(offers: list[Offer]) -> list[ProductGroup]:
    """Cluster listings of the same product at different stores (union-find)."""
    parent = list(range(len(offers)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(offers)):
        for j in range(i + 1, len(offers)):
            if same_product(offers[i], offers[j]):
                parent[find(i)] = find(j)

    clusters: dict[int, list[Offer]] = defaultdict(list)
    for i, offer in enumerate(offers):
        clusters[find(i)].append(offer)

    groups = []
    for members in clusters.values():
        # keep the cheapest listing per store
        per_store: dict[str, Offer] = {}
        for o in members:
            if o.store not in per_store or o.price < per_store[o.store].price:
                per_store[o.store] = o
        if len(per_store) < 2:
            continue
        ranked = sorted(per_store.values(), key=lambda o: o.price)
        name = Counter(o.name for o in ranked).most_common(1)[0][0]
        groups.append(
            ProductGroup(
                name=name,
                size=ranked[0].size,
                offers=ranked,
                cheapest_store=ranked[0].store,
                saving=round(ranked[-1].price - ranked[0].price, 2),
            )
        )
    groups.sort(key=lambda g: g.saving, reverse=True)
    return groups


def dominant_dimension(offers: list[Offer], top_per_store: int = 3) -> Dimension | None:
    """Which unit (mass/volume/count) the search is really about.

    Searching "milk" also returns milk chocolate; comparing $/L with $/100g makes
    no sense, so pick the dimension of the best-ranked results at each store.
    """
    votes: Counter[str] = Counter()
    seen: Counter[str] = Counter()
    for o in sorted(offers, key=lambda o: (-o.relevance, o.rank)):
        if o.unit_price is None or seen[o.store] >= top_per_store:
            continue
        seen[o.store] += 1
        votes[o.unit_price.dimension] += o.relevance
    return votes.most_common(1)[0][0] if votes else None  # type: ignore[return-value]
