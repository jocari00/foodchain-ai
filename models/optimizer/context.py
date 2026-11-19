"""Build the optimizer's Context (models/optimizer/recipe.py) from the precomputed tables, and read a product's recipe.

Tables (all under ${DATA_DIR}/features/, written by `python models/optimizer/context.py`, except the C6 one):
- ingredient_nutrients.parquet  token + one column per nutrient   (models/optimizer/nutrients.py)
- ingredient_pairs.parquet      a, b, pmi                           (this file: co-occurrence of ingredients in OFF)
- ingredient_tokens.parquet     token, text                         (this file: a representative text per token, so the
                                                                    C6 function table, which is keyed by text, can be used)
- ingredient_functions.parquet  text, functions                     (C6, models/functions/classify.py)
Everything here is pure Python + DuckDB: the API Lambda runs it (no torch, no scipy).
"""

import math
import sys
from itertools import combinations
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

from models.optimizer import recipe as R  # noqa: E402

SUBSTITUTIONS = Path(__file__).with_name("substitutions.yaml")
MIN_PAIR_COUNT = 5
SMOOTHING = 0.5


def token_text(token: str) -> str:
    """Fallback text for a token with no representative text: 'en:cane-sugar' -> 'cane sugar'."""
    return token.split(":", 1)[-1].replace("-", " ")


def substitution_table(tokens: set[str]) -> dict[str, list[str]]:
    """token -> the other ids of its role group, only those in `tokens` (they have a nutrient profile)."""
    groups = yaml.safe_load(SUBSTITUTIONS.read_text(encoding="utf-8"))["groups"]
    table: dict[str, list[str]] = {}
    for group in groups:
        present = [i for i in group["ids"] if i in tokens]
        for token in present:
            table.setdefault(token, [])
            table[token] += [i for i in present if i != token and i not in table[token]]
    return table


def compute_pmi(recipes: dict[str, dict], vocabulary: set[str]) -> dict[tuple[str, str], float]:
    """PMI in bits of every pair of vocabulary tokens that share at least MIN_PAIR_COUNT products (a < b)."""
    n = len(recipes)
    single: dict[str, int] = {}
    pair: dict[tuple[str, str], int] = {}
    for shares in recipes.values():
        tokens = sorted(t for t in shares if t in vocabulary)
        for t in tokens:
            single[t] = single.get(t, 0) + 1
        for p in combinations(tokens, 2):
            pair[p] = pair.get(p, 0) + 1
    out = {}
    for (a, b), c in pair.items():
        if c >= MIN_PAIR_COUNT:
            expected = single[a] * single[b] / n
            out[(a, b)] = math.log2((c + SMOOTHING) / (expected + SMOOTHING))
    return out


def load_context(data_dir: str) -> R.Context:
    """Context from the tables in `data_dir` (a folder or s3://). A missing optional table degrades gracefully."""
    import duckdb

    base = data_dir.rstrip("/")
    con = duckdb.connect()
    if base.startswith("s3://"):
        con.sql("INSTALL httpfs; LOAD httpfs; CREATE SECRET (TYPE s3, PROVIDER credential_chain)")

    def table(name: str):
        try:
            return con.sql(f"SELECT * FROM '{base}/features/{name}.parquet'").df()
        except Exception:
            return None

    nutrients = table("ingredient_nutrients")
    if nutrients is None:
        raise FileNotFoundError(f"{base}/features/ingredient_nutrients.parquet: run models/optimizer/nutrients.py first")
    tokens = nutrients["token"].tolist()
    profiles = {c: nutrients[c].to_numpy(dtype=float) for c in nutrients.columns if c != "token"}

    texts_df, functions_df, pairs_df = table("ingredient_tokens"), table("ingredient_functions"), table("ingredient_pairs")
    texts = dict(zip(texts_df["token"], texts_df["text"])) if texts_df is not None else {}
    by_text = ({t.lower(): set(f.split("|")) for t, f in zip(functions_df["text"], functions_df["functions"])}
               if functions_df is not None else {})
    pmi = {(a, b): v for a, b, v in zip(pairs_df["a"], pairs_df["b"], pairs_df["pmi"])} if pairs_df is not None else {}
    return build_context(tokens, profiles, texts, by_text, pmi)


def build_context(tokens: list[str], profiles: dict, texts: dict[str, str], functions_by_text: dict[str, set[str]],
                  pmi: dict) -> R.Context:
    """Context from in-memory pieces (used by load_context and by the evaluation, which fits its own profiles)."""
    import commodity_rules
    from models.functions import rules

    functions, commodity, names = {}, {}, {}
    for token in tokens:
        text = str(texts.get(token) or token_text(token))
        names[token] = text
        functions[token] = functions_by_text.get(text.lower()) or set(rules.predict(text))
        commodity[token] = commodity_rules.link(text, token)
    return R.Context(tokens, profiles, functions, commodity, pmi, substitution_table(set(tokens)))

def main():
    import pandas as pd

    import storage
    from models.optimizer import nutrients as N

    recipes = N.load_recipes(storage.path("clean", "ingredients.parquet"))
    vocabulary = set(N.vocabulary(recipes)) - {N.REST}
    con = storage.connect()
    pmi = compute_pmi(recipes, vocabulary)
    pairs = pd.DataFrame([(a, b, v) for (a, b), v in pmi.items()], columns=["a", "b", "pmi"])
    texts = con.sql(f"""
        SELECT COALESCE(ingredient_id, text_norm) AS token, mode(text_norm) AS text
        FROM '{storage.path("clean", "ingredients.parquet")}' WHERE text_norm IS NOT NULL GROUP BY 1
    """).df()
    texts = texts[texts.token.isin(vocabulary)]
    for name, frame in {"ingredient_pairs": pairs, "ingredient_tokens": texts}.items():
        out = storage.path("features", f"{name}.parquet")
        storage.ensure_parent(out)
        con.register("frame", frame)
        con.sql(f"COPY frame TO '{out}' (FORMAT parquet)")
        print(f"Wrote {out}: {len(frame)} rows")


if __name__ == "__main__":
    main()
