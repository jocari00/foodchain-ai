"""Substitute finder v0: less-exposed alternatives to a product (consumer side, issue #35).

For a product and a commodity (e.g. cocoa):
0. Candidates: only products where the linker found at least one of the five commodities. A product with no
   exposure row at all usually has no readable ingredient list (packaging OCR, price labels): its exposure is
   unknown, not 0%, so it must not be offered as a "less exposed" alternative.
1. Category: the most specific OFF category of the product that has at least MIN_POOL other products;
   otherwise its parent, and so on up the product's category list.
2. Nutrition distance: per-100 g values (energy, fat, saturated fat, carbohydrates, sugars, fiber, proteins,
   salt), each scaled by its spread within the category, then the root mean square difference.
3. Methods (model-eval skill: the same category and pool for all three):
   - "ours":              candidates clearly less exposed (at least MIN_DROP_PP points and MIN_DROP_REL lower),
                          closest nutrition first;
   - "closest_nutrition": baseline, closest nutrition first, exposure ignored;
   - "random":            baseline, random products of the category.

Works on a DuckDB connection with the API's `products` and `exposure` tables (api/products.py).
"""

import json
import random

import pandas as pd

NUTRIENTS = ["energy-kcal", "fat", "saturated-fat", "carbohydrates", "sugars", "fiber", "proteins", "salt"]
REQUIRED = ["energy-kcal", "fat", "sugars", "proteins", "salt"]  # a candidate without these is skipped
MIN_TARGET_NUTRIENTS = 4  # the product itself needs at least this many of NUTRIENTS (the distance uses the ones it has)
MIN_RECOGNISED = 3  # a candidate's ingredient list must have this many recognised ingredients (or be short and clean)
MIN_KNOWN, KNOWN_SHARE = 3, 0.6  # to claim 0% of a commodity the category normally has: known ingredients (QA-4, wheat in bread)
TYPICAL_PCT = 20.0  # the commodity is "normal" in a category when the median product has at least this much of it
SUGAR_CLAIMED_G = 10.0  # a candidate with this many g of sugars per 100 g but no sugar ingredient has a broken list (QA-4)
MIN_POOL = 10  # products a category needs to be used
SAME_TYPE_TAGS = 3  # category tags shared with the target that make a candidate the same type without the ingredient test
MIN_DROP_PP, MIN_DROP_REL = 5.0, 0.2  # "clearly less exposed": ≥5 points AND ≥20% lower
METHODS = ("ours", "closest_nutrition", "random")


def _nutrient(name: str) -> str:
    return f"""list_filter(nutriments, lambda x: x.name = '{name}')[1]."100g"::DOUBLE AS "{name}" """


def _recognised(ingredients: str | None) -> tuple[int, int]:
    """(entries with an OFF id, all entries) of an ingredient list; (0, 0) when it can't be read."""
    try:
        entries = json.loads(ingredients or "[]")
    except (TypeError, ValueError):
        return 0, 0
    return sum(1 for i in entries if isinstance(i, dict) and i.get("id")), len(entries)


def readable_list(ingredients: str | None) -> bool:
    """False for lists that are packaging OCR or truncated: fewer than MIN_RECOGNISED ingredients with an OFF id, unless
    the list is short and every entry is recognised (olive oil, sugar). Such a product's 0% of a commodity is a gap in
    the data, not a fact, so it must not be offered as the "less exposed" alternative (QA-4)."""
    recognised, total = _recognised(ingredients)
    return recognised >= MIN_RECOGNISED or (0 < total <= 2 and recognised == total)


def trusted_zero(ingredients: str | None) -> bool:
    """A 0% claim needs more evidence than a readable list. OFF gives every entry an id, garbage included ("PAN ESPEC
    INGREDAT" -> es:pan-espec-ingredat), so the real signal is `is_in_taxonomy`: at least MIN_KNOWN entries and
    KNOWN_SHARE of them known, or a short list that is entirely known. Used where the category normally contains the
    commodity (bread without any wheat flour). Measured on the real tables by Bosco's Claude Code (QA2-2)."""
    try:
        entries = [i for i in json.loads(ingredients or "[]") if isinstance(i, dict)]
    except (TypeError, ValueError):
        return False
    known = sum(1 for i in entries if i.get("is_in_taxonomy") == 1)
    share = known / len(entries) if entries else 0.0
    return (known >= MIN_KNOWN and share >= KNOWN_SHARE) or (0 < len(entries) <= 2 and known == len(entries))

def main_ingredient(ingredients: str | None) -> str | None:
    """The id of the first ingredient that is not water ("en:flour"), or None when the list can't be read."""
    try:
        entries = json.loads(ingredients or "[]")
    except (TypeError, ValueError):
        return None
    for entry in entries:
        if isinstance(entry, dict) and entry.get("id") and entry["id"] != "en:water":
            return entry["id"]
    return None


def same_type(target_ingredient: str | None, target_tags: list, row) -> bool:
    """A candidate is "the same kind of product" when it shares SAME_TYPE_TAGS category tags with the target (all of them, if\n    the target has fewer), or
    contains the target's main ingredient. A bread filed under "sweet snacks" must not be offered chocolate or popcorn,
    and a cola must not be offered oat drinks (QA2-21)."""
    tags = list(row.categories_tags) if isinstance(row.categories_tags, (list, tuple)) or hasattr(row.categories_tags, "tolist") else []
    if len(set(tags) & set(target_tags)) >= min(SAME_TYPE_TAGS, len(target_tags)) or target_ingredient is None:
        return True
    try:
        ids = {i.get("id") for i in json.loads(row.ingredients or "[]") if isinstance(i, dict)}
    except (TypeError, ValueError):
        return False
    return target_ingredient in ids

