"""C8 flavor space on a hand-built set of ingredients whose right answers are known (no data download)."""

import numpy as np
import pandas as pd
import pytest

from models.flavor.evaluate import category_scores, random_scores, score
from models.flavor.similarity import build, is_neutral, normalize, tie_aware_rank

# cocoa and chocolate share their distinctive compounds; lemon and lime share citrus ones; "water_x" is everywhere.
PAIRS = [("cocoa", c) for c in ("pyrazine", "theobromine", "vanillin", "water_x")] + \
        [("chocolate", c) for c in ("pyrazine", "theobromine", "milk_fat", "water_x")] + \
        [("lemon", c) for c in ("limonene", "citral", "water_x")] + \
        [("lime", c) for c in ("limonene", "citral", "lime_oxide", "water_x")] + \
        [("butter", c) for c in ("milk_fat", "diacetyl", "water_x")] + \
        [("wheat", c) for c in ("water_x",)]
CATS = {"cocoa": "Plant", "chocolate": "Bakery", "lemon": "Fruit", "lime": "Fruit", "butter": "Dairy",
        "wheat": "Cereal"}


@pytest.fixture()
def space():
    return build(PAIRS, CATS)


def test_shared_distinctive_compounds_rank_first(space):
    assert space.similar("cocoa", 1)["neighbors"][0]["ingredient"] == "chocolate"
    assert space.similar("lime", 1)["neighbors"][0]["ingredient"] == "lemon"
    assert space.rank_of("lemon", "lime") == 1


def test_matching_our_ingredients_to_flavorgraph(space):
    assert space.match("en:cocoa") == "cocoa"
    assert space.match("Wheat flour") == "wheat"          # first known word
    assert space.match("dark chocolate chips") == "chocolate"
    assert space.match("carob") is None
    assert normalize("en:Cocoa-Powder") == "cocoa_powder"


@pytest.mark.parametrize("name, neutral", [
    ("sunflower_oil", True), ("sugar", True), ("glucose_syrup", True), ("corn_starch", True),
    ("olive_oil", False), ("cocoa", False), ("honey", False), ("wheat_flour", False), ("maple_syrup", False),
])
def test_refined_ingredients_are_flavor_neutral(name, neutral):
    assert is_neutral(name) is neutral


def test_neutral_and_unknown_answers_explain_themselves(space):
    r = space.similar("sunflower oil")
    assert r["neutral"] and r["neighbors"] == [] and "neutral" in r["note"]
    r = space.similar("carob")
    assert r["matched_to"] is None and r["neighbors"] == [] and "417" in r["note"]


def test_few_compounds_are_flagged(space):
    r = space.similar("wheat")
    assert r["low_signal"] and "indicative" in r["note"]


def test_tied_scores_share_the_average_rank():
    sims = np.array([1.0, 0.0, 0.0, 0.0, 0.5])  # query is index 0; three candidates tie at 0
    assert tie_aware_rank(sims, 0, 4) == 1
    assert tie_aware_rank(sims, 0, 1) == 3  # ranks 2, 3, 4 → 3


def test_baselines_are_exact_expected_values(space):
    hit, mrr = random_scores(4)
    assert hit == 1 and mrr == pytest.approx((1 + 1 / 2 + 1 / 3 + 1 / 4) / 4)
    # lemon's only same-category ingredient is lime → found first for sure
    assert category_scores(space, "lemon", "lime") == (1.0, 1.0)


def test_score_table_has_ours_and_three_baselines(space):
    table = score(space, pd.DataFrame({"ingredient": ["cocoa", "lemon"], "substitute": ["chocolate", "lime"]}))
    assert list(table.index) == ["flavor (ours)", "similar names", "same category", "random"]
    assert table.loc["flavor (ours)", "hit_at_5"] == 1.0 and table.loc["flavor (ours)", "queries"] == 4
