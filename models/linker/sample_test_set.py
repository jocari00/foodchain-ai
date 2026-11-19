"""Sample the 300 ingredient texts for the linker's hand-labelled TEST set (issue #6, component C1).

Input:  ${DATA_DIR}/clean/unique_ingredients.parquet (data/ingredients.py)
Output: data/labels/linker_test.csv, committed: small and hand-made, not raw data.
        models/linker/test_sample_parts.csv: which part of the sample each text came from (do not look while
        labelling: it hints at the answer).

The sample mixes three parts, so that F1 is meaningful for every commodity:
- 150 "everyday" texts, drawn with probability proportional to how many products use them
  (what the linker meets in practice);
- 125 "likely positives": 25 per commodity among texts containing one of its keywords in any language
  (otherwise rare commodities like coffee would get 2-3 test rows);
- up to 25 known hard cases from commodities.yaml (flavourings, lecithin, buckwheat, unspecified oils...).
The sheet is BLIND: the keyword baseline's answer is not shown. 50 rows are marked `double_label` for a second
person, to measure agreement (models/linker/agreement.py).

How to label (`commodity` column): one id from data/taxonomy/commodities.yaml (cocoa, coffee, sugar, wheat,
sunflower_oil) or `none`. Label from the TEXT, not the OFF id. Follow the YAML rules (derived ingredients map to
their source; flavourings, additives and allergen statements are `none`; unspecified "aceite vegetal" is `none`).
Some texts are several ingredients OFF failed to split ("sal azúcar aroma natural") or label noise: label the
in-scope commodity if exactly one appears, otherwise `none`, and write "multi" or "noise" in `notes`.
Never use these rows for training.

Run from the repo root: python models/linker/sample_test_set.py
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
TAXONOMY = ROOT / "data" / "taxonomy" / "commodities.yaml"
OUT = ROOT / "data" / "labels" / "linker_test.csv"
PARTS = Path(__file__).resolve().parent / "test_sample_parts.csv"

SEED = 6
N_EVERYDAY, N_PER_COMMODITY, N_HARD, N_DOUBLE = 150, 25, 25, 50


def weighted_sample(df: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    """n rows without replacement, probability proportional to n_products (Efraimidis-Spirakis: top n of u^(1/w)).
    pandas refuses this when a few very common texts dominate the weights."""
    u = np.random.default_rng(seed).random(len(df))
    keys = u ** (1.0 / df.n_products.clip(lower=1).to_numpy())
    return df.iloc[np.argsort(-keys)[:n]]


def hard_cases(taxonomy: dict) -> list[str]:
    """Texts the YAML names as exclusions or ambiguous cases ('a / b / c' lists are split)."""
    texts = []
    for c in taxonomy["commodities"]:
        for item in c.get("exclude", []):
            texts += [t.strip() for t in str(item).split("/")]
    for group in taxonomy.get("ambiguous", []):
        texts += group["texts"]
    return list(dict.fromkeys(t.lower() for t in texts if t.strip()))


def main():
    if OUT.exists() and pd.read_csv(OUT)["commodity"].notna().any():
        sys.exit(f"{OUT} already has labels: delete it first if you really want a new sample.")
    taxonomy = yaml.safe_load(TAXONOMY.read_text(encoding="utf-8"))
    df = duckdb.sql(f"SELECT text, n_products, top_lang FROM '{UNIQUE}' WHERE text IS NOT NULL").df()
    # Very long texts are whole ingredient lists that OFF failed to split: not single ingredients.
    df = df[df.text.str.len().between(2, 80)].reset_index(drop=True)

    picked = []
    hard = df[df.text.isin(hard_cases(taxonomy))].sort_values("n_products", ascending=False).head(N_HARD)
    picked.append(hard.assign(part="hard"))

    for c in taxonomy["commodities"]:
        keywords = re.compile("|".join(f"(?:{p})" for p in c["match"]["text"]), re.IGNORECASE)
        pool = df[df.text.map(lambda t: bool(keywords.search(t))) & ~df.text.isin(pd.concat(picked).text)]
        picked.append(pool.sample(min(N_PER_COMMODITY, len(pool)), random_state=SEED).assign(part=f"keyword:{c['id']}"))

    rest = df[~df.text.isin(pd.concat(picked).text)]
    picked.append(weighted_sample(rest, N_EVERYDAY, SEED).assign(part="everyday"))

    sample = pd.concat(picked).sample(frac=1, random_state=SEED).reset_index(drop=True)  # shuffle: blind
    sample["double_label"] = 0
    sample.loc[sample.sample(N_DOUBLE, random_state=SEED).index, "double_label"] = 1
    sample[["text", "part"]].to_csv(PARTS, index=False, encoding="utf-8")
    sheet = sample.assign(commodity=None, commodity_2=None, notes=None)[
        ["text", "commodity", "commodity_2", "double_label", "notes", "n_products", "top_lang"]]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    sheet.to_csv(OUT, index=False, encoding="utf-8")
    print(f"Wrote {OUT}: {len(sample)} rows")
    print(sample.part.str.split(":").str[0].value_counts().to_string())
    print("languages:", sample.top_lang.value_counts().head(6).to_dict())


if __name__ == "__main__":
    main()
