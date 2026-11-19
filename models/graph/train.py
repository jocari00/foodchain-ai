"""C3 knowledge graph + GNN v0: train, evaluate against the baselines, save (model-eval skill).

Task: link prediction for missing ingredient → commodity links (PLAN.md). Graph and model: models/graph/gnn.py.
Deviation from PLAN.md: GraphSAGE is written in plain torch instead of PyTorch Geometric (~40 lines, no extra
dependency for SageMaker / Lambda images; approved on board #60).

Labels the graph learns from: the keyword rules (data/commodity_rules.py) on every ingredient text that is NOT in
the test set. Test set: the 300 labelled ingredients of data/labels/linker_test.csv (same as C1), whose labels and
commodity edges are never in the graph. Validation (epoch and threshold choice): 10% of the training ingredients,
scored against their keyword labels.

Headline metric: AUC over all (test ingredient, commodity) pairs. Secondary: macro F1 over six classes (5
commodities + none, the C1 metric), predicting the best commodity when its probability passes a threshold chosen
on validation.
Baselines (all on the same 300 texts):
- embedding similarity (the PLAN.md baseline): cosine between the ingredient's MiniLM embedding and the mean
  embedding of the commodity's name and include examples (data/taxonomy/commodities.yaml);
- no graph: the same model and training with every edge removed (does the graph add anything over the text?);
- keyword rules (text + OFF id), and the C1 linker if ${MODELS_DIR}/linker/classifier.joblib exists: context.

Inputs:  ${DATA_DIR}/clean/ingredients.parquet
Outputs: ${MODELS_DIR}/graph/ (model.pt + README.md), ${DATA_DIR}/features/ingredient_commodity_gnn.parquet
         (link probabilities for every ingredient), MLflow runs (experiment "graph"), the C3 row in docs/RESULTS.md.

Run from the repo root: python models/graph/train.py [--min-products 3] [--epochs 150]
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sklearn.metrics import roc_auc_score

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

import commodity_rules  # noqa: E402
import storage  # noqa: E402
from models.graph import gnn  # noqa: E402
from models.linker.train import ENCODER, LABELLED_BY, TEST_SHEET, embed, encoder, macro_f1  # noqa: E402

COMMODITIES = commodity_rules.commodity_ids()
CLASSES = COMMODITIES + ["none"]
TAXONOMY = ROOT / "data" / "taxonomy" / "commodities.yaml"
RESULTS = ROOT / "docs" / "RESULTS.md"
MODELS_DIR = os.getenv("MODELS_DIR", "./models").rstrip("/")
OUT_DIR = Path(MODELS_DIR) / "graph"
SEED = 8
HIDDEN = 128


def test_set() -> pd.DataFrame:
    """text, targets (one 0/1 column per commodity; a second label counts too), label (6-class, for F1)."""
    sheet = pd.read_csv(TEST_SHEET).dropna(subset=["commodity"])
    sheet["text"] = sheet.text.astype(str)
    for c in COMMODITIES:
        sheet[c] = ((sheet.commodity == c) | (sheet.commodity_2 == c)).astype(int)
    return sheet.drop_duplicates("text").reset_index(drop=True)


def commodity_prototypes(model) -> np.ndarray:
    """Mean embedding of each commodity's name and include examples (all languages), unit length."""
    entries = {c["id"]: c for c in yaml.safe_load(TAXONOMY.read_text(encoding="utf-8"))["commodities"]}
    out = []
    for cid in COMMODITIES:
        c = entries[cid]
        phrases = [c["name"]] + [p for words in c.get("include", {}).values() for p in words]
        v = embed(model, phrases).mean(0)
        out.append(v / np.linalg.norm(v))
    return np.array(out)


def to_classes(proba: np.ndarray, threshold: float) -> np.ndarray:
    """Best commodity if its probability passes the threshold, else none."""
    best = np.array(COMMODITIES)[proba.argmax(1)]
    return np.where(proba.max(1) >= threshold, best, "none")


def pick_threshold(proba: np.ndarray, labels: np.ndarray) -> float:
    """Threshold with the best macro F1 against the validation (keyword) labels."""
    truth = np.array([COMMODITIES[k] if k != gnn.NONE else "none" for k in labels])
    grid = np.quantile(proba.max(1), np.linspace(0.5, 0.99, 50))
    return float(max(grid, key=lambda t: macro_f1(truth, to_classes(proba, t))))


