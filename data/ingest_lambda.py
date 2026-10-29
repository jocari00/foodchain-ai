"""Monthly price ingestion on AWS Lambda (EventBridge rule, day 20 of each month): World Bank commodity prices and
Eurostat HICP → the S3 data lake. The same scripts as locally, run with DATA_DIR=s3://<bucket>.

On Lambda the filesystem is read-only, so docs/DATA_REPORT.md is not updated (WRITE_REPORT=0, set in the image).
Each table is also copied to tables/<name>/ so Athena (Glue crawler) sees one table per folder.
"""

import commodity_prices
import hicp
import storage

ATHENA_TABLES = ["commodity_prices", "hicp", "hicp_eu"]


def copy_for_athena(names: list[str]):
    con = storage.connect()
    for name in names:
        storage.ensure_parent(storage.path("tables", name, name + ".parquet"))  # local runs; nothing to do on S3
        con.sql(f"COPY (SELECT * FROM '{storage.path('clean', name + '.parquet')}') "
                f"TO '{storage.path('tables', name, name + '.parquet')}' (FORMAT parquet)")


def handler(event, context):
    commodity_prices.main()
    hicp.main()
    copy_for_athena(ATHENA_TABLES)
    return {"status": "ok", "tables": ATHENA_TABLES}
