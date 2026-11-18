"""Weekly Open Food Facts refresh: the three product steps in one run.

    off_spain.py  ->  ingredients.py  ->  exposure.py

On AWS this is the ECS Fargate task of infra/stacks/refresh_stack.py (image: data/off.Dockerfile), with
DATA_DIR=s3://<bucket>. The 7.9 GB dump is never downloaded: DuckDB reads only the Spain rows and the
columns off_spain.py needs, straight from Hugging Face (OFF_SOURCE). It is too big for Lambda (15 min limit).

Run locally from the repo root (use a scratch folder, not your real ./data):
    DATA_DIR=./data-scratch WRITE_REPORT=0 python data/off_refresh.py
OFF_SOURCE can point to a local food.parquet instead of the remote file (e.g. for a quick test).
"""

import os
import time

import exposure
import ingredients
import off_spain

OFF_URL = "https://huggingface.co/datasets/openfoodfacts/product-database/resolve/main/food.parquet"


def main():
    # off_spain.py reads ${DATA_DIR}/raw/off/food.parquet by default; here it reads the remote dump directly.
    off_spain.RAW = os.getenv("OFF_SOURCE", OFF_URL)
    print(f"Source: {off_spain.RAW}", flush=True)

    total = time.time()
    for name, step in [("off_spain", off_spain), ("ingredients", ingredients), ("exposure", exposure)]:
        start = time.time()
        print(f"=== {name} ...", flush=True)
        step.main()
        print(f"=== {name} done in {time.time() - start:.0f} s", flush=True)
    print(f"Refresh finished in {(time.time() - total) / 60:.1f} min", flush=True)


if __name__ == "__main__":
    main()
