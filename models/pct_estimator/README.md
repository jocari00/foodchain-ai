# C2 — Ingredient % estimator (v0)

Predicts what % of a product a top-level ingredient represents ("sugar is ~38% of this biscuit"), from what is
known **without** the declared percentages. Exposure (`data/exposure.py`) needs this for the ~90% of ingredient
rows whose % is not printed on the label.

## Model
- Gradient-boosted trees: scikit-learn `HistGradientBoostingRegressor`, absolute-error loss.
  (The plan said LightGBM; it needs the system OpenMP library, which isn't installed everywhere. Same family of model.)
- Features (`features.py`): position in the list, number of ingredients, relative position, ingredient id,
  commodity (keyword linker), product category (specific + broad), NOVA group, nutrition per 100 g
  (energy, fat, saturated fat, carbohydrates, sugars, fibre, proteins, salt).
- **Never used:** the declared %, OFF's `percent_estimate`, `percent_min`/`percent_max` (all computed from the
  declared values). A test fails if any of them becomes a feature.

## Evaluation (`model-eval` skill)
- Labels: declared top-level percentages (top-level values are shares of the whole product).
- **Held-out test set:** 1 in 5 products by barcode hash; the barcodes are committed in `test_codes.txt`.
- Headline metric: MAE in percentage points. Secondary: share within 5 pp; MAE on commodity ingredients.
- **Baselines** (non-ML, they never see the product's declared % either): position rule (typical % of the
  k-th ingredient in a list of n), lookup rule (typical % of this ingredient in this category).
- OFF's own estimate is **not a fair baseline**: on declared ingredients it is within 0.5 pp of the label for
  67% of rows because it was computed from them. It is logged as a leaky reference only.

| | MAE (pp) | Within 5 pp | MAE on commodity ingredients |
|---|---|---|---|
| **Model** | **6.91** | **62%** | **6.70** |
| Position rule | 9.29 | 53% | 10.16 |
| Lookup rule | 11.72 | 51% | 12.34 |
| OFF estimate (leaky reference) | 3.42 | 87% | 5.57 |

12,130 declared ingredients in 5,336 held-out products. Runs: MLflow experiment `pct_estimator`.

## Use
```bash
python models/pct_estimator/train.py      # ~1 min on a laptop CPU
```
Artifact (gitignored): `${MODELS_DIR}/pct_estimator/artifacts/model.joblib` = `{"model", "encoder", "features"}`.

## Next (v1)
- Plug the predictions into exposure for undeclared ingredients, and enforce per product that percentages
  decrease down the list and sum to 100 (the EU labelling rule).
- Training stopped at the 500-tree limit: tune size and learning rate on a validation split (never the test set).
- Train as a SageMaker job (CPU) once the Learner Lab is set up.
