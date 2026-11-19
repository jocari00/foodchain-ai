# Function classifier (C6) v0

What does an ingredient DO in a recipe? Multi-label: sweetener, fat, structure, protein, emulsifier,
thickener_gelling, leavening, flavouring, flavour_ingredient, colour, preservative, antioxidant, acidity_regulator,
other, not_an_ingredient (`data/taxonomy/functions.yaml`). The reformulation optimizer (C9) uses it to keep a
reformulated recipe valid: it still needs its fat, its sweetener, its structure.

## Data and evaluation
The only labelled data is `data/labels/functions_test.csv` (300 ingredients, issue #11, labelled by Claude Opus 5.5,
not by people). So v0 is judged by **5-fold cross-validation over those 300** (each ingredient is predicted by a model
that did not see it). This is **not** a separate untouched test set. Several labels have only 10-25 examples: read the
per-label table in `metrics.json`, not only the headline. The next step (v1) is a larger LLM-labelled training set,
as for the linker (`models/linker/llm_label.py`), evaluated on the 300 as a real test set.

Metric: macro F1 over the 15 labels (micro F1 as a second number).

| | Prediction |
|---|---|
| most common label | always `flavouring` |
| keyword rules (`rules.py`) | whole-word matches of the examples in the YAML + the E-number ranges; `other` when nothing fires |
| classifier | frozen multilingual MiniLM embeddings (same encoder as C1) + one logistic regression per label (balanced weights) |
| hybrid | rules OR classifier with p >= 0.5 (fixed, not tuned on the folds) |

Results: see the C6 row of `docs/RESULTS.md`.

## Run
```bash
python models/functions/train.py     # cross-validation, final model on all 300, MLflow run, RESULTS.md row
```
Outputs: `${MODELS_DIR}/functions/classifier.joblib` and `metrics.json` (per-label F1 and counts). The model weights are
not committed.

## API (for the Copilot C9)
`GET /ingredients/functions?text=lecitina de soja&text=azúcar` (1 to 50 texts) -> `{results: [{text, functions, source}]}` (`api/functions.py`). `source` is `table` (the hybrid, scored in batch for every known ingredient by `python models/functions/classify.py` into `features/ingredient_functions.parquet`) or `rules` (keyword rules + E-number ranges, for texts not in the table or when the table has not been built). The API container has no torch, so it never runs the embeddings model itself; run `train.py` then `classify.py` wherever the data is, and upload the table with the other features.

## Limits of v0
- 300 labels from one labeller; rare labels are noisy.
- The keyword rules read their examples from the YAML, which the labeller also saw: the rules baseline is slightly
  optimistic on the common words.
- No agent tool yet (to do, with the Coders).