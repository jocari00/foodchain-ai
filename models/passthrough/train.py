"""Train and evaluate the price pass-through model (C5) for every commodity, following the model-eval skill.

Inputs:  ${DATA_DIR}/clean/hicp.parquet, ${DATA_DIR}/clean/commodity_prices.parquet,
         ${DATA_DIR}/clean/hicp_eu.parquet (optional: the same indices for all 27 EU countries)
Outputs: ${MODELS_DIR}/passthrough/artifacts/passthrough.json   coefficients per commodity (used by the API)
         ${MODELS_DIR}/passthrough/artifacts/backtest.parquet   monthly actual vs predicted (charts)
         MLflow runs in ./mlruns (experiment "passthrough")
         rows in docs/RESULTS.md

Evaluation (time split, never random):
- train 2015-01 → 2023-12, test 2024-01 → latest (includes the 2024 cocoa spike);
- the variant is chosen on a validation window inside train (fit ≤2021, validate Spain 2022–2023), never on test:
  Spain only (v0) or pooled over the 27 EU countries (v1: same regression, ~27× the observations), and the
  number of lags L (up to 24 months: chocolate makers hedge cocoa 6–18 months ahead);
  v1 rule fixed on 29 Oct 2026 before looking at its test scores; the `reliable` rule below is unchanged;
- headline metric: MAE of the monthly retail change (percentage points); secondary: direction accuracy;
- baselines: no change (0%), last month's change, and the same regression *without* commodity prices.

Run from the repo root: python models/passthrough/train.py
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import duckdb
import mlflow
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "data"))  # reuse data/storage.py (local or S3 paths)
sys.path.insert(0, str(Path(__file__).resolve().parent))

import storage  # noqa: E402
from model import (  # noqa: E402
    fit, impulse_response, long_run_elasticity, monthly_frame, predict_one_step, simulate,
)

MODELS_DIR = os.getenv("MODELS_DIR", "./models").rstrip("/")
OUT_DIR = f"{MODELS_DIR}/passthrough/artifacts"
RESULTS = ROOT / "docs" / "RESULTS.md"

TRAIN_END = pd.Timestamp("2023-12-01")
VAL_START = pd.Timestamp("2022-01-01")
LAG_CANDIDATES = [0, 1, 3, 6, 12, 18, 24]
VARIANTS = ["spain", "pooled"]
FOOD = "CP011"
SEED = 0
START = pd.Timestamp("2015-01-01")  # Spanish retail indices start 2014-12 → first change 2015-01


def load() -> tuple[dict[str, pd.Series], dict[str, pd.Series], pd.Series, pd.DataFrame | None]:
    con = storage.connect()
    hicp = con.sql(f"SELECT * FROM '{storage.path('clean', 'hicp.parquet')}' WHERE geo = 'ES'").df()
    prices = con.sql(
        f"SELECT * FROM '{storage.path('clean', 'commodity_prices.parquet')}' WHERE is_main"
    ).df()
    retail = {c: g.set_index("date")["index"] for c, g in hicp.dropna(subset=["commodity"]).groupby("commodity")}
    commodity = {c: g.set_index("date")["price_eur"] for c, g in prices.groupby("commodity")}
    food = hicp[hicp["coicop"] == FOOD].set_index("date")["index"]
    try:  # optional: without it, only the Spain-only variant is trained
        eu = con.sql(f"SELECT * FROM '{storage.path('clean', 'hicp_eu.parquet')}'").df()
    except duckdb.IOException:
        eu = None
    return retail, commodity, food, eu


def country_frames(eu: pd.DataFrame | None, commodity: str, prices: pd.Series) -> list[pd.DataFrame]:
    """One monthly frame per EU country (its own retail and food index, the same world price), for pooling."""
    if eu is None or commodity not in set(eu["commodity"].dropna()):
        return []
    frames = []
    for geo, g in eu.groupby("geo"):
        retail = g[g["commodity"] == commodity].set_index("date")["index"]
        food = g[g["coicop"] == FOOD].set_index("date")["index"]
        df = monthly_frame(retail, prices, food)
        frames.append(df[df.index >= START])
    return frames


def mae_pp(pred: pd.Series, actual: pd.Series) -> float:
    """Mean absolute error in percentage points of monthly change (Δlog × 100)."""
    return float((pred - actual).abs().mean() * 100)


def direction_accuracy(pred: pd.Series, actual: pd.Series) -> float:
    keep = actual != 0
    return float((np.sign(pred[keep]) == np.sign(actual[keep])).mean())


def training_data(variant: str, df: pd.DataFrame, frames: list[pd.DataFrame], end: pd.Timestamp, inclusive: bool):
    keep = (lambda d: d[d.index <= end]) if inclusive else (lambda d: d[d.index < end])
    return [keep(f) for f in frames] if variant == "pooled" else keep(df)


def choose(df: pd.DataFrame, frames: list[pd.DataFrame], commodity: str) -> tuple[tuple[str, int], dict]:
    """(variant, L) with the lowest Spain validation MAE (fit on data before VAL_START, validate up to TRAIN_END)."""
    scores = {}
    val = df[(df.index >= VAL_START) & (df.index <= TRAIN_END)]
    for variant in VARIANTS if frames else ["spain"]:
        for lags in LAG_CANDIDATES:
            m = fit(training_data(variant, df, frames, VAL_START, inclusive=False), lags, commodity)
            pred = predict_one_step(m, df).reindex(val.index)
            scores[(variant, lags)] = mae_pp(pred, val["retail"])
    return min(scores, key=scores.get), scores


def fingerprint(*paths: str) -> str:
    """Short dataset version: hash of the input tables' contents."""
    h = hashlib.sha256()
    con = storage.connect()
    for p in paths:
        h.update(str(con.sql(f"SELECT count(*), bit_xor(hash(t)) FROM '{p}' t").fetchone()).encode())
    return h.hexdigest()[:12]


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        return "unknown"


