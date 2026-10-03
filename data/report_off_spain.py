"""Coverage numbers for the Spain subset → docs/DATA_REPORT.md.

Input:  ${DATA_DIR}/clean/off_spain.parquet (from data/off_spain.py)
Output: docs/DATA_REPORT.md

Run from the repo root: python data/report_off_spain.py
"""

import os
from datetime import date
from pathlib import Path

import duckdb
from dotenv import load_dotenv

load_dotenv()
DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))

CLEAN = DATA_DIR / "clean" / "off_spain.parquet"
REPORT = Path("docs/DATA_REPORT.md")

# OFF's ingredients_tags are normalized to its English taxonomy and include
# parent ingredients (cocoa-butter -> cocoa, wheat-flour -> wheat), so a few tags
# per commodity catch most derived ingredients. Extra tags cover derived
# ingredients that OFF does not file under the parent (see the commodity-mapping
# skill). This is a rough Week 1 count, not the ingredient linker.
COMMODITY_TAGS = {
    "cocoa": ["en:cocoa", "en:chocolate"],
    "coffee": ["en:coffee"],
    "sugar": ["en:sugar"],
    "wheat": ["en:wheat", "en:wheat-starch", "en:wheat-gluten"],
    "sunflower_oil": ["en:sunflower-oil"],
}

# Percentages live inside the `ingredients` JSON, at every nesting level.
# `percent` = declared on the label; `percent_estimate` = computed by OFF.
# JSONPath `$..x` collects the field from all levels.
HAS_INGREDIENTS = "(ingredients IS NOT NULL AND ingredients <> '[]')"
HAS_DECLARED = "list_count(json_extract(ingredients, '$..percent')::DOUBLE[]) > 0"
HAS_ESTIMATED = "list_count(json_extract(ingredients, '$..percent_estimate')::DOUBLE[]) > 0"


def pct(part, total):
    return f"{100 * part / total:.1f}%" if total else "n/a"


def main():
    con = duckdb.connect()
    con.sql(f"CREATE VIEW p AS SELECT * FROM '{CLEAN}'")

    total, with_ingr, declared, estimated, declared_or_estimated = con.sql(f"""
        SELECT
            count(*),
            count(*) FILTER ({HAS_INGREDIENTS}),
            count(*) FILTER ({HAS_INGREDIENTS} AND {HAS_DECLARED}),
            count(*) FILTER ({HAS_INGREDIENTS} AND {HAS_ESTIMATED}),
            count(*) FILTER ({HAS_INGREDIENTS} AND ({HAS_DECLARED} OR {HAS_ESTIMATED}))
        FROM p
    """).fetchone()

    commodity_rows = []
    for name, tags in COMMODITY_TAGS.items():
        n, n_declared = con.sql(
            f"""
            SELECT
                count(*),
                count(*) FILTER ({HAS_DECLARED})
            FROM p WHERE list_has_any(ingredients_tags, $tags)
            """,
            params={"tags": tags},
        ).fetchone()
        tag_list = ", ".join(f"`{t}`" for t in tags)
        commodity_rows.append((name, tag_list, n, n_declared))

    lines = [
        "# Data report",
        "",
        "## Open Food Facts — Spain subset",
        "",
        f"Generated {date.today()} by `data/report_off_spain.py` from `${{DATA_DIR}}/clean/off_spain.parquet`.",
        "Source: OFF Parquet export on Hugging Face (`openfoodfacts/product-database`, `food.parquet`),",
        "filtered to `countries_tags` containing `en:spain`, non-obsolete, deduplicated on `code`.",
        "",
        "| Metric | Products | % of all |",
        "|---|---|---|",
        f"| Products sold in Spain | {total:,} | 100% |",
        f"| With a parsed ingredient list | {with_ingr:,} | {pct(with_ingr, total)} |",
        f"| With ≥1 declared ingredient % (on the label) | {declared:,} | {pct(declared, total)} |",
        f"| With OFF-estimated ingredient % | {estimated:,} | {pct(estimated, total)} |",
        f"| With declared or estimated % | {declared_or_estimated:,} | {pct(declared_or_estimated, total)} |",
        "",
        "### Products containing each candidate commodity",
        "",
        "| Commodity | OFF tags (any of) | Products | % of all | With ≥1 declared % |",
        "|---|---|---|---|---|",
    ]
    for name, tag_list, n, n_declared in commodity_rows:
        lines.append(f"| {name} | {tag_list} | {n:,} | {pct(n, total)} | {n_declared:,} |")
    lines += [
        "",
        "### Notes",
        "",
        "- \"Declared %\" means at least one ingredient (any nesting level) has a percentage on the label;",
        "  it does not mean the commodity ingredient itself has a declared %.",
        "- `ingredients_with_specified_percent_n` in the dump is unreliable (0 for products that do declare %),",
        "  so percentages are read from the `ingredients` JSON instead.",
        "- Commodity counts use OFF's normalized `ingredients_tags` (which include parent ingredients).",
        "  They are an approximation for the Week 1 scope gate, not the output of the ingredient linker.",
        "  Ingredients OFF could not recognize are missed; ambiguous ones (\"vegetable oil\") are not counted.",
        "- Deliberately not counted: `en:added-sugar` (a group that includes glucose syrup, dextrose…),",
        "  `en:sunflower-lecithin` (not oil), bare `en:sunflower` (oil or seeds?), `en:buckwheat` (not wheat).",
        "",
    ]

    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
