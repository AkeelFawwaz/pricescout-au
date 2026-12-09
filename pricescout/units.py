"""Parse pack sizes and normalise prices to a standard unit.

Handles the formats the stores actually use, e.g. "2L", "2 l", "1KG", "100G",
"24 x 375mL", "375ml x 24", "365g (Pack of 2)", "18 pack", "1EA".
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Dimension, UnitPrice

# unit word -> (multiplier to base unit, dimension); base units are grams and millilitres
_MEASURE_UNITS: dict[str, tuple[float, Dimension]] = {
    "mg": (0.001, "mass"),
    "g": (1, "mass"),
    "gm": (1, "mass"),
    "gms": (1, "mass"),
    "gram": (1, "mass"),
    "grams": (1, "mass"),
    "kg": (1000, "mass"),
    "kgs": (1000, "mass"),
    "kilo": (1000, "mass"),
    "kilos": (1000, "mass"),
    "ml": (1, "volume"),
    "l": (1000, "volume"),
    "lt": (1000, "volume"),
    "ltr": (1000, "volume"),
    "litre": (1000, "volume"),
    "litres": (1000, "volume"),
    "liter": (1000, "volume"),
    "liters": (1000, "volume"),
}
_UNIT_ALT = "|".join(sorted(_MEASURE_UNITS, key=len, reverse=True))
_NUM = r"(\d+(?:\.\d+)?)"
# ASCII only: ignoring case in Unicode, "ſ" matches "s" and "ı" matches "i", so "5 kgſ" would
# match "kgs" and then fail to look up in _MEASURE_UNITS.
_UNIT_FLAGS = re.IGNORECASE | re.ASCII

_MULTI = re.compile(rf"(\d+)\s*(?:pack|pk)?\s*x\s*{_NUM}\s*({_UNIT_ALT})\b", _UNIT_FLAGS)
_MULTI_REV = re.compile(rf"{_NUM}\s*({_UNIT_ALT})\s*x\s*(\d+)\b", _UNIT_FLAGS)
_SINGLE = re.compile(rf"{_NUM}\s*({_UNIT_ALT})\b", _UNIT_FLAGS)
_PACK_OF = re.compile(r"\b(?:pack|case|box|set)\s+of\s+(\d+)\b", re.I)
_COUNT_WORDS = (
    r"(?:pack|pk|ea|each|count|ct|eggs?|rolls?|capsules?|pods?|tablets?|bags?|pieces?|pcs"
    r"|nappies|nappy|pants|wipes|gummies|sachets?)"
)
_COUNT = re.compile(rf"(\d+)\s*{_COUNT_WORDS}\b", re.I)
_MULTI_COUNT = re.compile(rf"(\d+)\s*x\s*(\d+)\s*{_COUNT_WORDS}\b", re.I)  # "12 x 80 Wipes"
# Toilet paper, tissues and paper towel are priced per 100 sheets, not per item.
_SHEETS = re.compile(r"(\d+)\s*(?:sheets?|sht)\b", re.I)
_MULTI_SHEETS = re.compile(r"(\d+)\s*x\s*(\d+)\s*(?:sheets?|sht)\b", re.I)  # "12 x 120 Sheets"
_DOZEN = re.compile(r"\b(?:(\d+)\s*)?dozen\b", re.I)
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
# "Up to 5kg" or "4-8kg" on nappies and the like is a weight rating, not the pack size.
_NOT_PACK_SIZE = re.compile(r"(?:up\s*to|upto|\d\s*[-–]|[<>])\s*$", re.I)
# "Size 2 Nappies" is a nappy size, not a count of two.
_SIZE_RATING = re.compile(r"\bsize\s*$", re.I)

# Standard comparison unit per dimension: (base-unit amount, label)
STANDARD_UNITS: dict[Dimension, tuple[float, str]] = {
    "mass": (100, "100g"),
    "volume": (1000, "1L"),
    "count": (1, "each"),
    "sheets": (100, "100 sheets"),
}


@dataclass(frozen=True)
class Quantity:
    amount: float  # grams, millilitres or item count
    dimension: Dimension

    def same_size(self, other: "Quantity", tolerance: float = 0.02) -> bool:
        if self.dimension != other.dimension:
            return False
        biggest = max(self.amount, other.amount)
        return biggest == 0 or abs(self.amount - other.amount) / biggest <= tolerance


def _measure(number: str, unit: str) -> tuple[float, Dimension]:
    factor, dimension = _MEASURE_UNITS[unit.lower()]
    return float(number) * factor, dimension


def parse_quantity(text: str | None) -> Quantity | None:
    """Return the total quantity described by a size string or product title."""
    if not text:
        return None
    text = _THOUSANDS.sub("", text.replace("×", "x"))  # "5,760 sheets" -> "5760 sheets"

    if m := _MULTI_SHEETS.search(text):
        return Quantity(int(m.group(1)) * int(m.group(2)), "sheets")
    if m := _SHEETS.search(text):
        return Quantity(int(m.group(1)), "sheets")
    if m := _MULTI.search(text):
        amount, dim = _measure(m.group(2), m.group(3))
        return Quantity(int(m.group(1)) * amount, dim)
    if m := _MULTI_REV.search(text):
        amount, dim = _measure(m.group(1), m.group(2))
        return Quantity(int(m.group(3)) * amount, dim)

    pack_of = _PACK_OF.search(text)
    multiplier = int(pack_of.group(1)) if pack_of else 1

    single = next((m for m in _SINGLE.finditer(text) if not _NOT_PACK_SIZE.search(text[: m.start()])), None)
    if m := single:
        amount, dim = _measure(m.group(1), m.group(2))
        return Quantity(amount * multiplier, dim)
    if m := _MULTI_COUNT.search(text):
        return Quantity(int(m.group(1)) * int(m.group(2)) * multiplier, "count")
    count = next((m for m in _COUNT.finditer(text) if not _SIZE_RATING.search(text[: m.start()])), None)
    if m := count:
        return Quantity(int(m.group(1)) * multiplier, "count")
    if m := _DOZEN.search(text):
        return Quantity((int(m.group(1)) if m.group(1) else 1) * 12 * multiplier, "count")
    if pack_of:
        return Quantity(multiplier, "count")
    return None


def format_quantity(quantity: Quantity) -> str:
    """Short label for a quantity: 375mL, 2L, 500g, 1.2kg, 24 pack, 180 sheets."""
    amount = quantity.amount

    def num(n: float) -> str:
        return f"{n:.2f}".rstrip("0").rstrip(".")

    if quantity.dimension == "mass":
        return f"{num(amount / 1000)}kg" if amount >= 1000 else f"{num(amount)}g"
    if quantity.dimension == "volume":
        return f"{num(amount / 1000)}L" if amount >= 1000 else f"{num(amount)}mL"
    if quantity.dimension == "sheets":
        return f"{num(amount)} sheets"
    return f"{num(amount)} pack"


def unit_price_for(price: float | None, quantity: Quantity | None) -> UnitPrice | None:
    """Price per standard unit (100g, 1L or each) for `price` buying `quantity`."""
    if price is None or quantity is None or quantity.amount <= 0:
        return None
    base, label = STANDARD_UNITS[quantity.dimension]
    return UnitPrice(price=round(price / quantity.amount * base, 4), per=label, dimension=quantity.dimension)


def unit_price_from_measure(price: float | None, measure: str | None) -> UnitPrice | None:
    """Convert a store-quoted unit price such as ($1.70, "1L") or ($3.00, "100G")."""
    measure_text = (measure or "").strip()
    if re.fullmatch(r"(\d+(?:\.\d+)?)?\s*(ea|each)", measure_text, re.I):
        n = re.match(r"\d+(?:\.\d+)?", measure_text)
        return unit_price_for(price, Quantity(float(n.group()) if n else 1, "count"))
    return unit_price_for(price, parse_quantity(measure_text))
