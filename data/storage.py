"""Where data lives: local folder or S3, chosen by the DATA_DIR env var.

    DATA_DIR=./data               (default) local files
    DATA_DIR=s3://my-bucket       S3 data lake (AWS credentials from the usual chain: env, profile, IAM role)

Paths are plain strings joined with "/" (pathlib would turn "s3://b" into "s3:/b").
DuckDB reads and writes both; for S3 it needs the httpfs extension, which `connect()` loads.
"""

import os
from pathlib import Path

import duckdb
import pandas as pd
from dotenv import load_dotenv

load_dotenv()


def data_dir() -> str:
    """DATA_DIR without a trailing slash. Read at call time so tests can change it."""
    return os.getenv("DATA_DIR", "./data").rstrip("/")


def is_s3(path: str | None = None) -> bool:
    return (path or data_dir()).startswith("s3://")


def path(*parts: str) -> str:
    """path("clean", "hicp.parquet") -> "./data/clean/hicp.parquet" or "s3://bucket/clean/hicp.parquet"."""
    return "/".join([data_dir(), *[p.strip("/") for p in parts]])


def ensure_parent(file_path: str):
    """Create the parent folder for a local file. S3 has no folders, so nothing to do there."""
    if not is_s3(file_path):
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)


def connect() -> duckdb.DuckDBPyConnection:
    """A DuckDB connection that can read and write DATA_DIR (local or S3).
    If HF_TOKEN is set, hf:// reads are authenticated (Hugging Face rate-limits anonymous downloads, #88)."""
    con = duckdb.connect()
    if is_s3():
        con.sql("INSTALL httpfs; LOAD httpfs;")
        con.sql("CREATE SECRET IF NOT EXISTS s3_data (TYPE s3, PROVIDER credential_chain)")
    token = os.getenv("HF_TOKEN")
    if token:
        con.sql(f"CREATE SECRET IF NOT EXISTS hf_read (TYPE huggingface, TOKEN '{token.replace(chr(39), '')}')")
    return con


def write_parquet(df: pd.DataFrame, file_path: str, con: duckdb.DuckDBPyConnection | None = None):
    """Write a DataFrame to a local or S3 Parquet file (via DuckDB, so no pyarrow needed)."""
    con = con or connect()
    ensure_parent(file_path)
    con.register("_to_write", df)
    con.sql(f"COPY _to_write TO '{file_path}' (FORMAT parquet)")
    con.unregister("_to_write")
