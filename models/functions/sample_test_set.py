"""Sample ~300 ingredients for the function classifier's hand-labelled TEST set (issue #11, component C6).

Input:  ${DATA_DIR}/clean/unique_ingredients.parquet (data/ingredients.py), data/taxonomy/functions.yaml
Output: data/labels/functions_test.csv, committed (small, hand-made). Columns:
        text, suggested (from the E-number range, only for additives: CHECK IT), functions (fill in: labels
        separated by "|"), notes, n_products, top_lang

Sample: 220 texts drawn with probability proportional to how many products use them (what the classifier meets
in practice) + 80 E-number additives (so additive labels are not too rare). Labels: see functions.yaml.

Run from the repo root: python models/functions/sample_test_set.py
Then: python models/functions/label_stats.py  (label distribution: are some labels too rare?)
"""

import os
import re
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
DATA_DIR = os.getenv("DATA_DIR", "./data").rstrip("/")
UNIQUE = f"{DATA_DIR}/clean/unique_ingredients.parquet"
FUNCTIONS = ROOT / "data" / "taxonomy" / "functions.yaml"
OUT = ROOT / "data" / "labels" / "functions_test.csv"
SEED, N_EVERYDAY, N_ADDITIVES = 11, 220, 80
E_NUMBER = re.compile(r"\be[\s-]?(\d{3,4})[a-z]?\b", re.IGNORECASE)


def weighted_sample(df: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    """n rows without replacement, probability proportional to n_products (Efraimidis-Spirakis: top n of u^(1/w)).
    pandas refuses this when a few very common texts dominate the weights."""
    u = np.random.default_rng(seed).random(len(df))
    keys = u ** (1.0 / df.n_products.clip(lower=1).to_numpy())
    return df.iloc[np.argsort(-keys)[:n]]


def suggest(text: str, ingredient_id: str | None, ranges: list[dict]) -> str | None:
    """Suggested function for an E-number additive ('e322', 'en:e322', 'lecitina (E-322)'), else None."""
    match = E_NUMBER.search(f"{text} {ingredient_id or ''}")
    if not match:
        return None
    number = int(match.group(1))
    return next((r["function"] for r in ranges if r["from"] <= number <= r["to"]), None)


def main():
    if OUT.exists() and pd.read_csv(OUT)["functions"].notna().any():
        sys.exit(f"{OUT} already has labels: delete it first if you really want a new sample.")
    ranges = yaml.safe_load(FUNCTIONS.read_text(encoding="utf-8"))["e_number_ranges"]
    df = duckdb.sql(f"SELECT text, n_products, top_lang, top_ingredient_id FROM '{UNIQUE}' WHERE text IS NOT NULL").df()
    df = df[df.text.str.len().between(2, 80)].reset_index(drop=True)
    df["suggested"] = [suggest(t, i, ranges) for t, i in zip(df.text, df.top_ingredient_id)]

    additives = weighted_sample(df[df.suggested.notna()], N_ADDITIVES, SEED)
    everyday = weighted_sample(df.drop(additives.index), N_EVERYDAY, SEED)
    sample = pd.concat([additives, everyday]).sample(frac=1, random_state=SEED)
    sheet = sample.assign(functions=None, notes=None)[
        ["text", "suggested", "functions", "notes", "n_products", "top_lang"]]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    sheet.to_csv(OUT, index=False, encoding="utf-8")
    print(f"Wrote {OUT}: {len(sheet)} rows ({sheet.suggested.notna().sum()} with an E-number suggestion)")


if __name__ == "__main__":
    main()
