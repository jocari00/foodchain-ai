"""Substitute finder on a hand-built category: the right answers are known."""

import duckdb
import pandas as pd
import pytest

from models.substitutes import finder


GOOD = '[{"id": "en:cocoa", "text": "cocoa"}, {"id": "en:sugar", "text": "sugar"}, {"id": "en:milk", "text": "milk"}]'
RICH = "[" + ", ".join(f'{{"id": "en:i{n}", "text": "i{n}", "is_in_taxonomy": 1}}' for n in range(6)) + "]"  # a well-read list: 6 known ingredients (OFF is_in_taxonomy)


def nutriments(kcal, fat, sugars, proteins=5.0, salt=0.1):
    return [{"name": n, "100g": v} for n, v in
            [("energy-kcal", kcal), ("fat", fat), ("sugars", sugars), ("proteins", proteins), ("salt", salt)]]


@pytest.fixture()
def con():
    """12 chocolates (cocoa 70% down to 15%), 2 duplicates, 1 product without nutrition, 1 biscuit."""
    c = duckdb.connect()
    c.sql("CREATE TABLE products (code VARCHAR, name VARCHAR, brands VARCHAR, categories_tags VARCHAR[], "
          "ingredients VARCHAR, nutriments STRUCT(name VARCHAR, \"100g\" DOUBLE)[])")
    c.sql("CREATE TABLE exposure (code VARCHAR, commodity VARCHAR, exposure_pct DOUBLE)")
    rows = [(f"c{i}", f"Choco {i}", "B", ["en:snacks", "en:chocolates"], nutriments(550 - i, 35 - i, 30 + 2 * i), 70 - 5 * i)
            for i in range(12)]
    rows += [
        ("dup", "Choco 5", "B", ["en:snacks", "en:chocolates"], nutriments(545, 30, 40), 45.0),  # same name+brand as c5
        ("nonut", "No data", "B", ["en:snacks", "en:chocolates"], [], 1.0),
        ("bisc", "Biscuit", "B", ["en:snacks", "en:biscuits"], nutriments(480, 20, 25), 10.0),
        ("nocat", "No category", "B", None, nutriments(500, 30, 30), 40.0),
        # Unreadable ingredient list: no exposure row at all. Same nutrition as c0, so it would rank first.
        ("unread", "Unreadable", "B", ["en:snacks", "en:chocolates"], nutriments(550, 35, 30), None),
    ]
    for code, name, brand, tags, nut, exp in rows:
        c.execute("INSERT INTO products VALUES (?, ?, ?, ?, ?, ?)", [code, name, brand, tags, GOOD, nut])
        if exp is not None:
            c.execute("INSERT INTO exposure VALUES (?, 'cocoa', ?)", [code, exp])
    return c


def add(c, code, name, ingredients, nut, cocoa=None, sugar=None, tags=("en:snacks", "en:chocolates")):
    c.execute("INSERT INTO products VALUES (?, ?, 'B', ?, ?, ?)", [code, name, list(tags), ingredients, nut])
    for commodity, value in (("cocoa", cocoa), ("sugar", sugar)):
        if value is not None:
            c.execute("INSERT INTO exposure VALUES (?, ?, ?)", [code, commodity, value])


def test_a_broken_ingredient_list_is_never_an_alternative_but_a_short_clean_one_can_be(con):  # QA-4
    # Same nutrition as c1, 0% cocoa: it would be the best "less exposed" swap if its list were believed.
    add(con, "thin", "Thin list", '[{"id": null, "text": "CRE"}, {"id": "en:x", "text": "x"}, {"id": null, "text": "LOT 12"}]',
        nutriments(549, 34, 32), cocoa=0.0)
    add(con, "oil", "One clean ingredient", '[{"id": "en:cocoa-butter", "text": "cocoa butter", "is_in_taxonomy": 1}]', nutriments(548, 34, 31), cocoa=0.0)
    codes = [s["code"] for s in finder.find(con, "c0", "cocoa", k=20)["substitutes"]]
    assert "thin" not in codes and "oil" in codes
    assert finder.readable_list(None) is False and finder.readable_list("not json") is False and finder.readable_list("[]") is False


def test_sugar_in_the_nutrition_table_but_not_in_the_ingredients_is_a_broken_list(con):  # QA-4
    for code in ("c0", "c1", "c2", "c3", "c4", "c5", "c6", "c7", "c8", "c9", "c10", "c11"):
        con.execute("INSERT INTO exposure VALUES (?, 'sugar', 40.0)", [code])
    add(con, "lostsugar", "Sugar lost", GOOD, nutriments(550, 35, 40), sugar=0.0)  # 40 g sugars, no sugar ingredient
    add(con, "lowsugar", "Really low sugar", RICH, nutriments(549, 35, 3), sugar=0.0)
    codes = [s["code"] for s in finder.find(con, "c0", "sugar", k=20)["substitutes"]]
    assert "lowsugar" in codes and "lostsugar" not in codes


def test_one_missing_nutrition_value_does_not_block_the_search(con):  # QA-34
    add(con, "nosalt", "No salt value", GOOD, [n for n in nutriments(540, 30, 35) if n["name"] != "salt"], cocoa=60.0)
    r = finder.find(con, "nosalt", "cocoa", k=3)
    assert r["note"] is None and r["substitutes"]
    add(con, "empty", "Nothing", GOOD, [{"name": "energy-kcal", "100g": 500.0}], cocoa=60.0)
    assert finder.find(con, "empty", "cocoa")["note"] == "This product has too little nutrition data to find similar products."


