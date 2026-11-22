"""Weekly Open Food Facts refresh: the three product steps, published only if the new tables look right.

    run       off_spain.py -> ingredients.py -> exposure.py, writing to staging/off-<run_id>/ (live data untouched)
    validate  each staged table: exists, not empty, key columns present and filled, >= 90% of the live rows
    publish   staging -> clean/ + features/, and the Athena copies in tables/<name>/ (as infra/upload_data.sh does)

If validation fails, nothing is published and the script exits with an error, so the API keeps the last good
tables (never a new off_spain next to an old exposure). Same pattern as the price refresh (data/pipeline_lambda.py).

On AWS this is the ECS Fargate task of infra/stacks/refresh_stack.py (image: data/off.Dockerfile), with
DATA_DIR=s3://<bucket>. It is too big for Lambda (15 min limit).

Getting the 7.9 GB dump (#107). Streaming it through DuckDB from AWS failed: Hugging Face answers 429 to AWS
addresses even with a token (DuckDB's HEAD requests don't carry it), and once with a UnicodeDecodeError. So:
1. download it with huggingface_hub.hf_hub_download (sends the token on every request, handles HF's Xet storage)
   to local disk (OFF_DOWNLOAD_DIR, default /tmp/off; the task has 30 GB), retried on 429 / 5xx;
2. once that dump has passed validation and been published, keep a copy in the data lake as the mirror:
   ${DATA_DIR}/raw/off/food.parquet (raw/ expires after 90 days), so the mirror always holds the last GOOD dump
   (a dump that validation refuses never replaces it). A failed mirror upload is logged, never fatal;
3. if Hugging Face still fails, read that mirror instead (a slightly older dump), and say so in the log;
4. with neither, the task fails with a clear message, publishes nothing and exits 2.
The token comes from HF_TOKEN (locally, from .env) or the HF_TOKEN key of the Secrets Manager secret named by
LLM_SECRET_NAME (the task definition only holds the secret's name). DuckDB then reads the local file (or the S3
mirror) and keeps only the Spain rows and the columns off_spain.py needs.

Run locally from the repo root (use a scratch folder, not your real ./data):
    DATA_DIR=./data-scratch WRITE_REPORT=0 python data/off_refresh.py
OFF_SOURCE can point to a local food.parquet instead of downloading it (e.g. for a quick test).
"""

import os
import sys
import time
import uuid

import duckdb

import exposure
import ingredients
import off_spain
import storage

HF_REPO, HF_FILE = "openfoodfacts/product-database", "food.parquet"  # a Hugging Face dataset
ATTEMPTS = 5
FIRST_WAIT_S, MAX_WAIT_S = 30, 480
# Only transient answers are retried: 429 and 5xx. A 403/404 (wrong path, no access) fails at once instead of after
# ~7.5 min of waiting (review on #93).
RETRYABLE = ("HTTP 429", "Too Many Requests", "HTTP 500", "HTTP 502", "HTTP 503", "HTTP 504")


class DumpUnavailable(Exception):
    """Neither Hugging Face nor the S3 mirror could provide the dump."""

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


def hf_token() -> str | None:
    """The Hugging Face read token: HF_TOKEN, else the HF_TOKEN key of the Secrets Manager secret LLM_SECRET_NAME.
    Never printed. None if there is none (anonymous download, which AWS addresses often get rate-limited on)."""
    if os.getenv("HF_TOKEN"):
        return os.environ["HF_TOKEN"]
    secret_name = os.getenv("LLM_SECRET_NAME")
    if not secret_name:
        return None
    import json

    import boto3  # in data/off.Dockerfile; only needed on AWS

    secret = boto3.client("secretsmanager").get_secret_value(SecretId=secret_name)["SecretString"]
    return json.loads(secret).get("HF_TOKEN") or None


def mirror_path() -> str:
    return storage.path("raw", "off", "food.parquet")


def retryable(e: Exception) -> bool:
    """HTTP 429 or 5xx, from huggingface_hub (status code on e.response) or DuckDB (in the message)."""
    status = getattr(getattr(e, "response", None), "status_code", None)
    if status is not None:
        return status == 429 or 500 <= status < 600
    return any(code in str(e) for code in RETRYABLE)


