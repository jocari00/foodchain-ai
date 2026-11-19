"""Steps of the price-refresh workflow (AWS Step Functions, infra/stacks/pipeline_stack.py): one Lambda, three steps.

    ingest    World Bank + Eurostat → staging/<run_id>/clean/   (the live data is not touched)
    validate  staged tables vs the live ones in clean/: not empty, expected columns, no missing dates or values,
              not much smaller, not older. Returns {"valid": bool, "problems": [...]}
    publish   staging → clean/ and tables/<name>/ (Athena). Only runs if validate passed

If anything fails, the workflow stops before publish, so the website keeps serving the last good version, and an
SNS alert is sent. Same image as data/ingest_lambda.py (data/Dockerfile), with CMD pipeline_lambda.handler.

Event: {"step": "ingest" | "validate" | "publish", "run_id": "<Step Functions execution name>"}.
Locally (DATA_DIR=./data):  python data/pipeline_lambda.py   runs the three steps in order.
"""

import os
import sys
import uuid

import commodity_prices
import hicp
import storage

# Table → columns that must be present and never null. (hicp_eu is also checked against the live copy.)
TABLES = {
    "commodity_prices": ["date", "commodity", "price", "price_eur"],
    "hicp": ["date", "geo", "coicop", "index"],
    "hicp_eu": ["date", "geo", "coicop", "index"],
}
MAX_SHRINK = 0.9  # a new table with < 90% of the live rows is suspicious (a source returned partial data)
# Values must be complete from here on: the retail indices (and so the models) start in Dec 2014. Older rows can be
# empty on purpose, e.g. price_eur before 1971 (no EUR/USD rate; docs/DATA_REPORT.md → "Commodity prices").
COMPLETE_SINCE = "2014-12-01"


def staging(run_id: str, *parts: str) -> str:
    return storage.path("staging", run_id, *parts)


def ingest(run_id: str) -> dict:
    """Run the usual scripts, but write to staging/<run_id>/clean/ instead of clean/."""
    commodity_prices.OUT = staging(run_id, "clean", "commodity_prices.parquet")
    hicp.OUT = staging(run_id, "clean", "hicp.parquet")
    hicp.OUT_EU = staging(run_id, "clean", "hicp_eu.parquet")
    commodity_prices.main()
    hicp.main()
    return {"run_id": run_id, "staged": list(TABLES)}


def table_stats(con, file_path: str, columns: list[str]) -> dict | None:
    """Rows, latest date, nulls in the key columns and missing columns; None if the file doesn't exist."""
    # Check first: a failed read would abort the connection's transaction for every later query.
    if not con.sql(f"SELECT * FROM glob('{file_path}')").fetchall():
        return None
    present = con.sql(f"SELECT * FROM '{file_path}' LIMIT 0").columns
    missing = [c for c in columns if c not in present]
    checked = [c for c in columns if c in present]
    recent = f"date >= DATE '{COMPLETE_SINCE}'" if "date" in present else "true"
    nulls = " + ".join(f'count(*) FILTER ({recent}) - count("{c}") FILTER ({recent})' for c in checked) or "0"
    latest = "max(date)" if "date" in present else "NULL"
    rows, latest, null_count = con.sql(f"SELECT count(*), {latest}, {nulls} FROM '{file_path}'").fetchone()
    return {"rows": rows, "latest": str(latest)[:10] if latest else None, "nulls": int(null_count),
            "missing_columns": missing}


def validate(run_id: str) -> dict:
    con = storage.connect()
    problems, summary = [], {}
    for name, columns in TABLES.items():
        new = table_stats(con, staging(run_id, "clean", f"{name}.parquet"), columns)
        live = table_stats(con, storage.path("clean", f"{name}.parquet"), columns)
        summary[name] = {"new": new, "live": live}
        if new is None:
            problems.append(f"{name}: not produced")
            continue
        if new["rows"] == 0:
            problems.append(f"{name}: empty")
        if new["missing_columns"]:
            problems.append(f"{name}: missing columns {new['missing_columns']}")
        if new["nulls"]:
            problems.append(f"{name}: {new['nulls']} missing values in {columns} since {COMPLETE_SINCE[:7]}")
        if live:  # first run: nothing to compare with
            if new["rows"] < MAX_SHRINK * live["rows"]:
                problems.append(f"{name}: {new['rows']:,} rows vs {live['rows']:,} live (> 10% fewer)")
            if live["latest"] and (new["latest"] or "") < live["latest"]:
                problems.append(f"{name}: latest month {new['latest']} is older than live {live['latest']}")
    return {"run_id": run_id, "valid": not problems, "problems": problems, "summary": summary}


def publish(run_id: str) -> dict:
    """Copy the validated tables over the live ones (clean/) and the Athena copies (tables/<name>/)."""
    con = storage.connect()
    for name in TABLES:
        source = staging(run_id, "clean", f"{name}.parquet")
        for target in (storage.path("clean", f"{name}.parquet"), storage.path("tables", name, f"{name}.parquet")):
            storage.ensure_parent(target)
            con.sql(f"COPY (SELECT * FROM '{source}') TO '{target}' (FORMAT parquet)")
    return {"run_id": run_id, "published": list(TABLES)}


STEPS = {"ingest": ingest, "validate": validate, "publish": publish}


def handler(event, context):
    return STEPS[event["step"]](event["run_id"])


if __name__ == "__main__":
    run = sys.argv[1] if len(sys.argv) > 1 else f"local-{uuid.uuid4().hex[:8]}"
    print(ingest(run))
    result = validate(run)
    print(result)
    if result["valid"]:
        print(publish(run))
    else:
        print("Not published: the live data is unchanged.", file=sys.stderr)
        sys.exit(os.EX_DATAERR)
