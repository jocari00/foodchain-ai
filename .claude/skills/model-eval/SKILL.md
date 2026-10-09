---
name: model-eval
description: Use when training, evaluating, comparing or reporting any model in this project (ingredient linker, pass-through/price forecast, substitute finder, classifiers). Defines the mandatory baseline, metrics, MLflow logging and results-table format.
---

# How we evaluate models

Every model must answer: **"How much better is it than a simple baseline, on data it never saw?"**

## Mandatory for every model
1. **A held-out test set**, fixed and committed as IDs (not data). Never tune on it.
2. **A baseline** that a non-ML approach would give:
   - Linker → keyword/dictionary matching
   - Pass-through / forecast → naive (last value) and a lagged linear regression
   - Substitute finder → "same category, random product" and "same category, closest nutrition"
3. **One headline metric** (+ at most two secondary):
   - Linker → macro F1 (secondary: precision, recall per commodity)
   - Pass-through → MAE on the backtest period (secondary: direction accuracy)
   - Substitutes → precision@5 on a small hand-checked set
   - Function classifier → macro F1
   - Percentage estimator → MAE vs OFF estimate
   - Ingredient BERT → masked-token accuracy vs frequency baseline
   - GNN / shock detector → AUC
   - Optimizer → % of outputs passing all constraints vs random search
   - Agent → task success on 20 scripted questions
4. **Time-based splits for anything with time**: train on the past, test on later months. Never random-split time series.

## Logging
- Log every run to MLflow (local `./mlruns`): params, metric, baseline metric, dataset version, git commit.
- Seed everything for reproducibility.

## Reporting
Append one row per final model to `docs/RESULTS.md`:

| Model | Task | Test set | Baseline | Baseline score | Our score | Notes |
|---|---|---|---|---|---|---|

Keep notes honest (data limits, leakage risks). This table goes straight into the demo slides.

## Training location
Final models are trained on AWS as **SageMaker training jobs** (Learner Lab: CPU only, ml.m5 / ml.c5, role `LabRole`), reading data from and writing the model to S3. Kaggle/Colab only for quick experiments. Keep models small enough for CPU. Save the final model to `${MODELS_DIR}/<model-name>/` (`s3://…/models/<model-name>/`) with a short `README.md` (what it is, metric, how to load).
