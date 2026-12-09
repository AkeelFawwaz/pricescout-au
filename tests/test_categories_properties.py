"""Property-based tests for product types read from names."""

from __future__ import annotations

from collections import Counter

from hypothesis import given
from hypothesis import strategies as st

from pricescout.categories import CATEGORIES, categorise, category_words, typed_relevance
from pricescout.matching import normalise, relevance
from pricescout.models import Offer

KEYWORDS = [(word, category) for category, words in CATEGORIES.items() for word in words]
# Words that describe a product without naming a type (none is part of any keyword).
NEUTRAL = ["Organic", "Premium", "Australian", "Family", "Classic", "Value", "Lite", "Smooth",
           "Original", "Fresh", "Natural", "Golden", "Extra", "Large"]

keyword = st.sampled_from(KEYWORDS)
neutral = st.lists(st.sampled_from(NEUTRAL), max_size=3).map(" ".join)
plural = st.sampled_from(["", "s"])


def test_no_keyword_belongs_to_two_categories():
    counts = Counter(normalise(word) for word, _ in KEYWORDS)
    assert [w for w, n in counts.items() if n > 1] == []


@given(neutral, keyword, plural)
def test_a_name_ending_in_a_type_word_is_that_type(before, kw, s):
    word, category = kw
    assert categorise(f"{before} {word}{s}") == category


@given(keyword, keyword, neutral)
def test_the_last_type_word_wins(first, last, between):
    """ "Egg Pasta" is pasta and "Chocolate Milk" is milk."""
    assert categorise(f"{first[0]} {between} {last[0]}") == last[1]


@given(neutral, keyword, st.sampled_from(["in", "with", "In", "With"]), keyword)
def test_words_after_in_or_with_only_describe_the_product(before, kw, joiner, described):
    """ "Tuna in Olive Oil" is seafood; "Pasta with Tomato Sauce" is pasta."""
    word, category = kw
    assert categorise(f"{before} {word} {joiner} {described[0]}") == category


@given(neutral, keyword, plural)
def test_case_and_punctuation_dont_matter(before, kw, s):
    name = f"{before} {kw[0]}{s}"
    assert categorise(name.upper()) == categorise(name.lower()) == categorise(f"{name}!") == categorise(name)


@given(st.lists(st.sampled_from(NEUTRAL), max_size=5).map(" ".join))
def test_names_without_a_type_word_have_no_type(name):
    assert categorise(name) is None
    assert category_words(name) == frozenset()


@given(neutral, keyword, neutral, keyword)
def test_typed_relevance_is_never_below_plain_relevance(before, kw, other_before, other_kw):
    query = f"{before} {kw[0]}"
    offer = Offer(store="coles", store_product_id="1", name=f"{other_before} {other_kw[0]}", price=1.0)
    assert typed_relevance(query, offer) >= relevance(query, offer)
