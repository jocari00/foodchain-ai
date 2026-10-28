"""Ingredient → commodity linker (C1) v0: train, then evaluate against the baselines (model-eval skill).

Model v0: frozen multilingual sentence embeddings (paraphrase-multilingual-MiniLM-L12-v2: Spanish, Catalan,
English, French...) + logistic regression, trained on the LLM labels (models/linker/llm_label.py).
Fine-tuning the embedding model itself is the natural v1.

Evaluation on the hand-labelled test set data/labels/linker_test.csv (issue #6), never used for training:
- baseline 1: keyword rules from commodities.yaml (data/commodity_rules.py), on the text only (same input as
  the model) and on text + OFF id (what data/exposure.py uses today);
- baseline 2: the LLM that produced the training labels, on the same test texts;
- headline metric: macro F1 over the six classes (five commodities + none); secondary: per-commodity
  precision / recall.
Until the test set is labelled, the script reports a 20% validation split of the LLM labels instead (that
measures agreement with the LLM, not correctness: it is not the headline).

Outputs: ${MODELS_DIR}/linker/ (classifier.joblib + README.md), MLflow runs (experiment "linker"),
         C1 rows in docs/RESULTS.md (only with the human test set).

Run from the repo root: python models/linker/train.py
"""

import os
import subprocess
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, f1_score
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "data"))

import commodity_rules  # noqa: E402
import storage  # noqa: E402

ENCODER = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
CLASSES = ["cocoa", "coffee", "sugar", "wheat", "sunflower_oil", "none"]
TEST_SHEET = ROOT / "data" / "labels" / "linker_test.csv"
RESULTS = ROOT / "docs" / "RESULTS.md"
MODELS_DIR = os.getenv("MODELS_DIR", "./models").rstrip("/")
OUT_DIR = Path(MODELS_DIR) / "linker"
SEED = 8


def encoder():
    from sentence_transformers import SentenceTransformer  # heavy import: only when training

    return SentenceTransformer(ENCODER, device="cpu")


def embed(model, texts: list[str]) -> np.ndarray:
    return model.encode(texts, batch_size=128, normalize_embeddings=True, show_progress_bar=False)


def keyword(texts, ids=None) -> list[str]:
    ids = ids if ids is not None else [None] * len(texts)
    return [commodity_rules.link(t, i) or "none" for t, i in zip(texts, ids)]


def macro_f1(y_true, y_pred) -> float:
    return f1_score(y_true, y_pred, labels=CLASSES, average="macro", zero_division=0)


def human_test_set() -> pd.DataFrame | None:
    """The hand-labelled test rows, with the OFF id for the keyword baseline; None until labelled."""
    if not TEST_SHEET.exists():
        return None
    sheet = pd.read_csv(TEST_SHEET)
    sheet = sheet.dropna(subset=["commodity"]).assign(commodity=lambda d: d.commodity.str.strip())
    if len(sheet) < 250:
        return None
    unique = storage.path("clean", "unique_ingredients.parquet")
    ids = storage.connect().sql(f"SELECT text, top_ingredient_id FROM '{unique}'").df()
    return sheet.merge(ids, on="text", how="left")


def main():
    train_path = storage.path("features", "linker_train.parquet")
    train = storage.connect().sql(f"SELECT text, commodity FROM '{train_path}'").df()
    model = encoder()
    test = human_test_set()

    if test is None:
        print("Human test set not labelled yet (#6): reporting a validation split of the LLM labels instead.\n")
        fit_df, val = train_test_split(train, test_size=0.2, random_state=SEED, stratify=train.commodity)
    else:
        fit_df, val = train, None

    clf = LogisticRegression(max_iter=2000, class_weight="balanced", C=4.0)
    clf.fit(embed(model, fit_df.text.tolist()), fit_df.commodity)

    if test is None:
        pred = clf.predict(embed(model, val.text.tolist()))
        scores = {"model": macro_f1(val.commodity, pred), "keyword_text": macro_f1(val.commodity, keyword(val.text))}
        print(f"Validation (agreement with LLM labels, n={len(val)}): " +
              ", ".join(f"{k} macro F1 {v:.3f}" for k, v in scores.items()))
        print(classification_report(val.commodity, pred, labels=CLASSES, zero_division=0))
        log_mlflow("validation_llm_labels", scores, len(fit_df))
    else:
        y = test.commodity
        predictions = {
            "model": clf.predict(embed(model, test.text.tolist())),
            "keyword_text": keyword(test.text),
            "keyword_text_id": keyword(test.text, test.top_ingredient_id),
        }
        llm_path = storage.path("features", "linker_test_llm.parquet")
        try:
            llm = storage.connect().sql(f"SELECT text, commodity AS llm FROM '{llm_path}'").df()
            predictions["llm"] = test.merge(llm, on="text", how="left").llm.fillna("none")
        except Exception:
            print("No LLM labels for the test texts (run llm_label.py): LLM baseline skipped.")
        scores = {name: macro_f1(y, p) for name, p in predictions.items()}
        for name, p in predictions.items():
            print(f"\n== {name}: macro F1 {scores[name]:.3f}")
            print(classification_report(y, p, labels=CLASSES, zero_division=0))
        log_mlflow("human_test_set", scores, len(fit_df))
        write_results(scores, len(test), len(fit_df))
        # Final model: refit on all LLM labels (it already was: fit_df = train).

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump({"encoder": ENCODER, "classifier": clf, "classes": list(clf.classes_)}, OUT_DIR / "classifier.joblib")
    print(f"Saved {OUT_DIR / 'classifier.joblib'}")


def log_mlflow(test_set: str, scores: dict, n_train: int):
    import mlflow

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"file:{ROOT / 'mlruns'}"))
    mlflow.set_experiment("linker")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT)
    with mlflow.start_run(run_name=f"linker-v0-{test_set}"):
        mlflow.set_tags({"test_set": test_set, "git_commit": commit.stdout.strip()})
        mlflow.log_params({"encoder": ENCODER, "classifier": "logistic regression (balanced, C=4)",
                           "n_train": n_train, "seed": SEED})
        mlflow.log_metrics({f"macro_f1_{k}": v for k, v in scores.items()})


def write_results(scores: dict, n_test: int, n_train: int):
    baselines = {k: v for k, v in scores.items() if k != "model"}
    best = max(baselines, key=baselines.get)
    names = {"keyword_text": "keyword rules (text)", "keyword_text_id": "keyword rules (text + OFF id)",
             "llm": "LLM labeller"}
    others = "; ".join(f"{names[k]} {v:.3f}" for k, v in baselines.items())
    row = (f"| C1 linker v0 | Ingredient text → commodity (6 classes) | {n_test} hand-labelled ingredients "
           f"(`data/labels/linker_test.csv`) | {names[best]} | macro F1 {baselines[best]:.3f} | "
           f"macro F1 {scores['model']:.3f} | MiniLM multilingual embeddings + logistic regression, "
           f"{n_train} LLM-labelled training texts; baselines: {others} |")
    text = RESULTS.read_text(encoding="utf-8")
    kept = [line for line in text.splitlines() if not line.startswith("| C1 linker")]
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + row + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
