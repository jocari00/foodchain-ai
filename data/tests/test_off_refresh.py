"""off_refresh.py: staged tables are published only when they pass validation. No network: run_steps is faked."""

from pathlib import Path

import duckdb
import pandas as pd
import pytest

import off_refresh
import storage

GOOD = {
    "clean/off_spain": pd.DataFrame({"code": ["1", "2"], "ingredients": ["[]", "[]"], "categories_tags": [["a"], ["b"]]}),
    "clean/ingredients": pd.DataFrame({"code": ["1", "2"], "idx": [0, 0], "percent_estimate": [50.0, 60.0]}),
    "clean/unique_ingredients": pd.DataFrame({"text": ["cacao", "azúcar"], "n_products": [1, 1]}),
    "features/exposure": pd.DataFrame({"code": ["1"], "commodity": ["cocoa"], "exposure_pct": [50.0]}),
    # Empty text / commodity are normal here (unlinked or text-less ingredients are kept on purpose).
    "features/ingredient_commodity": pd.DataFrame({"n_rows": [3, 1], "text_norm": ["cacao", None],
                                                   "commodity": ["cocoa", None]}),
}


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def write(path: str, df: pd.DataFrame):
    storage.ensure_parent(path)
    storage.write_parquet(df, path)


def fake_run(tables: dict):
    def run_steps(run_id):
        for table, df in tables.items():
            write(off_refresh.staged(run_id, table), df)
    return run_steps


def rows(path: Path) -> int:
    return duckdb.sql(f"SELECT count(*) FROM '{path}'").fetchone()[0]


def test_first_run_without_live_data_is_valid(data_dir):
    fake_run(GOOD)("t0")
    assert off_refresh.validate("t0") == []  # no live tables yet: nothing to compare with, no read errors


def test_good_run_publishes_live_tables_and_athena_copies(data_dir, monkeypatch):
    monkeypatch.setattr(off_refresh, "run_steps", fake_run(GOOD))
    assert off_refresh.main("t1") == 0
    for table in GOOD:
        assert rows(data_dir / f"{table}.parquet") == len(GOOD[table])
    assert rows(data_dir / "tables" / "off_spain" / "off_spain.parquet") == 2
    assert rows(data_dir / "tables" / "exposure" / "exposure.parquet") == 1


def test_shrunk_table_is_not_published_and_live_data_stays(data_dir, monkeypatch):
    big = pd.DataFrame({"code": [str(i) for i in range(100)], "ingredients": ["[]"] * 100,
                        "categories_tags": [["a"]] * 100})
    write(off_refresh.live("clean/off_spain"), big)
    monkeypatch.setattr(off_refresh, "run_steps", fake_run(GOOD))  # 2 rows vs 100 live
    assert off_refresh.main("t2") == 1
    assert rows(data_dir / "clean" / "off_spain.parquet") == 100
    assert not (data_dir / "features" / "exposure.parquet").exists()  # nothing else published either


@pytest.mark.parametrize("change, problem", [
    (lambda t: t.pop("features/exposure"), "features/exposure: not produced"),
    (lambda t: t.update({"features/exposure": GOOD["features/exposure"].iloc[0:0]}), "features/exposure: empty"),
    (lambda t: t.update({"clean/ingredients": GOOD["clean/ingredients"].drop(columns="percent_estimate")}),
     "clean/ingredients: missing columns ['percent_estimate']"),
    (lambda t: t.update({"clean/off_spain": GOOD["clean/off_spain"].assign(code=[None, "2"])}),
     "clean/off_spain: 1 rows without code"),
    (lambda t: t.update({"features/ingredient_commodity": GOOD["features/ingredient_commodity"].drop(columns="n_rows")}),
     "features/ingredient_commodity: missing columns ['n_rows']"),
])
def test_validation_catches_bad_tables(data_dir, change, problem):
    tables = dict(GOOD)
    change(tables)
    fake_run(tables)("t3")
    assert problem in off_refresh.validate("t3")


def test_staging_paths_follow_data_dir(monkeypatch):
    monkeypatch.setenv("DATA_DIR", "s3://bucket")
    assert off_refresh.staged("r1", "clean/off_spain") == "s3://bucket/staging/off-r1/clean/off_spain.parquet"
    assert off_refresh.live("features/exposure") == "s3://bucket/features/exposure.parquet"
