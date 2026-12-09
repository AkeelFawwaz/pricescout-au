"""Work out what kind of product a listing is, from its name.

Grocery names put the product type last: "Free Range **Eggs**", "Egg **Pasta**", "Milk
**Chocolate**", "Chocolate **Milk**". So the category is decided by the *last* product-type word
in the name, with longer phrases winning ties ("peanut butter" over "butter", "easter egg" over
"egg"). Anything after "in" or "with" describes the product rather than naming it, so "Tuna in
Olive Oil" is seafood, not oil.

This works the same for every store and for the sample data. Names that contain no known
product-type word get no category, and are never filtered out because of it.
"""

from __future__ import annotations

import re
from functools import lru_cache

from .matching import keywords, normalise, relevance
from .models import Offer

# Keywords are written singular where a plain "s"/"es" makes the plural.
CATEGORIES: dict[str, tuple[str, ...]] = {
    "eggs": ("egg",),
    "pasta & noodles": (
        "pasta", "spaghetti", "penne", "fettuccine", "fettuccini", "linguine", "lasagne", "lasagna",
        "macaroni", "fusilli", "rigatoni", "tortellini", "ravioli", "gnocchi", "noodle", "ramen", "vermicelli",
    ),
    "milk": ("milk",),
    "cheese": ("cheese", "cheddar", "mozzarella", "parmesan", "feta", "brie", "camembert", "haloumi"),
    "yoghurt": ("yoghurt", "yogurt"),
    "butter & spreads": ("butter", "margarine", "spread", "peanut butter", "jam", "honey"),
    "chocolate & lollies": ("chocolate", "lollies", "lolly", "easter egg", "mini egg", "candy"),
    "biscuits & crackers": ("biscuit", "cookie", "cracker", "shortbread", "wafer"),
    "chips & snacks": ("chip", "crisp", "popcorn", "pretzel"),
    # Not plain "roll" or "wrap": toilet paper comes in rolls, and Glad Wrap isn't bread.
    "bread & bakery": (
        "bread", "loaf", "bread roll", "dinner roll", "sausage roll", "tortilla", "bagel", "muffin",
        "crumpet", "croissant", "bun",
    ),
    "breakfast cereal": ("cereal", "muesli", "oat", "porridge", "granola", "cornflake"),
    "coffee": ("coffee", "espresso"),
    "tea": ("tea", "tea bag"),
    "soft drinks": ("soft drink", "cola", "lemonade", "soda", "energy drink"),
    "juice": ("juice",),
    "water": ("water", "mineral water", "sparkling water"),
    "fruit & veg": (
        "banana", "apple", "avocado", "potato", "tomato", "carrot", "onion", "lettuce", "broccoli",
        "orange", "mandarin", "strawberry", "strawberries", "grape", "mushroom", "cucumber",
    ),
    "meat": ("chicken breast", "chicken thigh", "mince", "steak", "sausage", "bacon", "ham", "lamb", "pork", "beef"),
    "seafood": ("salmon", "tuna", "prawn", "fish"),
    "oils & vinegar": ("oil", "olive oil", "vinegar"),
    "sauces & condiments": ("sauce", "ketchup", "mayonnaise", "mustard", "relish", "dressing", "gravy", "stock"),
    "rice & grains": ("rice", "quinoa", "couscous"),
    "flour & sugar": ("flour", "sugar"),
    "frozen desserts": ("ice cream", "gelato", "sorbet", "ice block"),
    "toilet paper & tissues": ("toilet paper", "toilet tissue", "toilet roll", "bath tissue", "tissue", "facial tissue"),
    "paper towel": ("paper towel",),
    "nappies & wipes": ("nappy", "nappies", "baby wipe", "wipe"),
    "laundry": ("laundry liquid", "laundry powder", "washing powder", "fabric softener"),
    "dishwashing": ("dishwashing liquid", "dishwasher tablet", "dish soap"),
    "pet food": ("dog food", "cat food", "pet food"),
}

# Everything after these words describes the product: "Tuna in Olive Oil", "Pasta with Sauce".
_MODIFIER = re.compile(r"\b(?:in|with)\b")


@lru_cache(maxsize=1)
def _pattern() -> tuple[re.Pattern[str], dict[str, str]]:
    by_keyword: dict[str, str] = {}
    for category, words in CATEGORIES.items():
        for word in words:
            by_keyword[normalise(word)] = category
    alternatives = "|".join(re.escape(k) for k in sorted(by_keyword, key=len, reverse=True))
    # Lookahead so overlapping candidates ("butter" inside "peanut butter") are all seen.
    return re.compile(rf"(?=\b({alternatives})(?:s|es)?\b)"), by_keyword


def _head(text: str) -> tuple[str, str] | None:
    """(keyword, category) of the last product-type word in `text`."""
    pattern, by_keyword = _pattern()
    best: tuple[int, int, str] | None = None  # (end position, keyword length, keyword)
    for m in pattern.finditer(text):
        keyword = m.group(1)
        # where the whole word (with any plural ending) finishes
        end = re.match(rf"{re.escape(keyword)}(?:s|es)?\b", text[m.start():]).end() + m.start()  # type: ignore[union-attr]
        candidate = (end, len(keyword), keyword)
        if best is None or candidate[:2] > best[:2]:
            best = candidate
    return (best[2], by_keyword[best[2]]) if best else None


@lru_cache(maxsize=4096)
def _find(name: str | None) -> tuple[str, str] | None:
    text = normalise(name)
    if not text:
        return None
    modifier = _MODIFIER.search(text)
    if modifier and modifier.start() > 0:
        head = _head(text[: modifier.start()])
        if head:
            return head
    return _head(text)


def categorise(name: str | None) -> str | None:
    """The product category of a listing or search, or None if the name doesn't say."""
    found = _find(name)
    return found[1] if found else None


def category_words(query: str | None) -> frozenset[str]:
    """The search words that name its product type: {"toilet", "paper"} for "toilet paper 3 ply".

    A listing of that type matches those words even when it says them differently, e.g.
    "Toilet Tissue" for "toilet paper", or "Fettuccine" for "egg pasta".
    """
    found = _find(query)
    return frozenset(keywords(found[0])) if found else frozenset()


def typed_relevance(query: str, offer: Offer) -> float:
    """`relevance()`, but a listing of the type the search names matches the words naming it."""
    if categorise(offer.name) == categorise(query):
        return relevance(query, offer, category_words(query))
    return relevance(query, offer)
