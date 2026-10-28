"""Train and evaluate the C4 supply-shock detector (model-eval skill): cocoa, Côte d'Ivoire + Ghana.

Inputs:  ${DATA_DIR}/clean/harvests.parquet, enso.parquet, climate.parquet   (data/climate.py)
Outputs: ${MODELS_DIR}/shock_detector/artifacts/model.json   coefficients + latest risk (gitignored)
         MLflow run (experiment "shock_detector"), a row in docs/RESULTS.md

Evaluation: rolling origin, for each year from FIRST_TEST_YEAR, train only on earlier years and predict that
year (time-respecting, never random). Headline metric: AUC over all out-of-sample predictions.
Secondary: Brier score. Baselines: climatology (base rate), El Niño rule (ONI), persistence (last year's harvest).

Run from the repo root: python models/shock_detector/train.py
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import mlflow
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import storage  # noqa: E402
from shock_features import FEATURES, build_rows, rolling_origin, split_labelled  # noqa: E402

SEED = 0
FIRST_TEST_YEAR = 2000
MODELS_DIR = os.getenv("MODELS_DIR", "./models").rstrip("/")
OUT = f"{MODELS_DIR}/shock_detector/artifacts/model.json"
RESULTS = ROOT / "docs" / "RESULTS.md"


def new_model():
    # Strong regularisation (C=0.3): ~80 rows and few positives, so keep coefficients small.
    return make_pipeline(StandardScaler(), LogisticRegression(C=0.3, class_weight="balanced", random_state=SEED))


def evaluate(rows: pd.DataFrame) -> pd.DataFrame:
    """Out-of-sample predictions, one per test row, for the model and the three baselines."""
    out = []
    for train, test in rolling_origin(rows, FIRST_TEST_YEAR):
        base_rate = train["bad_harvest"].mean()
        if train["bad_harvest"].nunique() == 2:
            model = new_model().fit(train[FEATURES], train["bad_harvest"])
            p_model = model.predict_proba(test[FEATURES])[:, 1]
        else:
            p_model = np.full(len(test), base_rate)
        out.append(test[["country", "year", "bad_harvest"]].assign(
            model=p_model,
            climatology=base_rate,
            el_nino_rule=test["oni_late_prev"].to_numpy(),        # higher ONI -> more risk
            persistence=-test["prev_anomaly"].to_numpy(),         # last year down -> more risk
        ))
    return pd.concat(out, ignore_index=True)


def auc(y, score) -> float:
    return float(roc_auc_score(y, score)) if len(set(y)) == 2 else float("nan")


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        return "unknown"


def main():
    np.random.seed(SEED)
    con = storage.connect()
    load = lambda name: con.sql(f"SELECT * FROM '{storage.path('clean', name)}'").df()  # noqa: E731
    rows, future = split_labelled(build_rows(load("harvests.parquet"), load("enso.parquet"), load("climate.parquet")))
    preds = evaluate(rows)
    y = preds["bad_harvest"].astype(int)
    scores = {name: auc(y, preds[name]) for name in ["model", "climatology", "el_nino_rule", "persistence"]}
    brier = {name: float(brier_score_loss(y, preds[name])) for name in ["model", "climatology"]}

    # Final model on every known year -> forecast for the next harvest year (outcome not yet published).
    final = new_model().fit(rows[FEATURES], rows["bad_harvest"])
    coefs = dict(zip(FEATURES, final.named_steps["logisticregression"].coef_[0].round(3).tolist()))
    forecast = {f"{r.country} {r.year}": round(float(p), 3)
                for r, p in zip(future.itertuples(), final.predict_proba(future[FEATURES])[:, 1])} if len(future) else {}
    dataset = hashlib.sha256(pd.util.hash_pandas_object(rows).values.tobytes()).hexdigest()[:12]

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"file:{ROOT / 'mlruns'}"))
    mlflow.set_experiment("shock_detector")
    with mlflow.start_run(run_name="shock-detector-logreg"):
        mlflow.set_tags({"component": "C4", "model": "logistic regression (standardised, C=0.3, balanced)",
                         "git_commit": git_commit(), "dataset_version": dataset})
        mlflow.log_params({"seed": SEED, "first_test_year": FIRST_TEST_YEAR, "features": ",".join(FEATURES),
                           "n_rows": len(rows), "n_bad": int(rows["bad_harvest"].sum()),
                           "n_test": len(preds), "n_test_bad": int(y.sum())})
        mlflow.log_metrics({f"auc_{k}": v for k, v in scores.items()} | {f"brier_{k}": v for k, v in brier.items()})

    storage.ensure_parent(OUT)
    Path(OUT).write_text(json.dumps({"features": FEATURES, "coefficients_standardised": coefs,
                                     "forecast_bad_harvest_probability": forecast,
                                     "auc": scores, "brier": brier}, indent=2))

    print(f"{len(rows)} country-years ({int(rows['bad_harvest'].sum())} bad) · out-of-sample {len(preds)} "
          f"({int(y.sum())} bad), years {FIRST_TEST_YEAR}-{int(preds['year'].max())}")
    for k, v in scores.items():
        print(f"  AUC {k:13} {v:.3f}")
    print(f"  Brier model {brier['model']:.3f} vs climatology {brier['climatology']:.3f}")
    print("  coefficients (standardised):", coefs)
    print("  forecast (P bad harvest), outcome not yet published:", forecast or "no year with all features known")
    write_results(scores, len(preds), int(y.sum()), int(preds["year"].max()))


def write_results(scores: dict, n: int, n_bad: int, last_year: int):
    best = max(("climatology", "el_nino_rule", "persistence"), key=lambda k: scores[k])
    row = (f"| C4 shock detector v0 | Bad cocoa harvest next year (CIV, GHA) | rolling origin {FIRST_TEST_YEAR}–{last_year}: "
           f"{n} country-years, {n_bad} bad | {best.replace('_', ' ')} | AUC {scores[best]:.2f} | AUC {scores['model']:.2f} | "
           f"logistic regression on El Niño, rainfall, temperature, last harvest; tiny sample (few bad years, clustered): "
           f"treat as indicative |")
    text = RESULTS.read_text(encoding="utf-8")
    kept = [line for line in text.splitlines() if not line.startswith("| C4 shock detector")]
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + row + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
