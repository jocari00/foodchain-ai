"""Knowledge graph + GNN (C3): predict missing ingredient → commodity links.

The graph (one homogeneous graph, three kinds of nodes):
    ingredient ── product      the ingredient is listed in the product (Open Food Facts Spain)
    ingredient ── commodity    known link (keyword rules on training ingredients only)

Why a graph should help: an ingredient's neighbours say what it is. "Pasta de cacau" in another language, or a
brand-like name, shares products with sugar, milk and cocoa butter; the text alone may not say "cocoa".

The model is a 2-layer GraphSAGE written in plain torch (mean aggregation with a sparse adjacency matrix), so it
needs no extra library. Node features: multilingual MiniLM text embeddings for ingredients (the C1 encoder), the
mean of their ingredients' embeddings for products, and an embedding of name + examples for commodities. A link
score is the dot product of the two node vectors plus a per-commodity bias.

Training is standard link prediction: every epoch, a random part of the known ingredient → commodity edges stays
in the graph (messages) and the rest is hidden and must be predicted (supervision), so the model never sees the
edge it is asked about. Ingredients with no commodity are negatives for all five commodities.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import torch
from torch import nn

NONE = -1  # label for "no commodity"


@dataclass
class Graph:
    texts: list[str]           # ingredient node i ↔ texts[i]
    top_ids: list[str | None]  # most common OFF id per ingredient (for the keyword baseline)
    n_products: int
    commodities: list[str]
    ing_prod: np.ndarray       # (2, E) ingredient index, product index (0-based within products)
    labels: np.ndarray         # (n_ingredients,) commodity index or NONE; meaningless where is_test
    is_test: np.ndarray        # (n_ingredients,) bool: label hidden, never used for training

    @property
    def n_ingredients(self) -> int:
        return len(self.texts)


def build_graph(rows: pd.DataFrame, commodities: list[str], labeller, test_texts: set[str],
                min_products: int = 3) -> Graph:
    """rows: one per (product, ingredient) with columns code, text_norm, ingredient_id.

    Keeps ingredient texts seen in at least `min_products` products, plus every test text. `labeller(text, id)`
    returns a commodity id or None; it labels the training ingredients (test labels stay hidden).
    """
    rows = rows.dropna(subset=["text_norm"])
    rows = rows[["code", "text_norm", "ingredient_id"]]
    counts = rows.groupby("text_norm")["code"].nunique()
    keep = set(counts[counts >= min_products].index) | (set(test_texts) & set(counts.index))
    texts = sorted(keep) + sorted(set(test_texts) - keep)  # test texts absent from the data stay as lone nodes
    index = {t: i for i, t in enumerate(texts)}

    kept = rows[rows.text_norm.isin(keep)]
    top_id = (kept.dropna(subset=["ingredient_id"]).groupby(["text_norm", "ingredient_id"]).size()
              .reset_index(name="n").sort_values(["n", "ingredient_id"], ascending=[False, True])
              .drop_duplicates("text_norm").set_index("text_norm")["ingredient_id"])
    top_ids = [top_id.get(t) for t in texts]

    pairs = kept[["text_norm", "code"]].drop_duplicates()
    codes = {c: j for j, c in enumerate(sorted(pairs.code.unique()))}
    ing_prod = np.array([pairs.text_norm.map(index).to_numpy(), pairs.code.map(codes).to_numpy()], dtype=np.int64)

    position = {c: k for k, c in enumerate(commodities)}
    is_test = np.array([t in test_texts for t in texts])
    labels = np.array([NONE if test else position.get(labeller(t, i), NONE)
                       for t, i, test in zip(texts, top_ids, is_test)], dtype=np.int64)
    return Graph(texts, top_ids, len(codes), commodities, ing_prod, labels, is_test)


def _mean_adjacency(src: torch.Tensor, dst: torch.Tensor, n: int) -> torch.Tensor:
    """Sparse (n, n) matrix whose row v averages v's neighbours (edges are made undirected here)."""
    s, d = torch.cat([src, dst]), torch.cat([dst, src])
    deg = torch.bincount(s, minlength=n).clamp(min=1).float()
    return torch.sparse_coo_tensor(torch.stack([s, d]), 1.0 / deg[s], (n, n)).coalesce()


class GraphSAGE(nn.Module):
    """h' = relu(W_self·h + W_neigh·mean(neighbours' h)), twice; then link score <z_ing, z_com> + bias."""

    def __init__(self, in_dim: int, hidden: int, n_commodities: int, dropout: float = 0.2):
        super().__init__()
        self.self1, self.neigh1 = nn.Linear(in_dim, hidden), nn.Linear(in_dim, hidden, bias=False)
        self.self2, self.neigh2 = nn.Linear(hidden, hidden), nn.Linear(hidden, hidden, bias=False)
        self.bias = nn.Parameter(torch.zeros(n_commodities))
        self.dropout = nn.Dropout(dropout)

    def forward(self, x: torch.Tensor, adj: torch.Tensor) -> torch.Tensor:
        h = torch.relu(self.self1(x) + self.neigh1(torch.sparse.mm(adj, x)))
        h = self.dropout(h)
        return self.self2(h) + self.neigh2(torch.sparse.mm(adj, h))

    def scores(self, z: torch.Tensor, ing: torch.Tensor, com_nodes: torch.Tensor) -> torch.Tensor:
        """(len(ing), n_commodities) link logits."""
        return z[ing] @ z[com_nodes].T + self.bias


