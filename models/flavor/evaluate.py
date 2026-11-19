"""Score C8 flavor embeddings on known substitutes (model-eval skill).

Test set:  models/flavor/substitute_pairs.csv, 32 culinary substitute pairs written BEFORE looking at any model
           output, using only ingredients FlavorGraph covers. Each pair is asked both ways (64 queries).
Question:  among the other 416 ingredients, at what rank does the known substitute come?
Metric:    hit@5 (substitute in the top 5). Secondary: MRR (mean of 1/rank).
Baselines: random order; same food category first (FlavorGraph's category file); similar names (character
           3-gram TF-IDF of the ingredient names, so 'sweet_potato' is close to 'potato').
           Random and same-category are computed exactly (expected value over random orders), not sampled.
Outputs:   MLflow runs (experiment "flavor") and the C8 row in docs/RESULTS.md.

Run from the repo root: python models/flavor/evaluate.py   (needs clean/flavor_*.parquet: python data/flavorgraph.py)
"""

import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))
import storage  # noqa: E402

from models.flavor.similarity import FlavorSpace, load_from, tie_aware_rank  # noqa: E402

PAIRS = Path(__file__).resolve().parent / "substitute_pairs.csv"
RESULTS = ROOT / "docs" / "RESULTS.md"
K = 5


def queries(pairs: pd.DataFrame) -> list[tuple[str, str]]:
    return [(a, b) for a, b in zip(pairs.ingredient, pairs.substitute)] + \
           [(b, a) for a, b in zip(pairs.ingredient, pairs.substitute)]


def random_scores(n: int) -> tuple[float, float]:
    """Expected hit@K and MRR when the target is at a uniformly random rank among n candidates."""
    return min(K, n) / n, float(np.mean(1 / np.arange(1, n + 1)))


def category_scores(space: FlavorSpace, q: str, t: str) -> tuple[float, float]:
    """Same category ranked first (random order inside), then the rest (random order). Expected values."""
    n = len(space.names) - 1
    cat = space.categories.get(q)
    same = [x for x in space.names if x != q and cat is not None and space.categories.get(x) == cat]
    m = len(same)
    if t in same:
        return min(K, m) / m, float(np.mean(1 / np.arange(1, m + 1)))
    rest = n - m
    return max(0, K - m) / rest, float(np.mean(1 / np.arange(m + 1, n + 1)))


def name_space(names: list[str]) -> np.ndarray:
    """Character 3-gram TF-IDF of the names, L2-normalised (numpy only)."""
    grams = [{f"{w}"[i:i + 3] for w in [f" {x.replace('_', ' ')} "] for i in range(len(w) - 2)} for x in names]
    vocab = {g: k for k, g in enumerate(sorted(set().union(*grams)))}
    m = np.zeros((len(names), len(vocab)))
    for r, gs in enumerate(grams):
        for g in gs:
            m[r, vocab[g]] = 1.0
    m *= np.log((1 + len(names)) / (1 + m.sum(axis=0))) + 1
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def rank_by(vectors: np.ndarray, names: list[str], q: str, t: str) -> float:
    i = names.index(q)
    return tie_aware_rank(vectors @ vectors[i], i, names.index(t))


def score(space: FlavorSpace, pairs: pd.DataFrame) -> pd.DataFrame:
    missing = sorted({x for q in queries(pairs) for x in q if x not in space.index})
    if missing:
        sys.exit(f"Not in the flavor data: {missing}. Fix substitute_pairs.csv.")
    n = len(space.names) - 1
    names_m = name_space(space.names)
    rows = {"flavor (ours)": [], "similar names": [], "same category": [], "random": []}
    for q, t in queries(pairs):
        r = space.rank_of(q, t)
        rows["flavor (ours)"].append((float(r <= K), 1 / r))
        r = rank_by(names_m, space.names, q, t)
        rows["similar names"].append((float(r <= K), 1 / r))
        rows["same category"].append(category_scores(space, q, t))
        rows["random"].append(random_scores(n))
    table = pd.DataFrame({m: {"hit_at_5": np.mean([h for h, _ in v]), "mrr": np.mean([x for _, x in v])}
                          for m, v in rows.items()}).T
    table["queries"] = len(queries(pairs))
    return table


def per_pair(space: FlavorSpace, pairs: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame([{"query": q, "target": t, "rank": space.rank_of(q, t),
                          "top5": ", ".join(n["ingredient"] for n in space.similar(q, K)["neighbors"])}
                         for q, t in queries(pairs)])


def log_mlflow(table: pd.DataFrame, n_ingredients: int):
    import mlflow

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"file:{ROOT / 'mlruns'}"))
    mlflow.set_experiment("flavor")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT)
    for method, row in table.iterrows():
        with mlflow.start_run(run_name=f"flavor-{method}"):
            mlflow.set_tags({"method": method, "git_commit": commit.stdout.strip(), "data": "FlavorGraph 8d3472d"})
            mlflow.log_params({"k": K, "ingredients": n_ingredients, "queries": int(row.queries)})
            mlflow.log_metrics({"hit_at_5": float(row.hit_at_5), "mrr": float(row.mrr)})


def write_results(table: pd.DataFrame, n_ingredients: int):
    ours = table.loc["flavor (ours)"]
    baselines = table.drop("flavor (ours)")
    best = baselines.hit_at_5.idxmax()
    others = "; ".join(f"{m}: hit@5 {r.hit_at_5:.0%}, MRR {r.mrr:.2f}" for m, r in baselines.iterrows())
    row = (f"| C8 flavor embeddings v0 | Ingredients that can replace each other by flavor | "
           f"{int(ours.queries)} queries from 32 known culinary substitutes (`models/flavor/substitute_pairs.csv`), "
           f"ranked among {n_ingredients - 1} ingredients | {best} | hit@5 {baselines.loc[best].hit_at_5:.0%} | "
           f"hit@5 {ours.hit_at_5:.0%}, MRR {ours.mrr:.2f} | TF-IDF over FlavorDB compounds (FlavorGraph, "
           f"{n_ingredients} base ingredients; in the API, refined sugars/oils/starches answer flavor-neutral); "
           f"pairs written by Claude before any results, checked by Martí; {others} |")
    text = RESULTS.read_text(encoding="utf-8")
    kept = [line for line in text.splitlines() if not line.startswith("| C8 flavor")]
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + row + "\n", encoding="utf-8")


def main():
    con = storage.connect()
    space = load_from(storage.path("clean", "flavor_compounds.parquet"),
                      storage.path("clean", "flavor_categories.parquet"), con)
    pairs = pd.read_csv(PAIRS)
    table = score(space, pairs)
    print(table.round(3))
    print(per_pair(space, pairs).to_string(index=False))
    if "--no-log" not in sys.argv:
        log_mlflow(table, len(space.names))
        write_results(table, len(space.names))


if __name__ == "__main__":
    main()
