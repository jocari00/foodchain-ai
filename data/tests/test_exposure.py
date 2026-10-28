"""Exposure math and keyword rules on hand-built products where the right answer is known."""

import pandas as pd
import pytest

from commodity_rules import link
from exposure import compute_exposure


def product(code, items):
    """items: (idx, parent_idx, commodity, percent_estimate, is_declared); has_children is derived."""
    df = pd.DataFrame(items, columns=["idx", "parent_idx", "commodity", "percent_estimate", "is_declared"])
    df["code"] = code
    df["has_children"] = df["idx"].isin(df["parent_idx"].dropna())
    df["parent_idx"] = df["parent_idx"].astype("Int64")
    return df


def exposure_of(*products):
    out = compute_exposure(pd.concat(products, ignore_index=True))
    return {(r.code, r.commodity): r.exposure_pct for r in out.itertuples()}


def test_children_count_not_parent():
    # chocolate 20% (sugar 10, cocoa paste 6, cocoa butter 4), sugar 50, wheat flour 30
    e = exposure_of(product("a", [
        (0, None, "cocoa", 20, False), (1, 0, "sugar", 10, False), (2, 0, "cocoa", 6, False), (3, 0, "cocoa", 4, False),
        (4, None, "sugar", 50, False), (5, None, "wheat", 30, False),
    ]))
    assert e == {("a", "cocoa"): 10, ("a", "sugar"): 60, ("a", "wheat"): 30}


def test_parent_without_matching_children_counts_itself():
    # "chocolate 20%" with only an emulsifier listed inside, plus 80% unlinked
    e = exposure_of(product("b", [(0, None, "cocoa", 20, False), (1, 0, None, 20, False), (2, None, None, 80, False)]))
    assert e == {("b", "cocoa"): 20}


def test_nested_two_levels_no_double_count():
    # coating 30% > milk chocolate 30% > cocoa butter 10 + sugar 20; rest 70% unlinked
    e = exposure_of(product("c", [
        (0, None, "cocoa", 30, False), (1, 0, "cocoa", 30, False), (2, 1, "cocoa", 10, False), (3, 1, "sugar", 20, False),
        (4, None, None, 70, False),
    ]))
    assert e == {("c", "cocoa"): 10, ("c", "sugar"): 20}


def test_normalized_when_estimates_do_not_sum_to_100():
    e = exposure_of(product("d", [(0, None, "sugar", 66, False), (1, None, None, 44, False)]))  # sums to 110
    assert e[("d", "sugar")] == pytest.approx(60)


def test_declared_share_and_products_kept_apart():
    out = compute_exposure(pd.concat([
        product("e", [(0, None, "cocoa", 70, True), (1, None, "cocoa", 10, False), (2, None, None, 20, False)]),
        product("f", [(0, None, "cocoa", 5, False), (1, None, None, 95, False)]),
    ], ignore_index=True)).set_index(["code", "commodity"])
    assert out.loc[("e", "cocoa"), "exposure_pct"] == 80
    assert out.loc[("e", "cocoa"), "declared_share"] == pytest.approx(70 / 80, abs=1e-3)
    assert out.loc[("f", "cocoa"), "exposure_pct"] == 5


def test_missing_estimates_are_zero_and_empty_products_dropped():
    e = exposure_of(product("g", [(0, None, "cocoa", None, False), (1, None, None, None, False)]))
    assert e == {}


@pytest.mark.parametrize("text, off_id, expected", [
    ("manteca de cacao", "en:cocoa-butter", "cocoa"), ("mantega de cacau", None, "cocoa"),
    ("aroma de chocolate", "en:chocolate-flavouring", None), ("cacauets", None, None),
    ("café descafeinado", "en:decaffeinated-coffee", "coffee"), ("cafeína", "en:caffeine", None),
    ("azúcar", "en:sugar", "sugar"), ("sucre de canya", None, "sugar"), ("jarabe de glucosa", "en:glucose-syrup", None),
    ("azúcares añadidos", None, None), ("azúcar de coco", None, None),
    ("harina de trigo", "en:wheat-flour", "wheat"), ("farina de blat", "en:corn-flour", "wheat"),
    ("blat de moro", None, None), ("trigo sarraceno", "en:buckwheat", None), ("aceites vegetales", "en:vegetable-oil", None),
    ("gluten", "en:gluten", "wheat"), ("sin gluten", None, None),
    ("aceite de girasol", "en:sunflower-oil", "sunflower_oil"), ("girasol", "en:sunflower", "sunflower_oil"),
    ("aceite de semillas de girasol", None, "sunflower_oil"), ("lecitina de girasol", "en:sunflower-lecithin", None),
    ("pipas de girasol", "en:sunflower-seed", None), ("atún en aceite de girasol", None, None),
    ("sal", "en:salt", None), (float("nan"), None, None), (None, None, None),
])
def test_keyword_rules(text, off_id, expected):
    assert link(text, off_id) == expected
