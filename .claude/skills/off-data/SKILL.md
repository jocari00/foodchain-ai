---
name: off-data
description: Use when loading, filtering, querying or cleaning Open Food Facts (OFF) data — products, barcodes, ingredients, ingredient percentages, nutrition, categories, countries. Covers where the data lives, how to filter Spain, and known data-quality pitfalls.
---

# Working with Open Food Facts data

## Where data lives
- Raw dump → `${DATA_DIR}/raw/off/` (never committed). Clean Spain subset → `${DATA_DIR}/clean/off_spain.parquet`.
- Read paths from the `DATA_DIR` env var (default `./data`). Never hardcode paths: the project moves to S3 later.
- Query with **DuckDB directly on Parquet**. Do not load the full dump into pandas; it will not fit in memory.

## Before writing any query
1. Inspect the schema first: `DESCRIBE SELECT * FROM 'path.parquet'`. Do not assume column names or nesting — the dump format changes.
2. Check a few rows of nested fields (ingredients, nutriments) before parsing them.

## Filtering
- Spain: products whose country tags include `en:spain`.
- Deduplicate on the barcode (`code`). Drop rows with empty ingredient lists for exposure work.
- Prefer Spanish ingredient text, fall back to the generic/English field.

## Ingredient percentages
- OFF gives declared percentages for some ingredients and **estimated** percentages (with min/max bounds) for others. Store both and a flag `is_declared`.
- Exposure uses `percent_estimate`: OFF gives it as a share of the **whole product** at every nesting level.
- The declared `percent` is the label value: for sub-ingredients it is usually **relative to the parent** ("chocolate 20% (cocoa 70%)" → cocoa is 14% of the product, not 70%). Never sum it; use it to validate estimates and to report what share of exposure is backed by a declared %.
- `ingredients_with_specified_percent_n` in the dump is unreliable; read percentages from the `ingredients` JSON (exploded in `${DATA_DIR}/clean/ingredients.parquet` by `data/ingredients.py`).
- OFF wraps allergens in underscores (`harina de _trigo_`): strip them before matching text.
- Sanity checks: percentages of top-level ingredients should sum to ≈100; nested sub-ingredients must not be double-counted.

## Known pitfalls
- Many fields are user-contributed: expect typos, mixed languages, missing values.
- Category tags are hierarchical; use the most specific one for substitution, a broad one for price indices.
- Additive codes (E-numbers) appear as ingredients — keep them, they are not commodities.

## Output conventions
- Every script writes Parquet + prints a short coverage report (row counts, % missing for key fields).
- Save coverage numbers to `docs/DATA_REPORT.md`; they go in the final slides.
