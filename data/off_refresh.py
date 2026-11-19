"""Weekly Open Food Facts refresh: the three product steps, published only if the new tables look right.

    run       off_spain.py -> ingredients.py -> exposure.py, writing to staging/off-<run_id>/ (live data untouched)
    validate  each staged table: exists, not empty, key columns present and filled, >= 90% of the live rows
    publish   staging -> clean/ + features/, and the Athena copies in tables/<name>/ (as infra/upload_data.sh does)

If validation fails, nothing is published and the script exits with an error, so the API keeps the last good
tables (never a new off_spain next to an old exposure). Same pattern as the price refresh (data/pipeline_lambda.py).

On AWS this is the ECS Fargate task of infra/stacks/refresh_stack.py (image: data/off.Dockerfile), with
DATA_DIR=s3://<bucket>. The 7.9 GB dump is never downloaded: DuckDB reads only the Spain rows and the
columns off_spain.py needs, straight from Hugging Face (OFF_SOURCE). It is too big for Lambda (15 min limit).

Run locally from the repo root (use a scratch folder, not your real ./data):
    DATA_DIR=./data-scratch WRITE_REPORT=0 python data/off_refresh.py
OFF_SOURCE can point to a local food.parquet instead of the remote file (e.g. for a quick test).
"""

import os
import sys
import time
import uuid

import exposure
import ingredients
import off_spain
import storage

OFF_URL = "https://huggingface.co/datasets/openfoodfacts/product-database/resolve/main/food.parquet"

# Table (path under DATA_DIR, without .parquet) -> columns that must exist. The FIRST one must never be empty;
# only true keys go first: many OFF fields are legitimately empty (no category, no nutrition, no ingredient text),
# and ingredient_commodity keeps unlinked / text-less ingredients on purpose (groupby with dropna=False).
TABLES = {
    "clean/off_spain": ["code", "ingredients", "categories_tags"],
    "clean/ingredients": ["code", "idx", "percent_estimate"],
    "clean/unique_ingredients": ["text", "n_products"],
    "features/exposure": ["code", "commodity", "exposure_pct"],
    "features/ingredient_commodity": ["n_rows", "text_norm", "commodity"],
}
ATHENA_TABLES = ["clean/off_spain", "features/exposure"]  # also copied to tables/<name>/ for the Glue crawler
MAX_SHRINK = 0.9  # a new table with < 90% of the live rows is suspicious (e.g. the remote read was cut short)


def staged(run_id: str, table: str) -> str:
    return storage.path("staging", f"off-{run_id}", f"{table}.parquet")


def live(table: str) -> str:
    return storage.path(f"{table}.parquet")


def run_steps(run_id: str):
    """Run the usual scripts, but read the remote dump and write every output to staging/off-<run_id>/."""
    off_spain.RAW = os.getenv("OFF_SOURCE", OFF_URL)
    off_spain.OUT = ingredients.CLEAN = exposure.PRODUCTS = staged(run_id, "clean/off_spain")
    ingredients.OUT = exposure.INGREDIENTS = staged(run_id, "clean/ingredients")
    ingredients.OUT_UNIQUE = staged(run_id, "clean/unique_ingredients")
    exposure.OUT = staged(run_id, "features/exposure")
    exposure.OUT_LINKS = staged(run_id, "features/ingredient_commodity")
    print(f"Source: {off_spain.RAW}", flush=True)

    for name, step in [("off_spain", off_spain), ("ingredients", ingredients), ("exposure", exposure)]:
        start = time.time()
        print(f"=== {name} ...", flush=True)
        step.main()
        print(f"=== {name} done in {time.time() - start:.0f} s", flush=True)


def row_count(con, file_path: str) -> int | None:
    """Rows in a Parquet file, or None if it doesn't exist (checked first: a failed read breaks the connection)."""
    if not con.sql(f"SELECT * FROM glob('{file_path}')").fetchall():
        return None
    return con.sql(f"SELECT count(*) FROM '{file_path}'").fetchone()[0]


def validate(run_id: str) -> list[str]:
    """Problems with the staged tables (empty list = OK to publish)."""
    con = storage.connect()
    problems = []
    for table, columns in TABLES.items():
        new_path = staged(run_id, table)
        rows = row_count(con, new_path)
        if rows is None:
            problems.append(f"{table}: not produced")
            continue
        if rows == 0:
            problems.append(f"{table}: empty")
            continue
        present = con.sql(f"SELECT * FROM '{new_path}' LIMIT 0").columns
        missing = [c for c in columns if c not in present]
        if missing:
            problems.append(f"{table}: missing columns {missing}")
        elif nulls := con.sql(f'SELECT count(*) - count("{columns[0]}") FROM \'{new_path}\'').fetchone()[0]:
            problems.append(f"{table}: {nulls:,} rows without {columns[0]}")
        live_rows = row_count(con, live(table))
        if live_rows and rows < MAX_SHRINK * live_rows:  # first run: nothing to compare with
            problems.append(f"{table}: {rows:,} rows vs {live_rows:,} live (> 10% fewer)")
        print(f"{table}: {rows:,} rows (live: {live_rows if live_rows is not None else 'none'})", flush=True)
    return problems


def publish(run_id: str):
    """Copy the validated tables over the live ones, and the Athena copies (tables/<name>/<name>.parquet)."""
    con = storage.connect()
    for table in TABLES:
        targets = [live(table)]
        if table in ATHENA_TABLES:
            name = table.split("/")[-1]
            targets.append(storage.path("tables", name, f"{name}.parquet"))
        for target in targets:
            storage.ensure_parent(target)
            con.sql(f"COPY (SELECT * FROM '{staged(run_id, table)}') TO '{target}' (FORMAT parquet)")
    print(f"Published {len(TABLES)} tables (+ {len(ATHENA_TABLES)} Athena copies)", flush=True)


def main(run_id: str | None = None) -> int:
    run_id = run_id or time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex[:6]  # unique per run
    start = time.time()
    run_steps(run_id)
    problems = validate(run_id)
    if problems:
        print("NOT PUBLISHED, the live tables are unchanged:\n  " + "\n  ".join(problems), file=sys.stderr, flush=True)
        return 1
    publish(run_id)
    print(f"Refresh {run_id} finished in {(time.time() - start) / 60:.1f} min", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
