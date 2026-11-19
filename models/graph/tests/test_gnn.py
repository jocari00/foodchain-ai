"""C3 graph + GNN on small fixtures (no real data, no encoder download)."""

import sys

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from models.graph import gnn

COMMODITIES = ["cocoa", "sugar"]


def labeller(text, _id):
    return {"cacao": "cocoa", "azucar": "sugar"}.get(text)


def test_build_graph_keeps_frequent_and_test_texts_and_hides_test_labels():
    rows = pd.DataFrame({
        "code": ["p1", "p1", "p2", "p2", "p3", "p3", "p1"],
        "text_norm": ["cacao", "azucar", "cacao", "azucar", "cacao", "sal", None],
        "ingredient_id": ["en:cocoa", "en:sugar", "en:cocoa", "en:sugar", "en:cocoa", "en:salt", None],
    })
    g = gnn.build_graph(rows, COMMODITIES, labeller, test_texts={"azucar", "pasta de cacau"}, min_products=3)
    # cacao is in 3 products (kept); azucar only in 2, but it is a test text (kept); sal is dropped;
    # "pasta de cacau" is not in the data: a lone node with only its text.
    assert g.texts == ["azucar", "cacao", "pasta de cacau"]
    assert g.top_ids[:2] == ["en:sugar", "en:cocoa"]
    assert g.labels.tolist() == [gnn.NONE, 0, gnn.NONE]  # azucar is a test text: its label stays hidden
    assert g.is_test.tolist() == [True, False, True]
    assert g.n_products == 3
    assert set(map(tuple, g.ing_prod.T.tolist())) == {(1, 0), (1, 1), (1, 2), (0, 0), (0, 1)}


def test_mean_adjacency_averages_neighbours_both_ways():
    import torch

    adj = gnn._mean_adjacency(torch.tensor([0, 0]), torch.tensor([1, 2]), 3).to_dense()
    assert torch.allclose(adj[0], torch.tensor([0.0, 0.5, 0.5]))
    assert torch.allclose(adj[1], torch.tensor([1.0, 0.0, 0.0]))


def structure_only_graph(seed=0):
    """Two kinds of products: cocoa products only list 'cocoa-like' ingredients, sugar products 'sugar-like' ones.

    Text embeddings are pure noise, so the commodity can only be read from the graph (who shares products with
    whom). A GNN must beat the same model without edges here.
    """
    rng = np.random.default_rng(seed)
    n_per, n_products = 60, 200
    kind = np.repeat([0, 1, -1], n_per)  # cocoa-like, sugar-like, neither (in both kinds of products)
    texts = [f"ing{i}" for i in range(len(kind))]
    edges = []
    for p in range(n_products):
        k = p % 2
        own = rng.choice(np.where(kind == k)[0], 5, replace=False)
        other = rng.choice(np.where(kind == -1)[0], 3, replace=False)
        edges += [(i, p) for i in np.concatenate([own, other])]
    ing_prod = np.array(edges).T
    is_test = rng.random(len(kind)) < 0.3
    labels = np.where(is_test, gnn.NONE, kind)
    g = gnn.Graph(texts, [None] * len(texts), n_products, COMMODITIES, ing_prod, labels, is_test)
    emb = rng.normal(size=(len(kind), 16))
    return g, emb, rng.normal(size=(2, 16)), kind


def auc(model, g, kind):
    test = np.where(g.is_test)[0]
    return roc_auc_score(gnn.one_hot(kind[test], 2).ravel(), model.predict(test).ravel())


def test_gnn_learns_from_the_graph_where_text_says_nothing():
    g, emb, com, kind = structure_only_graph()
    train = np.where(~g.is_test)[0]
    with_graph = gnn.LinkPredictor(g, emb, com, hidden=32).fit(train, epochs=80, log=lambda *_: None)
    no_graph = gnn.LinkPredictor(g, emb, com, hidden=32, use_graph=False).fit(train, epochs=80, log=lambda *_: None)
    assert auc(with_graph, g, kind) > 0.9
    assert auc(no_graph, g, kind) < 0.7  # noise text: no better than a weak guess


