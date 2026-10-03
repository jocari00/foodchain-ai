"""Filter the Open Food Facts dump to products sold in Spain.

Input:  ${DATA_DIR}/raw/off/food.parquet
        (download: https://huggingface.co/datasets/openfoodfacts/product-database/resolve/main/food.parquet)
Output: ${DATA_DIR}/clean/off_spain.parquet

Run from the repo root: python data/off_spain.py
"""

import os
from pathlib import Path

import duckdb
from dotenv import load_dotenv

load_dotenv()
DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))

RAW = DATA_DIR / "raw" / "off" / "food.parquet"
OUT = DATA_DIR / "clean" / "off_spain.parquet"


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()

    # One row per barcode: if a code appears twice, keep the most recently modified row.
    # `ingredients` is a JSON string (nested list); it is kept as-is for later parsing.
    con.sql(f"""
        COPY (
            SELECT
                code,
                product_name,
                brands,
                categories_tags,
                countries_tags,
                ingredients_text,
                ingredients_tags,
                ingredients_n,
                ingredients,
                nutriments,
                nutriscore_grade,
                nutriscore_score,
                nova_group,
                last_modified_t
            FROM '{RAW}'
            WHERE list_contains(countries_tags, 'en:spain')
              AND NOT coalesce(obsolete, false)
            QUALIFY row_number() OVER (PARTITION BY code ORDER BY last_modified_t DESC) = 1
        ) TO '{OUT}' (FORMAT parquet)
    """)

    # Short coverage report (full numbers go to docs/DATA_REPORT.md).
    print(con.sql(f"""
        SELECT
            count(*) AS products,
            round(100 * avg((ingredients IS NULL OR ingredients = '[]')::INT), 1) AS pct_missing_ingredients,
            round(100 * avg((categories_tags IS NULL OR len(categories_tags) = 0)::INT), 1) AS pct_missing_categories,
            round(100 * avg((nutriscore_grade IS NULL OR nutriscore_grade IN ('unknown', 'not-applicable'))::INT), 1) AS pct_missing_nutriscore
        FROM '{OUT}'
    """))
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    main()
