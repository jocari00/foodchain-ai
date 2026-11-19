# Knowledge graph + GNN (C3) v0

Can the products an ingredient appears in tell us which commodity it comes from? A graph links each ingredient to the
products that list it (Open Food Facts Spain) and to its commodity when known. A GNN then predicts the **missing
ingredient → commodity links** (PLAN.md: link prediction, AUC vs embedding similarity).

## Model
- **Graph:** one graph with three kinds of nodes: ingredients (texts in at least 3 products, plus the test texts),
  products, and the 5 commodities. Edges: ingredient – product, ingredient – commodity (known links).
- **GNN:** 2-layer GraphSAGE (mean aggregation) in **plain torch** (`gnn.py`), not PyTorch Geometric as PLAN.md said:
  about 40 lines and no extra dependency for the SageMaker / Lambda images. Node features: multilingual MiniLM
  embeddings (the C1 encoder) for ingredients, the mean of their ingredients for products, name + examples for
  commodities. Link score: dot product + a bias per commodity.
- **Training:** the known links are the keyword rules (`data/commodity_rules.py`) on every non-test ingredient. Every
  epoch, 70% of them stay in the graph and the other 30% are hidden and must be predicted, so the model never sees
  the edge it is asked about.

## Evaluation
Test: the 300 ingredients of `data/labels/linker_test.csv` (as C1; labelled by Claude Opus 5.5, not by people).
Their labels and commodity edges are never in the graph. Validation (best epoch, F1 threshold): 10% of the
training ingredients against their rule labels. Metric: AUC over the 300 × 5 (ingredient, commodity) pairs; macro F1
over 6 classes (5 commodities + none) as a second number.

| (full data, 150 epochs) | AUC | macro F1 |
|---|---|---|
| **GNN (GraphSAGE)** | 0.864 | 0.385 |
| same model, no graph | 0.844 | 0.475 |
| **embedding similarity** (PLAN baseline) | **0.942** | 0.633 |
| keyword rules (text + OFF id) | 0.982 | 0.928 |

**Negative result:** the GNN does not beat embedding similarity. The text carries the signal; co-occurrence adds a
little ranking over the same model without edges but makes the thresholded predictions worse (common ingredients
like sugar and wheat flour share products with everything). Its useful output is the list of **candidate missing
links** (rules say none, GNN says a commodity), e.g. *cioccolato fondente extra, kakavova masa, melkesjokolade*,
mixed with false positives (*kaffe* → cocoa), so they are for human review only. Details: `docs/LOG.md` (19 Nov).

## Run
```bash
python models/graph/train.py            # --min-products 3 --epochs 150; reads ${DATA_DIR}/clean/ingredients.parquet
python -m pytest -q models/graph        # 7 tests on fixtures (no data, no encoder download)
```
Outputs: `${MODELS_DIR}/graph/model.pt`, `${DATA_DIR}/features/ingredient_commodity_gnn.parquet` (link probability per
ingredient and commodity), an MLflow run (experiment `graph`), the C3 row in `docs/RESULTS.md`.
