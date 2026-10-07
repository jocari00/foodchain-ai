"""Explode OFF ingredient lists into one row per ingredient.

Input:  ${DATA_DIR}/clean/off_spain.parquet (from data/off_spain.py)
Output: ${DATA_DIR}/clean/ingredients.parquet         one row per (product, ingredient), all nesting levels
        ${DATA_DIR}/clean/unique_ingredients.parquet  one row per distinct ingredient text — what we label
        "Ingredients" section of docs/DATA_REPORT.md

Run from the repo root: python data/ingredients.py

Percent columns:
- `percent_estimate` (OFF) is a share of the WHOLE product at every depth: use it for exposure.
- `percent` is the value printed on the label. For sub-ingredients it is usually relative to the parent
  ("chocolate 20% (cocoa 70%)" -> cocoa has percent 70, but is 14% of the product). Do not sum it.
"""

import json
import re

import pandas as pd

import storage
from report_utils import write_section

CLEAN = storage.path("clean", "off_spain.parquet")
OUT = storage.path("clean", "ingredients.parquet")
OUT_UNIQUE = storage.path("clean", "unique_ingredients.parquet")


def normalize(text):
    """Lowercase, drop allergen underscores, collapse spaces, trim punctuation: 'Harina de _trigo_. ' -> 'harina de trigo'."""
    if not text:
        return None
    text = re.sub(r"\s+", " ", text.lower().replace("_", " ")).strip(" .,;:*-")
    return text or None


def flatten(code, lang, items, depth=0, parent_idx=None, parent_id=None, rows=None):
    """Walk the nested ingredient list; one row per ingredient at every level.

    `idx` numbers the rows of one product in reading order; `parent_idx` points to the parent row.
    (Parent ingredient ids are not unique within a product, so link children by index, not by id.)
    """
    if rows is None:
        rows = []
    for position, item in enumerate(items):
        idx = len(rows)  # `rows` holds one product only
        rows.append(
            {
                "code": code,
                "lang": lang,
                "idx": idx,
                "depth": depth,
                "position": position,
                "parent_idx": parent_idx,
                "parent_id": parent_id,
                "ingredient_id": item.get("id"),
                "text": item.get("text"),
                "text_norm": normalize(item.get("text")),
                "is_in_taxonomy": item.get("is_in_taxonomy") == 1,
                "percent": item.get("percent"),
                "percent_estimate": item.get("percent_estimate"),
                "percent_min": item.get("percent_min"),
                "percent_max": item.get("percent_max"),
                "is_declared": item.get("percent") is not None,
                "has_children": bool(item.get("ingredients")),
            }
        )
        if item.get("ingredients"):
            flatten(code, lang, item["ingredients"], depth + 1, idx, item.get("id"), rows)
    return rows