def test_a_zero_in_a_category_that_normally_has_the_commodity_needs_a_well_read_list(con):  # QA-4 (wheat in bread)
    # Chocolates are ~40% cocoa at the median: a 0% from a 3-ingredient list is a gap, from a well-read list it is real.
    # OFF gives garbage an id too; only is_in_taxonomy tells (here 1 of 6 known)
    garbled = "[" + ", ".join(f'{{"id": "es:g{n}", "text": "g{n}", "is_in_taxonomy": {1 if n == 0 else 0}}}' for n in range(6)) + "]"
    add(con, "garbled", "Barely read", garbled, nutriments(549, 34, 32), cocoa=0.0)
    add(con, "wellread", "Carob bar", RICH, nutriments(548, 34, 31), cocoa=0.0)
    codes = [s["code"] for s in finder.find(con, "c0", "cocoa", k=20)["substitutes"]]
    assert "wellread" in codes and "garbled" not in codes


def test_ours_returns_only_clearly_less_exposed_products_closest_first(con):
    r = finder.find(con, "c0", "cocoa", k=3)
    assert r["category"] == "en:chocolates" and r["exposure_pct"] == 70.0
    subs = r["substitutes"]
    # c0 has 70%: "clearly less" means ≤ 70 - max(5, 14) = 56 → c3 (55%) is the closest that qualifies.
    assert [s["code"] for s in subs] == ["c3", "c4", "c5"]
    assert all(s["exposure_drop_pp"] >= 14 for s in subs)
    assert subs == sorted(subs, key=lambda s: s["nutrition_distance"])


def test_baselines_use_the_same_pool(con):
    closest = finder.find(con, "c0", "cocoa", k=3, method="closest_nutrition")["substitutes"]
    assert [s["code"] for s in closest] == ["c1", "c2", "c3"]  # nutrition only, exposure ignored
    rand = finder.find(con, "c0", "cocoa", k=3, method="random")["substitutes"]
    assert len(rand) == 3 and "c0" not in {s["code"] for s in rand}
    assert rand == finder.find(con, "c0", "cocoa", k=3, method="random")["substitutes"]  # seeded


def test_duplicates_and_products_without_nutrition_are_skipped(con):
    codes = {s["code"] for s in finder.find(con, "c0", "cocoa", k=20, method="closest_nutrition")["substitutes"]}
    assert "nonut" not in codes and "bisc" not in codes
    assert len({"c5", "dup"} & codes) == 1


def test_small_category_falls_back_to_parent(con):
    r = finder.find(con, "bisc", "cocoa", k=3, method="closest_nutrition")
    assert r["category"] == "en:snacks"  # en:biscuits has only itself


def test_not_exposed_unknown_and_least_exposed(con):
    # c11 becomes a readable product with sugar but no cocoa: a known 0% (not an unknown exposure).
    con.execute("UPDATE exposure SET commodity = 'sugar' WHERE code = 'c11'")
    con.execute("UPDATE products SET ingredients = ? WHERE code = 'c11'", [RICH])
    assert "no cocoa" in finder.find(con, "c11", "cocoa")["note"]
    assert finder.find(con, "nope", "cocoa") is None
    lowest = finder.find(con, "c10", "cocoa")  # 20%: nothing is ≥5 points lower except c11 (now 0%)
    assert [s["code"] for s in lowest["substitutes"]] == ["c11"]
    with pytest.raises(ValueError):
        finder.find(con, "c0", "cocoa", method="magic")


def test_product_without_categories(con):
    assert "Not enough similar products" in finder.find(con, "nocat", "cocoa")["note"]


def test_distance_is_zero_when_no_nutrient_varies():
    pool = pd.DataFrame({n: [1.0, 1.0] for n in finder.NUTRIENTS})
    assert finder.nutrition_distance(pool, pool.iloc[0]).tolist() == [0.0, 0.0]


@pytest.mark.parametrize("method", finder.METHODS)
def test_products_with_unknown_exposure_are_never_candidates(con, method):
    result = finder.find(con, "c0", "cocoa", k=20, method=method)
    assert "unread" not in [s["code"] for s in result["substitutes"]]

def test_alternatives_are_the_same_kind_of_product(con):  # QA2-21 (a bread filed under sweet snacks must not get chocolate)
    hazel = '[{"id": "en:hazelnut", "text": "hazelnut"}, {"id": "en:sugar", "text": "sugar"}, {"id": "en:milk", "text": "milk"}]'
    add(con, "spread", "Hazelnut spread", hazel, nutriments(550, 35, 40), cocoa=50.0, tags=("en:a", "en:snacks", "en:chocolates"))
    # the 12 chocolates share 2 of the target's 3 tags and have no hazelnut: not the same kind of product
    assert finder.find(con, "spread", "cocoa", k=20)["substitutes"] == []
    add(con, "twin", "Another spread", GOOD, nutriments(551, 35, 38), cocoa=5.0, tags=("en:a", "en:snacks", "en:chocolates"))
    add(con, "has-it", "Hazelnut bar", hazel, nutriments(552, 35, 37), cocoa=6.0)
    codes = [s["code"] for s in finder.find(con, "spread", "cocoa", k=20)["substitutes"]]
    assert set(codes) == {"twin", "has-it"}  # 3 shared tags, or the main ingredient
