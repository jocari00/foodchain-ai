"""Score the substitute finder from the hand-checked sheet (model-eval skill).

Inputs:  data/labels/substitutes_check.csv (filled in by a person: sensible = 1/0)
         models/substitutes/check_key.csv  (which method proposed which candidate)
Metric:  precision@5 = share of a method's top-5 candidates judged sensible, averaged over products.
         Secondary: average exposure drop (points) of the candidates, and coverage (products with ≥1 candidate).
Outputs: an MLflow run per method (experiment "substitutes") and the rows in docs/RESULTS.md.

Run from the repo root: python models/substitutes/evaluate.py
"""

import os
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
SHEET = ROOT / "data" / "labels" / "substitutes_check.csv"
KEY = Path(__file__).resolve().parent / "check_key.csv"
RESULTS = ROOT / "docs" / "RESULTS.md"
CHECKED_BY = "Claude Opus 5.5, not by people"  # who filled `sensible` (29 Oct); change if people recheck it
NAMES = {"ours": "ours", "closest_nutrition": "same category, closest nutrition",
         "random": "same category, random product"}


def score(sheet: pd.DataFrame, key: pd.DataFrame) -> pd.DataFrame:
    labels = sheet[["product_code", "commodity", "candidate_code", "sensible"]]
    merged = key.merge(labels, on=["product_code", "commodity", "candidate_code"], how="left")
    per_product = merged.groupby(["method", "product_code", "commodity"]).agg(
        precision=("sensible", "mean"), drop=("exposure_drop_pp", "mean")).reset_index()
    products = sheet[["product_code", "commodity"]].drop_duplicates()
    rows = []
    for method in NAMES:
        m = per_product[per_product.method == method]
        rows.append({"method": method, "precision_at_5": m.precision.mean(), "exposure_drop_pp": m["drop"].mean(),
                     "coverage": len(m) / len(products), "products": len(products)})
    return pd.DataFrame(rows).set_index("method")


def main():
    sheet = pd.read_csv(SHEET)
    missing = sheet["sensible"].isna().sum()
    if missing:
        sys.exit(f"{missing} rows of {SHEET} have no `sensible` label yet (1 or 0): finish the check first.")
    if not set(sheet["sensible"].unique()) <= {0, 1}:
        sys.exit("`sensible` must be 1 or 0")
    table = score(sheet, pd.read_csv(KEY))
    print(table.round(3))
    log_mlflow(table)
    write_results(table)


def log_mlflow(table: pd.DataFrame):
    import mlflow

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"file:{ROOT / 'mlruns'}"))
    mlflow.set_experiment("substitutes")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT)
    for method, row in table.iterrows():
        with mlflow.start_run(run_name=f"substitutes-{method}"):
            mlflow.set_tags({"method": method, "git_commit": commit.stdout.strip()})
            mlflow.log_metrics({k: float(row[k]) for k in ("precision_at_5", "exposure_drop_pp", "coverage")})


def write_results(table: pd.DataFrame):
    ours = table.loc["ours"]
    baselines = table.drop("ours")
    best = baselines.precision_at_5.idxmax()
    others = "; ".join(f"{NAMES[m]}: P@5 {r.precision_at_5:.0%}, exposure −{r.exposure_drop_pp:.1f} pts"
                       for m, r in baselines.iterrows())
    row = (
        f"| Substitute finder v0 | Less-exposed alternatives to a product | {int(ours.products)} products "
        f"× top 5 checked by {CHECKED_BY} (`data/labels/substitutes_check.csv`) | {NAMES[best]} | "
        f"P@5 {baselines.loc[best].precision_at_5:.0%} | P@5 {ours.precision_at_5:.0%}, exposure "
        f"−{ours.exposure_drop_pp:.1f} pts, coverage {ours.coverage:.0%} | blind check; {others} |"
    )
    text = RESULTS.read_text(encoding="utf-8")
    kept = [line for line in text.splitlines() if not line.startswith("| Substitute finder")]
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + row + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