class LinkPredictor:
    """Builds the node features and adjacency for a Graph, trains GraphSAGE, scores ingredient → commodity."""

    def __init__(self, graph: Graph, ing_emb: np.ndarray, com_emb: np.ndarray, hidden: int = 128,
                 use_graph: bool = True, seed: int = 8):
        torch.manual_seed(seed)
        self.g, self.use_graph, self.rng = graph, use_graph, np.random.default_rng(seed)
        n_i, n_p, n_c = graph.n_ingredients, graph.n_products, len(graph.commodities)
        self.n = n_i + n_p + n_c
        self.com_nodes = torch.arange(n_i + n_p, self.n)

        x_ing = torch.tensor(ing_emb, dtype=torch.float32)
        ing, prod = (torch.tensor(a) for a in graph.ing_prod)
        x_prod = torch.zeros(n_p, x_ing.shape[1]).index_add_(0, prod, x_ing[ing])
        x_prod /= torch.bincount(prod, minlength=n_p).clamp(min=1).unsqueeze(1).float()
        kind = torch.zeros(self.n, 3)
        kind[:n_i, 0], kind[n_i:n_i + n_p, 1], kind[n_i + n_p:, 2] = 1, 1, 1
        self.x = torch.cat([torch.cat([x_ing, x_prod, torch.tensor(com_emb, dtype=torch.float32)]), kind], 1)
        self.ing_src, self.prod_dst = ing, prod + n_i
        self.model = GraphSAGE(self.x.shape[1], hidden, n_c)

    def adjacency(self, linked: np.ndarray) -> torch.Tensor:
        """Product edges + commodity edges of the `linked` ingredients (indices). No edges at all without the graph."""
        if not self.use_graph:
            return torch.sparse_coo_tensor(torch.zeros(2, 0, dtype=torch.long), torch.zeros(0), (self.n, self.n))
        linked = torch.tensor(linked, dtype=torch.long)
        com = self.com_nodes[torch.tensor(self.g.labels[linked.numpy()])]
        return _mean_adjacency(torch.cat([self.ing_src, linked]), torch.cat([self.prod_dst, com]), self.n)

    def fit(self, train: np.ndarray, epochs: int = 150, lr: float = 0.01, message_share: float = 0.7,
            val: np.ndarray | None = None, val_metric=None, log=print) -> "LinkPredictor":
        """train/val: ingredient indices with known labels. Keeps the epoch with the best val_metric(scores, labels)."""
        targets = torch.zeros(self.g.n_ingredients, len(self.g.commodities))
        has = self.g.labels != NONE
        targets[torch.tensor(np.where(has)[0]), torch.tensor(self.g.labels[has])] = 1
        opt = torch.optim.Adam(self.model.parameters(), lr=lr, weight_decay=1e-4)
        positives = train[self.g.labels[train] != NONE]
        best, best_state = -np.inf, None
        for epoch in range(epochs):
            self.model.train()
            message = self.rng.random(len(positives)) < message_share
            supervised = np.setdiff1d(train, positives[message])  # the hidden edges + all negatives
            z = self.model(self.x, self.adjacency(positives[message]))
            idx = torch.tensor(supervised)
            loss = nn.functional.binary_cross_entropy_with_logits(
                self.model.scores(z, idx, self.com_nodes), targets[idx])
            opt.zero_grad()
            loss.backward()
            opt.step()
            if val is not None and (epoch % 5 == 4 or epoch == epochs - 1):
                score = val_metric(self.predict(val, linked=positives), self.g.labels[val])
                if score > best:
                    best, best_state = score, {k: v.clone() for k, v in self.model.state_dict().items()}
                if epoch % 25 == 24:
                    log(f"  epoch {epoch + 1}: loss {loss.item():.4f}, val {score:.4f}")
        if best_state is not None:
            self.model.load_state_dict(best_state)
        self.linked = positives
        return self

    @torch.no_grad()
    def predict(self, ingredients: np.ndarray, linked: np.ndarray | None = None) -> np.ndarray:
        """Link probabilities (len(ingredients), n_commodities), with the `linked` edges in the graph."""
        self.model.eval()
        linked = self.linked if linked is None else linked
        z = self.model(self.x, self.adjacency(linked))
        return torch.sigmoid(self.model.scores(z, torch.tensor(ingredients), self.com_nodes)).numpy()


def cosine_scores(ing_emb: np.ndarray, com_emb: np.ndarray) -> np.ndarray:
    """Embedding-similarity baseline: cosine between ingredient text and commodity description."""
    a = ing_emb / np.linalg.norm(ing_emb, axis=1, keepdims=True).clip(min=1e-9)
    b = com_emb / np.linalg.norm(com_emb, axis=1, keepdims=True).clip(min=1e-9)
    return a @ b.T


def one_hot(labels: np.ndarray, n: int) -> np.ndarray:
    """(len(labels), n) 0/1 targets; NONE rows are all zeros."""
    out = np.zeros((len(labels), n))
    has = labels != NONE
    out[np.where(has)[0], labels[has]] = 1
    return out
