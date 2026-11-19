"""Nutrient profile per ingredient (C9): what 100 g of each ingredient contributes, learned from OFF products.

Model: for a product, nutrient per 100 g ~ sum over its top-level ingredients of (share of the product) x (nutrient
per 100 g of that ingredient). The shares are OFF's own `percent_estimate`. The per-ingredient profiles are found with
non-negative least squares (no ingredient can have negative fat), one nutrient at a time. Ingredients seen in fewer
than MIN_PRODUCTS products are pooled into one "__rest__" column so they do not get unstable profiles.

Honest evaluation: profiles are fitted on the train products and scored on held-out test products (split by product,
the same hash split as the Ingredient BERT), against a baseline that always predicts the mean of the train products.
Also reported: how often the Nutri-Score GRADE computed from the predicted nutrients equals the grade computed from
the product's real nutrients (the error that matters for the optimizer).

Input:  ${DATA_DIR}/clean/ingredients.parquet, ${DATA_DIR}/clean/off_spain.parquet
Output: ${DATA_DIR}/features/ingredient_nutrients.parquet   token + one column per nutrient (profiles fitted on ALL products)
Run from the repo root: python models/optimizer/nutrients.py
"""

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

from models.ingredient_bert import prepare  # noqa: E402  (split_of: same product split as C7)
from models.optimizer import nutriscore  # noqa: E402

NUTRIENTS = ["energy-kcal", "fat", "saturated-fat", "carbohydrates", "sugars", "fiber", "proteins", "salt",
             "fruits-vegetables-nuts-estimate-from-ingredients"]
REST = "__rest__"
MIN_PRODUCTS = 20


def load_recipes(ingredients_path: str, limit_products: int = 0) -> dict[str, dict[str, float]]:
    """code -> {token: share of the product (0..1)}: top-level ingredients with OFF's percent estimate, normalized."""
    import storage

    rows = storage.connect().sql(f"""
        SELECT code, COALESCE(ingredient_id, text_norm) AS token, percent_estimate
        FROM '{ingredients_path}'
        WHERE depth = 0 AND percent_estimate IS NOT NULL AND percent_estimate > 0
          AND COALESCE(ingredient_id, text_norm) IS NOT NULL
        ORDER BY code, idx
    """).fetchall()
    recipes: dict[str, dict[str, float]] = {}
    for code, token, pct in rows:
        if limit_products and code not in recipes and len(recipes) >= limit_products:
            continue
        shares = recipes.setdefault(code, {})
        shares[token] = shares.get(token, 0.0) + float(pct)
    return {code: {t: p / sum(s.values()) for t, p in s.items()} for code, s in recipes.items() if sum(s.values()) > 0}


def load_nutrients(off_path: str, codes: set[str] | None = None) -> dict[str, dict[str, float]]:
    """code -> {nutrient: value per 100 g} for the nutrients in NUTRIENTS."""
    import storage

    names = ", ".join(f"'{n}'" for n in NUTRIENTS)
    rows = storage.connect().sql(f"""
        SELECT code, n.name, n."100g"
        FROM (SELECT code, unnest(nutriments) AS n FROM '{off_path}' WHERE nutriments IS NOT NULL)
        WHERE n.name IN ({names}) AND n."100g" IS NOT NULL
    """).fetchall()
    out: dict[str, dict[str, float]] = {}
    for code, name, value in rows:
        if codes is None or code in codes:
            out.setdefault(code, {})[name] = float(value)
    return out


def vocabulary(recipes: dict[str, dict[str, float]], min_products: int = MIN_PRODUCTS) -> list[str]:
    counts: dict[str, int] = {}
    for shares in recipes.values():
        for token in shares:
            counts[token] = counts.get(token, 0) + 1
    return sorted(t for t, n in counts.items() if n >= min_products) + [REST]


def design_matrix(recipes: list[dict[str, float]], tokens: list[str]):
    """Sparse products x tokens matrix of shares; tokens outside the vocabulary add to the REST column."""
    from scipy import sparse

    index = {t: i for i, t in enumerate(tokens)}
    rows, cols, data = [], [], []
    for r, shares in enumerate(recipes):
        for token, share in shares.items():
            rows.append(r)
            cols.append(index.get(token, index[REST]))
            data.append(share)
    return sparse.csr_matrix((data, (rows, cols)), shape=(len(recipes), len(tokens)))


