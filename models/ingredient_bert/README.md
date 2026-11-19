# Ingredient BERT (C7) v0

A tiny BERT trained from scratch on ingredient lists. Task: hide ~15% of the ingredients of a product and predict
them from the rest. Later (not in v0) its probabilities can serve as a plausibility score for the C9 optimizer.

## Data
`clean/ingredients.parquet` (from `data/ingredients.py`). One product = one sequence of ingredient tokens in reading
order, all nesting levels. Token = OFF ingredient id (`en:sugar`, the same in every language), else the normalized
text. Max length 64 (with `[CLS]` / `[SEP]`). Vocabulary: tokens seen at least 5 times in train, at most 8,000
(the rest are `[UNK]`).

**Split:** by product (hash of the barcode + seed 8): 80% train / 10% val / 10% test. Fixed, so every run gets the
same test products. The vocabulary and the baseline counts use train only.

## Metric and baselines
Masked-token accuracy, top-1 and top-5, on the test products. The masks are fixed (seed 8): ~15% of the real
tokens in each product, at least one. Positions whose true token is `[UNK]` are skipped for everyone.

| Baseline | Prediction |
|---|---|
| unigram | the most frequent token (top-5: the five most frequent) |
| bigram | the most frequent tokens that followed the previous token in train (unigram when the previous token is unseen or masked) |

## Model
`BertForMaskedLM` (Hugging Face) from a fresh config: 2 layers, hidden 128, 4 heads, intermediate 512. Trained with
BERT masking (15%: 80% `[MASK]`, 10% random, 10% unchanged), AdamW 1e-3, batch 128, 3 epochs, CPU. It stops after
`--max-minutes` (default 40) whatever the epoch, so a SageMaker run stays under the hour.

## Run
```bash
# local smoke run (a sample of products, 1 epoch)
python models/ingredient_bert/train.py --limit-products 20000 --epochs 1

# full run
python models/ingredient_bert/train.py

# SageMaker training job (needs lab credentials and clean/ingredients.parquet in the bucket)
python models/ingredient_bert/sagemaker_job.py --bucket <bucket> --dry-run
python models/ingredient_bert/sagemaker_job.py --bucket <bucket>
```
Outputs: `${MODELS_DIR}/ingredient_bert/` (`model.safetensors`, `config.json`, `vocab.json`, `metrics.json`), an MLflow
run (experiment `ingredient_bert`) and the C7 row of `docs/RESULTS.md`. On SageMaker the model is published to
`s3://<bucket>/models/ingredient_bert/`.

Learner Lab rules for the job: LabRole only, CPU `ml.m5.xlarge` (only ml.t3 / m5 / c5 accepted), runtime cap 3600 s,
no spot, no endpoints.

## Results (local CPU run, full data)
5 epochs, 10.8 min, 52,604 products (train 42,072 / val 5,288 / test 5,244). On 9,455 masked test tokens: **model top-1 21.6%, top-5 42.5%**; bigram 15.1% / 34.4%; unigram 4.7% / 14.7%. It beats both baselines, and the loss was still falling at epoch 5, so more epochs on SageMaker should help. Not run on SageMaker yet.

A smoke run (20,000 products, 1 epoch) beat the unigram baseline but **not** the bigram one (top-5 16.8% vs 31.2%): the model needs the full data and several epochs, so do not judge it from a small sample.

## Limits of v0
- The vocabulary is word-level: rare ingredients are `[UNK]` and cannot be predicted.
- OFF ingredient lists contain errors and many are short; accuracy is limited by how predictable a recipe is.
- v1 ideas: more layers / epochs, product category as context, a plausibility score for C9.