def with_retries(step, sleep=time.sleep):
    """Run `step()`, retrying on HTTP 429 / 5xx with exponential backoff. Other errors are raised at once."""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return step()
        except Exception as e:  # noqa: BLE001 (only 429/5xx are retried; anything else is raised as is)
            if attempt == ATTEMPTS or not retryable(e):
                raise
            wait = min(FIRST_WAIT_S * 2 ** (attempt - 1), MAX_WAIT_S)
            print(f"Download failed ({str(e)[:120]}); retry {attempt}/{ATTEMPTS - 1} in {wait} s", flush=True)
            sleep(wait)


def download_from_hf(sleep=time.sleep) -> str:
    """The dump on local disk, downloaded from Hugging Face with the token (if any)."""
    from huggingface_hub import hf_hub_download  # in data/off.Dockerfile

    token = hf_token()
    folder = os.getenv("OFF_DOWNLOAD_DIR", "/tmp/off")
    print(f"Downloading {HF_REPO}/{HF_FILE} from Hugging Face ({'with' if token else 'without'} a token) ...",
          flush=True)
    return with_retries(lambda: hf_hub_download(repo_id=HF_REPO, repo_type="dataset", filename=HF_FILE,
                                                token=token, local_dir=folder), sleep=sleep)


def upload_mirror(local: str):
    """Keep the fresh dump in the data lake as the fallback. Only on S3; a failure is logged, not fatal."""
    target = mirror_path()
    if not storage.is_s3(target):
        return
    try:
        import boto3

        bucket, key = target.removeprefix("s3://").split("/", 1)
        boto3.client("s3").upload_file(local, bucket, key)
        print(f"Mirror updated: {target}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"Mirror not updated ({e!r}); the refresh goes on", flush=True)


def mirror_exists() -> bool:
    con = storage.connect()
    return bool(con.sql(f"SELECT * FROM glob('{mirror_path()}')").fetchall())


# The dump downloaded in this run, if any: mirrored to S3 only after validation and publishing succeed.
downloaded: str | None = None


def fetch_dump(sleep=time.sleep) -> str:
    """Where off_spain reads the dump from: OFF_SOURCE, a fresh Hugging Face download, or the S3 mirror."""
    global downloaded
    downloaded = None
    if os.getenv("OFF_SOURCE"):
        return os.environ["OFF_SOURCE"]
    try:
        downloaded = download_from_hf(sleep=sleep)
        return downloaded
    except Exception as e:  # noqa: BLE001 (HF refused or failed: try the mirror)
        print(f"Hugging Face download failed: {str(e)[:200]}", flush=True)
        if mirror_exists():
            print(f"Using the S3 mirror instead (an older dump): {mirror_path()}", flush=True)
            return mirror_path()
        raise DumpUnavailable(f"Hugging Face failed ({str(e)[:150]}) and there is no mirror at {mirror_path()}")


def run_steps(run_id: str):
    """Run the usual scripts, but read the remote dump and write every output to staging/off-<run_id>/."""
    off_spain.RAW = fetch_dump()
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
    global downloaded
    downloaded = None  # set by fetch_dump() during this run only
    start = time.time()
    try:
        run_steps(run_id)
    except (DumpUnavailable, duckdb.HTTPException, duckdb.IOException) as e:
        print(f"FAILED, nothing published (the live tables are unchanged): could not get the Open Food Facts dump: "
              f"{str(e)[:300]}", file=sys.stderr, flush=True)
        return 2
    problems = validate(run_id)
    if problems:
        print("NOT PUBLISHED, the live tables are unchanged:\n  " + "\n  ".join(problems), file=sys.stderr, flush=True)
        return 1
    publish(run_id)
    if downloaded:  # only a dump that passed validation becomes the fallback mirror
        upload_mirror(downloaded)
    print(f"Refresh {run_id} finished in {(time.time() - start) / 60:.1f} min", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