def main():
    np.random.seed(SEED)  # nothing random here (OLS), but keep the rule
    retail, commodity_prices, food, eu = load()
    dataset = fingerprint(storage.path("clean", "hicp.parquet"), storage.path("clean", "commodity_prices.parquet"))

    # Plain-file store in ./mlruns (plan: synced to S3). MLflow 3 keeps it in maintenance mode behind an opt-in;
    # a database store would need the full mlflow package, too heavy for this project.
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"file:{ROOT / 'mlruns'}"))
    mlflow.set_experiment("passthrough")

    models, rows, backtests = {}, [], []
    for commodity in sorted(retail):
        df = monthly_frame(retail[commodity], commodity_prices[commodity], food)
        df = df[df.index >= START]
        frames = country_frames(eu, commodity, commodity_prices[commodity])
        (variant, lags), val_scores = choose(df, frames, commodity)
        train = df[df.index <= TRAIN_END]
        test = df[df.index > TRAIN_END].dropna(subset=["retail"])

        model = fit(training_data(variant, df, frames, TRAIN_END, inclusive=True), lags, commodity)
        no_commodity = fit(train, lags, commodity, use_commodity=False)
        actual = test["retail"]
        preds = {
            "model": predict_one_step(model, df).reindex(actual.index),
            "no_change": pd.Series(0.0, index=actual.index),
            "last_change": df["retail"].shift(1).reindex(actual.index),
            "no_commodity": predict_one_step(no_commodity, df).reindex(actual.index),
        }
        mae = {k: mae_pp(v, actual) for k, v in preds.items()}
        direction = direction_accuracy(preds["model"], actual)

        # Dynamic backtest: from Dec 2023, given only commodity prices (and food), cumulative shelf-price change.
        sim = simulate(model, df, TRAIN_END)
        actual_cum = np.exp(actual.cumsum())
        cum_end = actual.index.max()
        irf = impulse_response(model, 40, horizon=12)
        best_baseline = min(("no_change", "last_change", "no_commodity"), key=mae.get)
        # Only used for scenarios if it beats every baseline on held-out data AND says "price up → shelf up".
        reliable = bool(mae["model"] < mae[best_baseline] and long_run_elasticity(model) > 0)

        with mlflow.start_run(run_name=f"passthrough-{commodity}"):
            mlflow.set_tags({"commodity": commodity, "git_commit": git_commit(), "dataset_version": dataset,
                             "component": "C5", "model": "distributed-lag OLS"})
            mlflow.log_params({"lags": lags, "variant": variant, "countries": len(frames) if variant == "pooled" else 1, "train_end": str(TRAIN_END.date()), "val_start": str(VAL_START.date()),
                               "n_train": len(train.dropna()), "n_test": len(actual), "seed": SEED})
            mlflow.log_metrics({
                "mae_pp": mae["model"], "baseline_no_change_mae_pp": mae["no_change"],
                "baseline_last_change_mae_pp": mae["last_change"], "baseline_no_commodity_mae_pp": mae["no_commodity"],
                "direction_accuracy": direction, "long_run_elasticity": long_run_elasticity(model),
                "impact_12m_of_40pct_shock": irf[-1], "reliable": float(reliable),
                **{f"val_mae_pp_{v}_lag{k}": s for (v, k), s in val_scores.items()},
            })

        models[commodity] = model.to_dict() | {
            "reliable": reliable, "best_baseline": best_baseline, "best_baseline_mae_pp": mae[best_baseline],
            "long_run_elasticity": long_run_elasticity(model), "test_mae_pp": mae["model"],
            "train_end": str(TRAIN_END.date()), "dataset_version": dataset, "variant": variant,
        }
        rows.append((commodity, variant, lags, mae, best_baseline, direction, sim, actual_cum, cum_end, irf, len(actual), reliable))
        backtests.append(pd.DataFrame({
            "date": actual.index, "commodity": commodity, "actual_change": actual.values,
            "predicted_change": preds["model"].values,
            "actual_index": actual_cum.values, "simulated_index": sim.reindex(actual.index).values,
        }))

    storage.ensure_parent(f"{OUT_DIR}/passthrough.json")
    Path(f"{OUT_DIR}/passthrough.json").write_text(json.dumps(models, indent=2))
    storage.write_parquet(pd.concat(backtests, ignore_index=True), f"{OUT_DIR}/backtest.parquet")

    print(f"{'commodity':14} {'data':6} L  MAE(model)  no_change  last_change  no_commodity  dir_acc  sim/actual cum  12m impact of +40%")
    for commodity, variant, lags, mae, best, direction, sim, actual_cum, end, irf, n, reliable in rows:
        print(f"{commodity:14} {variant[:6]:6} {lags:<2} {mae['model']:9.3f}  {mae['no_change']:9.3f}  {mae['last_change']:11.3f}  "
              f"{mae['no_commodity']:12.3f}  {direction:7.0%}  {(sim[end]-1)*100:+6.1f}% / {(actual_cum[end]-1)*100:+6.1f}%"
              f"  {irf[-1]:+.1f}%")

    write_results(rows)


