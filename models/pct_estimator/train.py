"""Train and evaluate the C2 ingredient % estimator (model-eval skill).

Inputs:  ${DATA_DIR}/clean/ingredients.parquet, ${DATA_DIR}/clean/off_spain.parquet
Outputs: models/pct_estimator/test_codes.txt                     held-out product barcodes (committed, IDs only)
         ${MODELS_DIR}/pct_estimator/artifacts/model.joblib      trained model + encoder (gitignored)
         MLflow run in ./mlruns (experiment "pct_estimator"), a row in docs/RESULTS.md

Headline metric: MAE (percentage points) of the declared top-level % on held-out products.
Secondary: share of predictions within 5 pp; MAE on commodity ingredients (what exposure depends on).
Baselines (non-ML, fair: they never see the product's declared %): position rule, ingredient-in-category lookup.
OFF's own estimate is reported for reference only: it is computed FROM the declared values (leaky).

Run from the repo root: python models/pct_estimator/train.py
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import joblib
import mlflow
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import storage  # noqa: E402
from features import (  # noqa: E402
    Encoder, add_commodity, is_test, labelled, load_rows, lookup_baseline, position_baseline,
)

SEED = 0
MODELS_DIR = os.getenv("MODELS_DIR", "./models").rstrip("/")
OUT = f"{MODELS_DIR}/pct_estimator/artifacts/model.joblib"
TEST_CODES = Path(__file__).resolve().parent / "test_codes.txt"
RESULTS = ROOT / "docs" / "RESULTS.md"


def scores(pred: np.ndarray, actual: pd.Series, commodity_mask: pd.Series) -> dict:
    err = np.abs(pred - actual.to_numpy())
    return {
        "mae_pp": float(err.mean()),
        "within_5pp": float((err <= 5).mean()),
        "mae_commodity_pp": float(err[commodity_mask.to_numpy()].mean()),
    }


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        return "unknown"


def main():
    np.random.seed(SEED)
    con = storage.connect()
    ing_path, prod_path = storage.path("clean", "ingredients.parquet"), storage.path("clean", "off_spain.parquet")
    rows = add_commodity(load_rows(con, ing_path, prod_path))
    rows["is_test"] = rows["code"].map(is_test)

    train, test = labelled(rows[~rows["is_test"]]), labelled(rows[rows["is_test"]])
    TEST_CODES.write_text("\n".join(sorted(test["code"].unique())) + "\n")
    dataset = hashlib.sha256(pd.util.hash_pandas_object(rows[["code", "position", "percent"]]).values.tobytes()).hexdigest()[:12]

    enc = Encoder().fit(train)
    model = HistGradientBoostingRegressor(
        loss="absolute_error", max_iter=500, learning_rate=0.08, max_leaf_nodes=63, min_samples_leaf=40,
        categorical_features=enc.categorical_mask(), early_stopping=True, validation_fraction=0.1,
        n_iter_no_change=30, random_state=SEED,
    )
    model.fit(enc.transform(train), train["percent"])

    actual, is_commodity = test["percent"], test["commodity"] != "none"
    results = {
        "model": scores(np.clip(model.predict(enc.transform(test)), 0, 100), actual, is_commodity),
        "position_rule": scores(position_baseline(train)(test), actual, is_commodity),
        "lookup_rule": scores(lookup_baseline(train)(test), actual, is_commodity),
    }
    # Reference only (leaky): OFF's estimate was computed from these declared values.
    off = con.sql(f"""SELECT code, position, percent_estimate::DOUBLE AS e FROM read_parquet('{ing_path}') WHERE depth = 0""").df()
    off_test = test.merge(off, on=["code", "position"], how="left")
    off_ref = scores(off_test["e"].fillna(0).to_numpy(), off_test["percent"], off_test["commodity"] != "none")

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"file:{ROOT / 'mlruns'}"))
    mlflow.set_experiment("pct_estimator")
    with mlflow.start_run(run_name="pct-estimator-hgb"):
        mlflow.set_tags({"component": "C2", "model": "HistGradientBoostingRegressor (absolute error)",
                         "git_commit": git_commit(), "dataset_version": dataset})
        mlflow.log_params({"seed": SEED, "n_train_rows": len(train), "n_test_rows": len(test),
                           "n_train_products": train["code"].nunique(), "n_test_products": test["code"].nunique(),
                           "n_iter": model.n_iter_, "features": ",".join(Encoder.CATEGORICAL + Encoder.NUMERIC)})
        for name, s in results.items():
            mlflow.log_metrics({f"{name}_{k}": v for k, v in s.items()})
        mlflow.log_metrics({f"off_estimate_leaky_{k}": v for k, v in off_ref.items()})

    storage.ensure_parent(OUT)
    joblib.dump({"model": model, "encoder": enc.to_dict(), "features": Encoder.CATEGORICAL + Encoder.NUMERIC}, OUT)

    print(f"train {len(train):,} rows / {train['code'].nunique():,} products · test {len(test):,} rows / "
          f"{test['code'].nunique():,} products · {model.n_iter_} trees")
    print(f"{'':16} {'MAE pp':>8} {'within 5pp':>11} {'MAE commodity':>14}")
    for name, s in {**results, "OFF (leaky ref)": off_ref}.items():
        print(f"{name:16} {s['mae_pp']:8.2f} {s['within_5pp']:11.0%} {s['mae_commodity_pp']:14.2f}")
    write_results(results, len(test), test["code"].nunique())
    print(json.dumps({"model_file": OUT}))


def write_results(results: dict, n_rows: int, n_products: int):
    base = min(("position_rule", "lookup_rule"), key=lambda k: results[k]["mae_pp"])
    m, b = results["model"], results[base]
    row = (f"| C2 % estimator v0 | % of the product a top-level ingredient represents | {n_rows:,} declared "
           f"ingredients in {n_products:,} held-out products (`models/pct_estimator/test_codes.txt`) | "
           f"{base.replace('_', ' ')} | MAE {b['mae_pp']:.2f} pp | MAE {m['mae_pp']:.2f} pp, {m['within_5pp']:.0%} within 5 pp | "
           f"gradient-boosted trees on position, ingredient, category, nutrition; never sees declared % or OFF's "
           f"estimate (OFF's estimate is computed from the declared values, so it is not a fair baseline) |")
    text = RESULTS.read_text(encoding="utf-8")
    kept = [line for line in text.splitlines() if not line.startswith("| C2 % estimator")]
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + row + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
