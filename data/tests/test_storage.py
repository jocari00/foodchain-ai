"""storage.py path handling and local IO. No AWS needed: S3 paths are only built, never opened."""

import duckdb
import pandas as pd
import pytest

import storage


@pytest.fixture()
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path) + "/")  # trailing slash on purpose
    return tmp_path


def test_local_paths(local):
    assert storage.path("clean", "hicp.parquet") == f"{local}/clean/hicp.parquet"
    assert not storage.is_s3()


def test_s3_paths_keep_double_slash(monkeypatch):
    monkeypatch.setenv("DATA_DIR", "s3://foodchain-data/")
    assert storage.path("clean", "hicp.parquet") == "s3://foodchain-data/clean/hicp.parquet"
    assert storage.path("/raw/", "off", "food.parquet") == "s3://foodchain-data/raw/off/food.parquet"
    assert storage.is_s3()


def test_default_is_local_data_folder(monkeypatch):
    monkeypatch.delenv("DATA_DIR", raising=False)
    assert storage.path("clean", "x.parquet") == "./data/clean/x.parquet"


def test_ensure_parent_creates_local_folders_only(local):
    storage.ensure_parent(storage.path("clean", "deep", "x.parquet"))
    assert (local / "clean" / "deep").is_dir()
    storage.ensure_parent("s3://bucket/clean/x.parquet")  # must not create a local "s3:" folder
    assert not (local / "s3:").exists()


def test_local_connection_does_not_need_httpfs(local):
    con = storage.connect()
    loaded = con.sql("SELECT count(*) FROM duckdb_extensions() WHERE extension_name = 'httpfs' AND loaded").fetchone()[0]
    assert loaded == 0


def test_write_parquet_round_trip(local):
    df = pd.DataFrame({"commodity": ["cocoa", "sugar"], "price": [9.85, 0.32]})
    out = storage.path("clean", "new", "prices.parquet")
    storage.write_parquet(df, out)
    back = duckdb.sql(f"SELECT * FROM '{out}' ORDER BY commodity").df()
    pd.testing.assert_frame_equal(back, df)