def write_results(rows):
    """Replace the C5 rows in docs/RESULTS.md (one row per commodity)."""
    header = (
        "# Results\n\nOne row per final model (model-eval skill). Scores on held-out data only.\n\n"
        "| Model | Task | Test set | Baseline | Baseline score | Our score | Notes |\n"
        "|---|---|---|---|---|---|---|\n"
    )
    text = RESULTS.read_text(encoding="utf-8") if RESULTS.exists() else header
    kept = [line for line in text.splitlines() if not line.startswith("| C5 pass-through")]
    new = []
    for commodity, variant, lags, mae, best, direction, sim, actual_cum, end, irf, n, reliable in rows:
        data = "pooled over 27 EU countries" if variant == "pooled" else "Spain only"
        new.append(
            f"| C5 pass-through ({commodity}) v1 | Monthly % change of the Spanish retail index | "
            f"2024-01 → {end:%Y-%m} ({n} months) | {best.replace('_', ' ')} | MAE {mae[best]:.2f} pp | "
            f"MAE {mae['model']:.2f} pp, direction {direction:.0%} | distributed-lag OLS ({data}), L={lags}; "
            f"12-month impact of +40%: {irf[-1]:+.1f}%; dynamic backtest {(sim[end]-1)*100:+.0f}% vs actual "
            f"{(actual_cum[end]-1)*100:+.0f}%; {'**used in scenarios**' if reliable else '**not reliable: not used in scenarios**'} |"
        )
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + "\n".join(new) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
