"""Ingredient function classifier (C6) v0: multi-label, rules baseline vs embeddings + logistic regression (model-eval skill).

Task:     ingredient text -> its functions (sweetener, fat, emulsifier ... 15 labels, data/taxonomy/functions.yaml).
Metric:   macro F1 over the 15 labels (micro F1 as a second number).
Data:     the ONLY labelled data is the 300 ingredients of data/labels/functions_test.csv (issue #11). So v0 is judged
          by 5-fold cross-validation over those 300 (every ingredient is predicted by a model that never saw it),
          NOT on a separate untouched test set; a larger LLM-labelled training set is the v1 step. With 300 rows
          the rare labels have ~10 examples: read the per-label table, not only the headline.
Baselines: (1) always the most common label; (2) keyword rules + E-number ranges from the YAML (models/functions/rules.py).
Model:    frozen multilingual MiniLM embeddings (same encoder as the linker C1) + one-vs-rest logistic regression;
          hybrid = rules OR classifier with p >= THRESHOLD (fixed, not tuned on the folds).

Outputs: ${MODELS_DIR}/functions/ (classifier.joblib trained on all 300 + metrics.json), MLflow run (experiment
         "functions"), the C6 row of docs/RESULTS.md.

Run from the repo root: python models/functions/train.py
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from models.functions import rules  # noqa: E402

SHEET = ROOT / "data" / "labels" / "functions_test.csv"
RESULTS = ROOT / "docs" / "RESULTS.md"
MODELS_DIR = os.getenv("MODELS_DIR", "./models").rstrip("/")
OUT_DIR = Path(MODELS_DIR) / "functions"
ENCODER = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
LABELLED_BY = "Claude Opus 5.5, not by people"  # who labelled the sheet (29 Oct); change if people relabel it
SEED = 8
FOLDS = 5
C = 10
THRESHOLD = 0.5


def load_sheet(path: Path = SHEET) -> pd.DataFrame:
    sheet = pd.read_csv(path).dropna(subset=["functions"])
    sheet = sheet.assign(labels=sheet.functions.astype(str).map(lambda s: sorted({x.strip() for x in s.split("|") if x.strip()})))
    unknown = {x for ls in sheet.labels for x in ls} - set(rules.labels())
    if unknown:
        raise SystemExit(f"Labels not in functions.yaml: {sorted(unknown)}")
    return sheet.reset_index(drop=True)


def to_matrix(label_sets, labels: list[str]) -> np.ndarray:
    index = {label: i for i, label in enumerate(labels)}
    y = np.zeros((len(label_sets), len(labels)), dtype=int)
    for row, label_set in enumerate(label_sets):
        for label in label_set:
            y[row, index[label]] = 1
    return y


def scores(y_true: np.ndarray, y_pred: np.ndarray, labels: list[str]) -> dict:
    from sklearn.metrics import f1_score

    per_label = f1_score(y_true, y_pred, average=None, zero_division=0)
    return {"macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
            "micro_f1": float(f1_score(y_true, y_pred, average="micro", zero_division=0)),
            "per_label": {label: float(f) for label, f in zip(labels, per_label)}}


def fit_classifier(X: np.ndarray, y: np.ndarray):
    """One logistic regression per label; a label absent from the training rows is predicted with probability 0."""
    from sklearn.linear_model import LogisticRegression

    models = []
    for j in range(y.shape[1]):
        if y[:, j].sum() == 0:
            models.append(None)
            continue
        models.append(LogisticRegression(max_iter=3000, C=C, class_weight="balanced").fit(X, y[:, j]))
    return models


def predict_proba(models, X: np.ndarray) -> np.ndarray:
    return np.column_stack([np.zeros(len(X)) if m is None else m.predict_proba(X)[:, 1] for m in models])


def hybrid(rule_matrix: np.ndarray, proba: np.ndarray, labels: list[str]) -> np.ndarray:
    """Rules OR confident classifier. The rules' fallback "other" (nothing matched) is not an opinion, so it is
    not added: the same choice as models/functions/classify.py, which is what the API serves."""
    recognised = rule_matrix.copy()
    nothing_matched = (rule_matrix.sum(axis=1) == 1) & (rule_matrix[:, labels.index(rules.FALLBACK)] == 1)
    recognised[nothing_matched, labels.index(rules.FALLBACK)] = 0
    return np.maximum(recognised, (proba >= THRESHOLD).astype(int))


def cross_validate(texts: list[str], embeddings: np.ndarray, y: np.ndarray, labels: list[str], seed: int = SEED, folds: int = FOLDS) -> dict:
    from sklearn.model_selection import KFold

    rule_matrix = to_matrix([rules.predict(t) for t in texts], labels)
    most_common = np.zeros_like(y)
    most_common[:, int(y.sum(axis=0).argmax())] = 1
    proba = np.zeros(y.shape, dtype=float)
    for train, test in KFold(folds, shuffle=True, random_state=seed).split(embeddings):
        proba[test] = predict_proba(fit_classifier(embeddings[train], y[train]), embeddings[test])
    predictions = {"most_common_label": most_common, "keyword_rules": rule_matrix,
                   "classifier": (proba >= THRESHOLD).astype(int), "hybrid": hybrid(rule_matrix, proba, labels)}
    return {name: scores(y, pred, labels) for name, pred in predictions.items()}


def embed(texts: list[str]) -> np.ndarray:
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(ENCODER, device="cpu")
    return model.encode(texts, batch_size=64, normalize_embeddings=True, show_progress_bar=False)


def main():
    sheet = load_sheet()
    if len(sheet) < 250:
        raise SystemExit(f"Only {len(sheet)} labelled rows in {SHEET}: label the sheet first (issue #11).")
    labels = rules.labels()
    texts = sheet.text.tolist()
    y = to_matrix(sheet.labels, labels)
    embeddings = embed(texts)
    results = cross_validate(texts, embeddings, y, labels)
    for name, s in results.items():
        print(f"{name}: macro F1 {s['macro_f1']:.3f}, micro F1 {s['micro_f1']:.3f}")
    print("\nper-label F1 (hybrid): " + ", ".join(f"{k} {v:.2f} (n={int(y[:, i].sum())})"
                                                   for i, (k, v) in enumerate(results["hybrid"]["per_label"].items())))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    final = fit_classifier(embeddings, y)  # the shipped model sees all 300 labelled rows
    joblib.dump({"encoder": ENCODER, "labels": labels, "models": final, "threshold": THRESHOLD}, OUT_DIR / "classifier.joblib")
    (OUT_DIR / "metrics.json").write_text(json.dumps({"cross_validation": results, "n": len(sheet), "folds": FOLDS,
                                                      "label_counts": dict(zip(labels, map(int, y.sum(axis=0))))}, indent=2), encoding="utf-8")
    print(f"Saved {OUT_DIR / 'classifier.joblib'}")
    log_mlflow(results, len(sheet))
    write_results(results, len(sheet))


def log_mlflow(results: dict, n: int):
    import mlflow

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"file:{ROOT / 'mlruns'}"))
    mlflow.set_experiment("functions")
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout
    except OSError:
        commit = ""
    with mlflow.start_run(run_name="functions-v0-cv"):
        mlflow.set_tags({"test_set": "5-fold CV on the 300 labelled rows", "git_commit": commit.strip()})
        mlflow.log_params({"encoder": ENCODER, "classifier": f"one-vs-rest logistic regression (C={C}, balanced)",
                           "threshold": THRESHOLD, "folds": FOLDS, "n": n, "seed": SEED})
        mlflow.log_metrics({f"{k}_{m}": v[m] for k, v in results.items() for m in ("macro_f1", "micro_f1")})


def write_results(results: dict, n: int):
    if not RESULTS.exists():
        print(f"{RESULTS} not found: C6 row not written.")
        return
    baselines = {k: v for k, v in results.items() if k in ("most_common_label", "keyword_rules")}
    best = max(baselines, key=lambda k: baselines[k]["macro_f1"])
    names = {"most_common_label": "most common label", "keyword_rules": "keyword rules + E-number ranges"}
    others = "; ".join(f"{names[k]} {v['macro_f1']:.3f}" for k, v in baselines.items())
    row = (f"| C6 function classifier v0 | Ingredient text → functions (multi-label, 15 labels) | "
           f"5-fold cross-validation over {n} ingredients labelled by {LABELLED_BY} (`data/labels/functions_test.csv`); "
           f"not a separate test set | {names[best]} | macro F1 {baselines[best]['macro_f1']:.3f} | "
           f"macro F1 {results['hybrid']['macro_f1']:.3f} (classifier alone {results['classifier']['macro_f1']:.3f}) | "
           f"hybrid: keyword rules OR MiniLM embeddings + logistic regression (p≥{THRESHOLD}); baselines: {others}; "
           f"~10 examples for the rare labels, so a larger LLM-labelled training set is the next step |")
    kept = [line for line in RESULTS.read_text(encoding="utf-8").splitlines() if not line.startswith("| C6 ")]
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + row + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