def pair_auc(targets: np.ndarray, scores: np.ndarray) -> float:
    return roc_auc_score(targets.ravel(), scores.ravel())


def keyword_scores(texts, ids) -> np.ndarray:
    links = [commodity_rules.link(t, i) for t, i in zip(texts, ids)]
    return np.array([[float(l == c) for c in COMMODITIES] for l in links])


def c1_scores(model_st, texts, ids) -> np.ndarray | None:
    """C1 hybrid as link scores: 1 where the rules fire, else the classifier's probability (None if not trained)."""
    path = Path(MODELS_DIR) / "linker" / "classifier.joblib"
    if not path.exists():
        return None
    import joblib

    clf = joblib.load(path)["classifier"]
    proba = clf.predict_proba(embed(model_st, list(texts)))
    cols = [list(clf.classes_).index(c) for c in COMMODITIES]
    return np.maximum(proba[:, cols], keyword_scores(texts, ids))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-products", type=int, default=3, help="keep ingredient texts seen in at least N products")
    ap.add_argument("--epochs", type=int, default=150)
    args = ap.parse_args()

    test = test_set()
    path = storage.path("clean", "ingredients.parquet")
    rows = storage.connect().sql(f"SELECT code, text_norm, ingredient_id FROM '{path}'").df()
    g = gnn.build_graph(rows, COMMODITIES, commodity_rules.link, set(test.text), args.min_products)
    labelled = np.where(~g.is_test)[0]
    print(f"Graph: {g.n_ingredients:,} ingredients, {g.n_products:,} products, {g.ing_prod.shape[1]:,} "
          f"product–ingredient edges, {(g.labels != gnn.NONE).sum():,} known commodity links, "
          f"{g.is_test.sum()} test ingredients")

    st = encoder()
    ing_emb = embed(st, g.texts)
    com_emb = commodity_prototypes(st)

    rng = np.random.default_rng(SEED)
    val = rng.choice(labelled, size=len(labelled) // 10, replace=False)
    train = np.setdiff1d(labelled, val)

    def val_auc(scores, labels):
        return pair_auc(gnn.one_hot(labels, len(COMMODITIES)), scores)

    test_idx = np.array([g.texts.index(t) for t in test.text])
    targets = test[COMMODITIES].to_numpy()
    truth = test.commodity.to_numpy()  # first label for the 6-class F1, as in C1

    models = {}
    for name, use_graph in [("gnn", True), ("no_graph", False)]:
        print(f"Training {name} ...")
        m = gnn.LinkPredictor(g, ing_emb, com_emb, hidden=HIDDEN, use_graph=use_graph, seed=SEED)
        m.fit(train, epochs=args.epochs, val=val, val_metric=val_auc)
        models[name] = m

    scores, f1 = {}, {}
    for name, m in models.items():
        threshold = pick_threshold(m.predict(val), g.labels[val])
        scores[name] = m.predict(test_idx)
        f1[name] = macro_f1(truth, to_classes(scores[name], threshold))
    cos_val = gnn.cosine_scores(ing_emb[val], com_emb)
    scores["embedding_similarity"] = gnn.cosine_scores(ing_emb[test_idx], com_emb)
    f1["embedding_similarity"] = macro_f1(truth, to_classes(scores["embedding_similarity"],
                                                            pick_threshold(cos_val, g.labels[val])))
    ids = [g.top_ids[i] for i in test_idx]
    scores["keyword"] = keyword_scores(test.text, ids)
    f1["keyword"] = macro_f1(truth, to_classes(scores["keyword"], 0.5))
    c1 = c1_scores(st, test.text, ids)
    if c1 is not None:
        scores["c1_linker"] = c1
        f1["c1_linker"] = macro_f1(truth, to_classes(c1, 0.7))
    auc = {name: pair_auc(targets, s) for name, s in scores.items()}

    print(f"\nTest: {len(test)} ingredients × {len(COMMODITIES)} commodities")
    for name in scores:
        print(f"  {name:22s} AUC {auc[name]:.3f}   macro F1 {f1[name]:.3f}")

    # Missing links: ingredients the rules leave unlinked but the GNN links with high probability.
    gnn_model = models["gnn"]
    all_idx = np.arange(g.n_ingredients)
    proba = gnn_model.predict(all_idx)
    out = pd.DataFrame({"text": g.texts, "rule_commodity": [COMMODITIES[k] if k != gnn.NONE else None
                                                            for k in g.labels],
                        "gnn_commodity": np.array(COMMODITIES)[proba.argmax(1)], "p": proba.max(1),
                        "is_test": g.is_test})
    for k, c in enumerate(COMMODITIES):
        out[f"p_{c}"] = proba[:, k]
    found = out[out.rule_commodity.isna() & ~out.is_test].sort_values("p", ascending=False).head(20)
    print("\nStrongest missing links (rules say none, GNN says a commodity):")
    print(found[["text", "gnn_commodity", "p"]].to_string(index=False))

    out_path = storage.path("features", "ingredient_commodity_gnn.parquet")
    storage.write_parquet(out, out_path)
    save_model(gnn_model, g, args)
    log_mlflow(auc, f1, g, args)
    write_results(auc, f1, g, len(test))
    print(f"\nSaved {OUT_DIR / 'model.pt'} and {out_path}")


def save_model(m: gnn.LinkPredictor, g: gnn.Graph, args):
    import torch

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    torch.save({"state_dict": m.model.state_dict(), "hidden": HIDDEN, "encoder": ENCODER,
                "commodities": COMMODITIES, "min_products": args.min_products}, OUT_DIR / "model.pt")
    (OUT_DIR / "README.md").write_text(
        "# C3 knowledge graph + GNN (v0)\n\n"
        "2-layer GraphSAGE (plain torch, `models/graph/gnn.py`) on the product–ingredient–commodity graph, "
        f"MiniLM node features ({ENCODER}). Link probabilities for every ingredient are in "
        "`features/ingredient_commodity_gnn.parquet`. Metric and baselines: `docs/RESULTS.md` (C3 row). "
        "Reload: `torch.load('model.pt')` then `GraphSAGE(...).load_state_dict(...)`; the model is transductive, "
        "so scoring new ingredients means rebuilding the graph (`python models/graph/train.py`).\n",
        encoding="utf-8")


def log_mlflow(auc: dict, f1: dict, g: gnn.Graph, args):
    import mlflow

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"file:{ROOT / 'mlruns'}"))
    mlflow.set_experiment("graph")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT)
    with mlflow.start_run(run_name="c3-gnn-v0"):
        mlflow.set_tags({"test_set": "linker_test.csv", "git_commit": commit.stdout.strip()})
        mlflow.log_params({"encoder": ENCODER, "model": "GraphSAGE 2 layers, plain torch", "hidden": HIDDEN,
                           "epochs": args.epochs, "min_products": args.min_products, "seed": SEED,
                           "n_ingredients": g.n_ingredients, "n_products": g.n_products})
        mlflow.log_metrics({**{f"auc_{k}": v for k, v in auc.items()}, **{f"macro_f1_{k}": v for k, v in f1.items()}})


def write_results(auc: dict, f1: dict, g: gnn.Graph, n_test: int):
    names = {"embedding_similarity": "embedding similarity", "no_graph": "same model, no graph",
             "keyword": "keyword rules (text + OFF id)", "c1_linker": "C1 linker"}
    others = "; ".join(f"{names[k]} AUC {auc[k]:.3f}, F1 {f1[k]:.3f}" for k in names if k in auc)
    row = (f"| C3 graph + GNN v0 | Missing ingredient → commodity links (5 commodities) | {n_test} ingredients × 5 "
           f"commodities, labelled by {LABELLED_BY} (`data/labels/linker_test.csv`), never in the graph | "
           f"embedding similarity | AUC {auc['embedding_similarity']:.3f} | AUC {auc['gnn']:.3f}, macro F1 "
           f"{f1['gnn']:.3f} | GraphSAGE (2 layers, plain torch) on {g.n_ingredients:,} ingredients + "
           f"{g.n_products:,} products, MiniLM features, trained on keyword-rule links of non-test ingredients; "
           f"{others} |")
    text = RESULTS.read_text(encoding="utf-8")
    kept = [line for line in text.splitlines() if not line.startswith("| C3 graph")]
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + row + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