def main():
    con = storage.connect()
    storage.ensure_parent(OUT)

    # Language of the ingredient list = the language whose text equals the "main" text.
    products = con.sql(f"""
        SELECT
            code,
            ingredients,
            list_filter(
                ingredients_text,
                x -> x.lang <> 'main'
                     AND x.text = list_filter(ingredients_text, y -> y.lang = 'main')[1].text
            )[1].lang AS lang
        FROM '{CLEAN}'
        WHERE ingredients IS NOT NULL AND ingredients <> '[]'
    """).fetchall()

    rows = []
    for code, ingredients, lang in products:
        rows.extend(flatten(code, lang, json.loads(ingredients)))
    df = pd.DataFrame(rows)
    for col in ["percent", "percent_estimate", "percent_min", "percent_max"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["parent_idx"] = df["parent_idx"].astype("Int64")  # None for top-level rows

    con.register("df", df)
    con.sql(f"COPY df TO '{OUT}' (FORMAT parquet)")

    # One row per distinct normalized text. Most common OFF id and language kept as hints.
    # Ties are broken deterministically (canonical en: ids first, then alphabetical) so reruns match;
    # DuckDB's mode() picks an arbitrary value on ties.
    con.sql(f"""
        COPY (
            WITH ids AS (
                SELECT text_norm, ingredient_id, count(*) AS n FROM df
                WHERE text_norm IS NOT NULL GROUP BY text_norm, ingredient_id
            ),
            langs AS (
                SELECT text_norm, lang, count(*) AS n FROM df
                WHERE text_norm IS NOT NULL GROUP BY text_norm, lang
            ),
            top_id AS (
                SELECT text_norm,
                       first(ingredient_id ORDER BY n DESC, ingredient_id LIKE 'en:%' DESC, ingredient_id) AS top_ingredient_id
                FROM ids GROUP BY text_norm
            ),
            top_lang AS (
                SELECT text_norm, first(lang ORDER BY n DESC, lang NULLS LAST) AS top_lang
                FROM langs GROUP BY text_norm
            )
            SELECT
                text_norm AS text,
                count(DISTINCT code) AS n_products,
                any_value(top_ingredient_id) AS top_ingredient_id,
                count(DISTINCT ingredient_id) AS n_ingredient_ids,
                any_value(top_lang) AS top_lang,
                avg(is_in_taxonomy::INT) > 0.5 AS is_in_taxonomy
            FROM df
            JOIN top_id USING (text_norm)
            JOIN top_lang USING (text_norm)
            WHERE text_norm IS NOT NULL
            GROUP BY text_norm
            ORDER BY n_products DESC, text
        ) TO '{OUT_UNIQUE}' (FORMAT parquet)
    """)

    # --- Coverage report -------------------------------------------------------------
    n_products = len(products)
    n_rows = len(df)
    by_depth = df.groupby("depth").size()
    n_unique = con.sql(f"SELECT count(*) FROM '{OUT_UNIQUE}'").fetchone()[0]
    n_unique_2plus = con.sql(f"SELECT count(*) FROM '{OUT_UNIQUE}' WHERE n_products >= 2").fetchone()[0]
    n_unique_10plus = con.sql(f"SELECT count(*) FROM '{OUT_UNIQUE}' WHERE n_products >= 10").fetchone()[0]
    rows_covered_top5k = con.sql(f"""
        SELECT sum(n_products) FILTER (WHERE rn <= 5000) / sum(n_products)
        FROM (SELECT n_products, row_number() OVER (ORDER BY n_products DESC) AS rn FROM '{OUT_UNIQUE}')
    """).fetchone()[0]

    # Sanity check: top-level estimates should sum to ~100 per product.
    sums = con.sql("""
        SELECT code, sum(percent_estimate) AS s FROM df WHERE depth = 0 GROUP BY code
    """).df()["s"]
    pct_sum_ok = ((sums - 100).abs() <= 5).mean()
    leaf_sums = con.sql("""
        SELECT code, sum(percent_estimate) AS s FROM df WHERE NOT has_children GROUP BY code
    """).df()["s"]
    leaf_sum_ok = ((leaf_sums - 100).abs() <= 5).mean()

    lang_share = df.drop_duplicates("code")["lang"].value_counts(normalize=True, dropna=False).head(5)

    lines = [
        "## Ingredients table",
        "",
        "Generated by `data/ingredients.py` from `${DATA_DIR}/clean/off_spain.parquet`.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Products with an ingredient list | {n_products:,} |",
        f"| Ingredient rows (all nesting levels) | {n_rows:,} |",
        f"| Top-level rows / sub-ingredient rows | {by_depth.get(0, 0):,} / {n_rows - by_depth.get(0, 0):,} |",
        f"| Rows with declared % | {df['is_declared'].mean():.1%} |",
        f"| Rows OFF recognizes in its taxonomy | {df['is_in_taxonomy'].mean():.1%} |",
        f"| Distinct ingredient texts | {n_unique:,} |",
        f"| … appearing in ≥2 products / ≥10 products | {n_unique_2plus:,} / {n_unique_10plus:,} |",
        f"| Share of ingredient occurrences covered by the top 5,000 texts | {rows_covered_top5k:.1%} |",
        f"| Products whose top-level estimates sum to 100 ± 5 | {pct_sum_ok:.1%} |",
        f"| Products whose leaf (no children) estimates sum to 100 ± 5 | {leaf_sum_ok:.1%} |",
        "",
        "Ingredient list language (share of products): "
        + ", ".join(f"{lang or 'unknown'} {share:.0%}" for lang, share in lang_share.items()),
        "",
        "### Notes",
        "",
        "- For exposure use `percent_estimate`: it is a share of the whole product at every depth. Sum only",
        "  **leaf** rows (`has_children = false`), or only top-level rows; summing every row double counts.",
        "- Do **not** sum `percent` (the label value): for sub-ingredients it is usually relative to the parent",
        "  (\"chocolate 20% (cocoa 70%)\"). Use it as a declared fact, e.g. to validate estimates.",
        "- Link children to parents with `parent_idx` → `idx` (ingredient ids repeat within a product).",
        "- The ~5% of products whose top-level estimates do not sum to ~100 have inconsistent OFF estimates",
        "  (not a parsing problem): normalize per product before computing exposure, and use them as hard",
        "  cases for the ingredient % estimator (C2).",
        "- `unique_ingredients.parquet` groups by normalized text (lowercase, trimmed); it is the list to label",
        "  for the linker (#6, #7) and the function classifier (#11).",
        "",
    ]
    write_section("ingredients", "\n".join(lines))
    print("\n".join(lines))
    print(f"Wrote {OUT} and {OUT_UNIQUE}")


if __name__ == "__main__":
    main()
