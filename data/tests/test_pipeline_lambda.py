"""Price-refresh workflow steps (data/pipeline_lambda.py) on a local DATA_DIR, with the downloads faked."""

import duckdb
import pandas as pd
import pytest

import commodity_prices
import hicp
import pipeline_lambda as pipe
import storage


def prices(months: int) -> pd.DataFrame:
    dates = pd.date_range("2024-01-01", periods=months, freq="MS")
    return pd.DataFrame({"date": dates, "commodity": "cocoa", "price": 1.0, "price_eur": 0.9})


def indices(months: int) -> pd.DataFrame:
    dates = pd.date_range("2024-01-01", periods=months, freq="MS")
    return pd.DataFrame({"date": dates, "geo": "ES", "coicop": "CP01185", "index": 100.0})


@pytest.fixture()
def lake(tmp_path, monkeypatch):
    """A local data lake with 12 live months; the fake downloads return `new_months` months."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    for name, df in {"commodity_prices": prices(12), "hicp": indices(12), "hicp_eu": indices(12)}.items():
        storage.write_parquet(df, storage.path("clean", f"{name}.parquet"))
    state = {"new_months": 13}
    monkeypatch.setattr(commodity_prices, "main",
                        lambda: storage.write_parquet(prices(state["new_months"]), commodity_prices.OUT))

    def fake_hicp():
        storage.write_parquet(indices(state["new_months"]), hicp.OUT)
        storage.write_parquet(indices(state["new_months"]), hicp.OUT_EU)

    monkeypatch.setattr(hicp, "main", fake_hicp)
    return state


def rows(name: str) -> int:
    return duckdb.sql(f"SELECT count(*) FROM '{storage.path('clean', name + '.parquet')}'").fetchone()[0]


def test_ingest_writes_to_staging_not_live(lake):
    pipe.handler({"step": "ingest", "run_id": "r1"}, None)
    assert rows("commodity_prices") == 12  # live untouched
    staged = storage.path("staging", "r1", "clean", "commodity_prices.parquet")
    assert duckdb.sql(f"SELECT count(*) FROM '{staged}'").fetchone()[0] == 13


def test_good_run_validates_and_publishes(lake):
    pipe.ingest("r1")
    result = pipe.validate("r1")
    assert result["valid"], result["problems"]
    pipe.publish("r1")
    assert rows("commodity_prices") == 13 and rows("hicp_eu") == 13
    athena = storage.path("tables", "hicp", "hicp.parquet")
    assert duckdb.sql(f"SELECT count(*) FROM '{athena}'").fetchone()[0] == 13


def test_partial_download_is_rejected(lake):
    lake["new_months"] = 6  # half the history: > 10% fewer rows and an older latest month
    pipe.ingest("r2")
    result = pipe.validate("r2")
    assert not result["valid"]
    assert any("fewer" in p for p in result["problems"])
    assert any("older" in p for p in result["problems"])


def test_missing_values_and_missing_table_are_rejected(lake, monkeypatch):
    def broken_hicp():  # writes hicp with a null index and never writes hicp_eu
        df = indices(13)
        df.loc[3, "index"] = None
        storage.write_parquet(df, hicp.OUT)

    monkeypatch.setattr(hicp, "main", broken_hicp)
    pipe.ingest("r3")
    problems = pipe.validate("r3")["problems"]
    assert "hicp_eu: not produced" in problems
    assert any(p.startswith("hicp: 1 missing values") for p in problems)


def test_old_missing_values_are_allowed(lake, monkeypatch):
    def old_gap():  # no EUR rate before 1971: price_eur empty for old rows only
        df = pd.concat([prices(13), pd.DataFrame({"date": [pd.Timestamp("1965-01-01")], "commodity": "cocoa",
                                                  "price": 1.0, "price_eur": [None]})])
        storage.write_parquet(df, commodity_prices.OUT)

    monkeypatch.setattr(commodity_prices, "main", old_gap)
    pipe.ingest("r5")
    result = pipe.validate("r5")
    assert result["valid"], result["problems"]


def test_first_run_without_live_data_is_valid(tmp_path, monkeypatch, lake):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "empty-lake"))
    pipe.ingest("r4")
    result = pipe.validate("r4")
    assert result["valid"], result["problems"]