def test_supervised_edges_are_hidden_from_the_graph_during_training():
    """Link prediction must not see the edge it predicts: commodity edges come only from the message share."""
    g, emb, com, _ = structure_only_graph()
    model = gnn.LinkPredictor(g, emb, com, hidden=8)
    linked = np.array([0, 1])
    adj = model.adjacency(linked).coalesce()
    src, dst = adj.indices()
    com_nodes = set(model.com_nodes.tolist())
    touching = {int(s) for s, d in zip(src, dst) if int(d) in com_nodes}
    assert touching == {0, 1}


def test_best_validation_epoch_is_kept_and_predictions_are_probabilities():
    g, emb, com, kind = structure_only_graph(seed=1)
    train_all = np.where(~g.is_test)[0]
    val, train = train_all[:20], train_all[20:]
    seen = []

    def metric(scores, labels):
        seen.append(scores.shape)
        return roc_auc_score(gnn.one_hot(labels, 2).ravel(), scores.ravel())

    model = gnn.LinkPredictor(g, emb, com, hidden=16).fit(train, epochs=20, val=val, val_metric=metric,
                                                          log=lambda *_: None)
    p = model.predict(np.where(g.is_test)[0])
    assert seen and seen[0] == (20, 2)
    assert p.shape == (g.is_test.sum(), 2) and (p >= 0).all() and (p <= 1).all()


def test_cosine_baseline_ranks_the_matching_description_first():
    ing = np.array([[1.0, 0.0], [0.1, 1.0]])
    com = np.array([[2.0, 0.0], [0.0, 3.0]])
    s = gnn.cosine_scores(ing, com)
    assert s.argmax(1).tolist() == [0, 1]
    assert np.isclose(s[0, 0], 1.0)


def test_train_script_end_to_end_on_a_tiny_dataset(tmp_path, monkeypatch):
    """main() runs on a fixture DATA_DIR: writes predictions, model, MLflow run and the C3 row (stub encoder)."""
    import duckdb

    from models.graph import train

    test = train.test_set()
    rng = np.random.default_rng(0)
    words = ["azúcar", "harina de trigo", "manteca de cacao", "sal", "agua", "leche", "aceite de girasol", "café"]
    vocab = [f"{w} fixture {k}" for w in words for k in range(4)]  # never in the test set
    rows = []
    for p in range(40):
        for t in list(rng.choice(vocab, 4, replace=False)) + list(rng.choice(test.text, 2)):
            rows.append((f"p{p}", t, None))
    (tmp_path / "clean").mkdir()
    pd.DataFrame(rows, columns=["code", "text_norm", "ingredient_id"]).to_csv(tmp_path / "rows.csv", index=False)
    duckdb.sql(f"COPY (SELECT * FROM read_csv('{tmp_path / 'rows.csv'}', all_varchar=true)) "
               f"TO '{tmp_path / 'clean' / 'ingredients.parquet'}' (FORMAT parquet)")

    results = tmp_path / "RESULTS.md"
    results.write_text("# Results\n| Model | x |\n|---|---|\n| C3 graph old row |\n", encoding="utf-8")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"file:{tmp_path / 'mlruns'}")
    monkeypatch.setattr(train, "OUT_DIR", tmp_path / "models" / "graph")
    monkeypatch.setattr(train, "MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setattr(train, "RESULTS", results)
    monkeypatch.setattr(train, "encoder", lambda: None)
    monkeypatch.setattr(train, "embed", lambda _m, texts: np.random.default_rng(len(texts)).normal(size=(len(texts), 8)))
    monkeypatch.setattr(sys, "argv", ["train.py", "--min-products", "2", "--epochs", "10"])
    train.main()

    out = duckdb.sql(f"SELECT * FROM '{tmp_path / 'features' / 'ingredient_commodity_gnn.parquet'}'").df()
    assert out.is_test.sum() == len(test) and out.p.between(0, 1).all()
    assert (tmp_path / "models" / "graph" / "model.pt").exists()
    lines = results.read_text(encoding="utf-8").splitlines()
    c3 = [l for l in lines if l.startswith("| C3 graph")]
    assert len(c3) == 1 and "embedding similarity" in c3[0] and "old row" not in c3[0]