def fit_profiles(recipes: list[dict[str, float]], targets: list[dict[str, float]], tokens: list[str]) -> dict[str, np.ndarray]:
    """{nutrient: profile per token}, by non-negative least squares on the products that report that nutrient."""
    from scipy.optimize import lsq_linear

    X = design_matrix(recipes, tokens)
    profiles = {}
    for nutrient in NUTRIENTS:
        have = np.array([i for i, t in enumerate(targets) if nutrient in t])
        if len(have) < 10:
            continue
        y = np.array([targets[i][nutrient] for i in have])
        profiles[nutrient] = lsq_linear(X[have], y, bounds=(0, np.inf), lsmr_tol="auto").x
    return profiles


def predict(profiles: dict[str, np.ndarray], tokens: list[str], shares: dict[str, float]) -> dict[str, float]:
    """Nutrients per 100 g of a recipe (shares sum to 1)."""
    index = {t: i for i, t in enumerate(tokens)}
    out = {}
    for nutrient, profile in profiles.items():
        out[nutrient] = float(sum(share * profile[index.get(token, index[REST])] for token, share in shares.items()))
    return out


def evaluate(recipes: dict[str, dict[str, float]], nutrients: dict[str, dict[str, float]], seed: int = prepare.SEED) -> dict:
    """Fit on the train products, score on the held-out test products."""
    codes = sorted(c for c in recipes if c in nutrients)
    train = [c for c in codes if prepare.split_of(c, seed) == "train"]
    test = [c for c in codes if prepare.split_of(c, seed) == "test"]
    tokens = vocabulary({c: recipes[c] for c in train})
    profiles = fit_profiles([recipes[c] for c in train], [nutrients[c] for c in train], tokens)
    report = {"n_train": len(train), "n_test": len(test), "vocabulary": len(tokens), "nutrients": {}}
    for nutrient, _ in profiles.items():
        actual = [(c, nutrients[c][nutrient]) for c in test if nutrient in nutrients[c]]
        if not actual:
            continue
        mean = np.mean([nutrients[c][nutrient] for c in train if nutrient in nutrients[c]])
        errors = [abs(predict(profiles, tokens, recipes[c])[nutrient] - v) for c, v in actual]
        report["nutrients"][nutrient] = {"mae": float(np.mean(errors)),
                                         "baseline_mae": float(np.mean([abs(mean - v) for _, v in actual])),
                                         "n": len(actual)}
    same = total = 0
    for c in test:
        real = nutriscore.from_nutrients(nutrients[c])
        if real is None:
            continue
        guess = nutriscore.from_nutrients(predict(profiles, tokens, recipes[c]))
        if guess is None:
            continue
        total += 1
        same += nutriscore.grade(real) == nutriscore.grade(guess)
    report["grade_agreement"] = same / total if total else None
    report["grade_agreement_n"] = total
    return report


def main():
    import storage

    recipes = load_recipes(storage.path("clean", "ingredients.parquet"))
    nutrients = load_nutrients(storage.path("clean", "off_spain.parquet"), set(recipes))
    print(f"{len(recipes)} products with a recipe, {len(nutrients)} with nutrients")
    report = evaluate(recipes, nutrients)
    print(f"held-out test: {report['n_test']} products, vocabulary {report['vocabulary']} tokens")
    for nutrient, s in report["nutrients"].items():
        print(f"  {nutrient}: MAE {s['mae']:.2f} vs mean baseline {s['baseline_mae']:.2f} (n={s['n']})")
    print(f"  Nutri-Score grade from predicted nutrients = grade from real nutrients: {report['grade_agreement']}")

    codes = [c for c in recipes if c in nutrients]
    tokens = vocabulary({c: recipes[c] for c in codes})
    profiles = fit_profiles([recipes[c] for c in codes], [nutrients[c] for c in codes], tokens)
    import pandas as pd

    frame = pd.DataFrame({"token": tokens, **{n: p for n, p in profiles.items()}})
    out = storage.path("features", "ingredient_nutrients.parquet")
    storage.ensure_parent(out)
    con = storage.connect()
    con.register("frame", frame)
    con.sql(f"COPY frame TO '{out}' (FORMAT parquet)")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
