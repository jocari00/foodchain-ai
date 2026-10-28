"""C2 ingredient % estimator: training rows, features, split and baselines (pure functions, no I/O except DuckDB).

Task: predict the % of the whole product that a top-level ingredient represents, using only what is known
WITHOUT the declared percentages (position, ingredient, category, nutrition). Labels = declared top-level %
(top-level declared values are shares of the whole product; sub-ingredient values are relative to their parent).

Why not use OFF's percent_estimate as a feature or baseline: OFF computes it FROM the declared values, so on
declared ingredients it already contains the answer (within 0.5 pp for 67% of rows). Using it would be leakage.
"""

import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "data"))
from commodity_rules import link  # noqa: E402

NUTRIENTS = ["energy-kcal", "fat", "saturated-fat", "carbohydrates", "sugars", "fiber", "proteins", "salt"]
TOP_K = 250          # most frequent ingredient ids / categories kept as categories (HistGradientBoosting: < 255)
OTHER = "__other__"
TEST_SHARE = 5       # 1 in 5 products (by barcode hash) is held out


def load_rows(con, ingredients_path: str, products_path: str) -> pd.DataFrame:
    """One row per top-level ingredient of products that declare at least one top-level % (label rows have
    `percent`, the others are NaN). Includes product features."""
    nutrient_cols = ",\n".join(
        f"list_filter(p.nutriments, x -> x.name = '{n}')[1].\"100g\"::DOUBLE AS \"{n}\"" for n in NUTRIENTS
    )
    return con.sql(f"""
        WITH top AS (
            SELECT code, position, ingredient_id, text_norm, percent::DOUBLE AS percent,
                   is_in_taxonomy, has_children,
                   count(*) OVER (PARTITION BY code) AS n_top
            FROM read_parquet('{ingredients_path}') WHERE depth = 0
        ),
        labelled AS (
            SELECT DISTINCT code FROM top WHERE percent > 0 AND percent <= 100
        )
        SELECT t.*,
               coalesce(p.categories_tags[-1], '') AS category,
               coalesce(p.categories_tags[2], '') AS category_broad,
               p.nova_group::DOUBLE AS nova_group,
               {nutrient_cols}
        FROM top t JOIN labelled USING (code) JOIN read_parquet('{products_path}') p USING (code)
    """).df()


def add_commodity(rows: pd.DataFrame) -> pd.DataFrame:
    pairs = rows[["text_norm", "ingredient_id"]].drop_duplicates()
    pairs["commodity"] = [link(t, i) or "none" for t, i in zip(pairs["text_norm"], pairs["ingredient_id"])]
    return rows.merge(pairs, on=["text_norm", "ingredient_id"], how="left")


def is_test(code: str) -> bool:
    """Fixed product-level split: the same barcode is always on the same side."""
    return int(hashlib.md5(code.encode()).hexdigest(), 16) % TEST_SHARE == 0


def labelled(rows: pd.DataFrame) -> pd.DataFrame:
    """Rows we can learn from / score on: a declared % in (0, 100]."""
    return rows[(rows["percent"] > 0) & (rows["percent"] <= 100)]


class Encoder:
    """Turns rows into a numeric matrix. Vocabularies are learned on training rows only."""

    CATEGORICAL = ["ingredient_id", "category", "category_broad", "commodity"]
    NUMERIC = ["position", "n_top", "pos_rel", "is_in_taxonomy", "has_children", "nova_group", *NUTRIENTS]

    def fit(self, train: pd.DataFrame) -> "Encoder":
        self.vocab = {}
        for col in self.CATEGORICAL:
            top = train[col].fillna(OTHER).value_counts().index[:TOP_K].tolist()
            self.vocab[col] = {v: i for i, v in enumerate(top)}
        return self

    def transform(self, rows: pd.DataFrame) -> pd.DataFrame:
        X = pd.DataFrame(index=rows.index)
        for col in self.CATEGORICAL:
            vocab = self.vocab[col]
            X[col] = rows[col].fillna(OTHER).map(vocab).fillna(len(vocab)).astype(int)  # unseen -> "other" code
        X["position"] = rows["position"].astype(float)
        X["n_top"] = rows["n_top"].astype(float)
        X["pos_rel"] = rows["position"] / (rows["n_top"] - 1).clip(lower=1)
        X["is_in_taxonomy"] = rows["is_in_taxonomy"].astype(float)
        X["has_children"] = rows["has_children"].astype(float)
        for col in ["nova_group", *NUTRIENTS]:
            X[col] = rows[col].astype(float)
        return X[self.CATEGORICAL + self.NUMERIC]

    def categorical_mask(self) -> list[bool]:
        return [c in self.CATEGORICAL for c in self.CATEGORICAL + self.NUMERIC]

    def to_dict(self) -> dict:
        return {"vocab": self.vocab}


def position_baseline(train: pd.DataFrame):
    """Rule 1: the typical declared % of the k-th ingredient in a list of n (median, positions/lengths capped)."""
    key = lambda d: list(zip(d["position"].clip(upper=15), d["n_top"].clip(upper=20)))  # noqa: E731
    table = train.assign(k=key(train)).groupby("k")["percent"].median().to_dict()
    overall = float(train["percent"].median())

    def predict(rows: pd.DataFrame) -> np.ndarray:
        return np.array([table.get(k, overall) for k in key(rows)])
    return predict


def lookup_baseline(train: pd.DataFrame, min_count: int = 5):
    """Rule 2: the typical declared % of THIS ingredient in THIS category; falls back to the ingredient alone,
    then to rule 1."""
    by_pair = train.groupby(["ingredient_id", "category"])["percent"].agg(["median", "size"])
    by_pair = by_pair[by_pair["size"] >= min_count]["median"].to_dict()
    by_ing = train.groupby("ingredient_id")["percent"].agg(["median", "size"])
    by_ing = by_ing[by_ing["size"] >= min_count]["median"].to_dict()
    fallback = position_baseline(train)

    def predict(rows: pd.DataFrame) -> np.ndarray:
        fb = fallback(rows)
        out = []
        for (ing, cat), f in zip(zip(rows["ingredient_id"], rows["category"]), fb):
            out.append(by_pair.get((ing, cat), by_ing.get(ing, f)))
        return np.array(out, dtype=float)
    return predict