def _products(con, where: str, params: dict, commodity: str) -> pd.DataFrame:
    return con.execute(
        f"""
        SELECT p.code, p.name, p.brands, p.categories_tags, p.ingredients, coalesce(e.exposure_pct, 0)::DOUBLE AS exposure_pct,
               {", ".join(_nutrient(n) for n in NUTRIENTS)}
        FROM products p LEFT JOIN exposure e ON e.code = p.code AND e.commodity = $commodity
        WHERE {where}
        """,
        params | {"commodity": commodity},
    ).df()


def _pool(con, tag: str, code: str, commodity: str) -> pd.DataFrame:
    pool = _products(con, "list_contains(p.categories_tags, $tag) AND p.code <> $code "
                          "AND p.code IN (SELECT code FROM exposure)",  # exposure known (see step 0)
                     {"tag": tag, "code": code}, commodity)
    pool = pool.dropna(subset=REQUIRED + ["name"])
    pool = pool[pool["ingredients"].map(readable_list).astype(bool)]  # QA-4: no broken lists among the candidates
    if commodity == "sugar":  # sugars in the nutrition table but none among the ingredients: the list lost the sugar
        pool = pool[~((pool.exposure_pct < 1.0) & (pool["sugars"] >= SUGAR_CLAIMED_G))]
    if len(pool) and pool.exposure_pct.median() >= TYPICAL_PCT:  # e.g. bread and wheat: a 0% needs a well-read list
        pool = pool[~((pool.exposure_pct < 1.0) & ~pool["ingredients"].map(trusted_zero).astype(bool))]
    # OFF has the same product under several barcodes: keep one per name + brand.
    key = pool["name"].str.lower().str.strip() + "|" + pool["brands"].fillna("").str.lower().str.strip()
    return pool.loc[~key.duplicated()].reset_index(drop=True)


def find(con, code: str, commodity: str, k: int = 5, method: str = "ours", seed: int = 0) -> dict | None:
    """Substitutes for one product. None if the product does not exist."""
    target = _products(con, "p.code = $code", {"code": code}, commodity)
    if target.empty:
        return None
    t = target.iloc[0]
    result = {
        "code": code, "commodity": commodity, "method": method, "exposure_pct": round(float(t.exposure_pct), 1),
        "category": None, "substitutes": [], "note": None,
    }
    if t.exposure_pct <= 0:
        result["note"] = f"This product contains no {commodity.replace('_', ' ')} that we can detect."
        return result
    if t[NUTRIENTS].notna().sum() < MIN_TARGET_NUTRIENTS:  # QA-34: one missing value (say salt) must not block it
        result["note"] = "This product has too little nutrition data to find similar products."
        return result

    # No categories comes back as None or pd.NA depending on the query: both mean no list.
    tags = list(t.categories_tags) if isinstance(t.categories_tags, (list, tuple)) or hasattr(
        t.categories_tags, "tolist") else []
    pool = None
    for tag in reversed(tags):  # most specific first
        pool = _pool(con, tag, code, commodity)
        pool = pool[pool["name"].str.lower().str.strip() != str(t["name"]).lower().strip()]
        if len(pool) >= MIN_POOL:
            result["category"] = tag
            break
    if result["category"] is None:
        result["note"] = "Not enough similar products in its categories to suggest alternatives."
        return result

    ingredient = main_ingredient(t.ingredients)
    pool = pool[[same_type(ingredient, tags, row) for row in pool.itertuples()]].reset_index(drop=True)  # QA2-21
    if pool.empty:
        result["note"] = "Not enough similar products in its categories to suggest alternatives."
        return result

    pool = pool.assign(distance=nutrition_distance(pool, t))
    if method == "ours":
        drop = max(MIN_DROP_PP, MIN_DROP_REL * t.exposure_pct)
        chosen = pool[pool.exposure_pct <= t.exposure_pct - drop].sort_values(["distance", "code"]).head(k)
        if chosen.empty:
            result["note"] = "No clearly less-exposed product in this category."
    elif method == "closest_nutrition":
        chosen = pool.sort_values(["distance", "code"]).head(k)
    elif method == "random":
        chosen = pool.iloc[random.Random(f"{seed}-{code}").sample(range(len(pool)), min(k, len(pool)))]
    else:
        raise ValueError(f"Unknown method {method!r}, expected one of {METHODS}")

    result["substitutes"] = [
        {
            "code": row.code, "name": row.name, "brands": row.brands,
            "exposure_pct": round(row.exposure_pct, 1),
            "exposure_drop_pp": round(t.exposure_pct - row.exposure_pct, 1),
            "nutrition_distance": round(row.distance, 2),
        }
        for row in chosen.itertuples()
    ]
    return result


def nutrition_distance(pool: pd.DataFrame, target: pd.Series) -> pd.Series:
    """Root mean square of per-nutrient differences, each scaled by the category's spread (std)."""
    squared = []
    for n in NUTRIENTS:
        if pd.isna(target[n]):
            continue
        spread = pool[n].std()
        if not spread or pd.isna(spread):
            continue
        squared.append(((pool[n] - target[n]) / spread) ** 2)
    if not squared:  # no nutrient varies within the category: every candidate is equally close
        return pd.Series(0.0, index=pool.index)
    # A nutrient missing for a candidate does not count against it (mean over the ones it has).
    return pd.concat(squared, axis=1).mean(axis=1, skipna=True) ** 0.5
