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


# --- #88: Hugging Face token + retries ------------------------------------------------------------------------

import duckdb  # noqa: E402


def test_retries_429_with_backoff_then_succeeds():
    calls, waits = [], []

    def flaky():
        calls.append(1)
        if len(calls) <= 2:
            raise duckdb.HTTPException("HTTP Error: HTTP GET error on 'hf://…' (HTTP 429 Too Many Requests)")
        return "ok"
    assert off_refresh.with_retries(flaky, sleep=waits.append) == "ok"
    assert len(calls) == 3 and waits == [30, 60]


def test_gives_up_after_five_attempts_and_other_errors_fail_at_once():
    waits = []

    def always_429():
        raise duckdb.HTTPException("HTTP 429 Too Many Requests")
    with pytest.raises(duckdb.HTTPException):
        off_refresh.with_retries(always_429, sleep=waits.append)
    assert waits == [30, 60, 120, 240]  # 5 attempts, waits capped at 8 min

    def broken_query():
        raise duckdb.IOException("No files found that match the pattern")
    waits.clear()
    with pytest.raises(duckdb.IOException):
        off_refresh.with_retries(broken_query, sleep=waits.append)
    assert waits == []


def test_main_fails_clearly_with_exit_2_and_publishes_nothing(data_dir, monkeypatch, capsys):
    def rate_limited(run_id):
        raise duckdb.HTTPException("HTTP 429 Too Many Requests")
    monkeypatch.setattr(off_refresh, "run_steps", rate_limited)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    assert off_refresh.main("t9") == 2
    err = capsys.readouterr().err
    assert "nothing published" in err and "token" in err
    assert not (data_dir / "clean").exists()


def test_source_prefers_off_source_then_token_then_public_url(monkeypatch):
    monkeypatch.setenv("OFF_SOURCE", "/tmp/food.parquet")
    assert off_refresh.source() == "/tmp/food.parquet"
    monkeypatch.delenv("OFF_SOURCE")
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("LLM_SECRET_NAME", raising=False)
    assert off_refresh.source() == off_refresh.OFF_URL  # anonymous
    monkeypatch.setenv("HF_TOKEN", "hf_test")
    assert off_refresh.source() == off_refresh.OFF_HF


def test_token_from_the_secrets_manager_secret(monkeypatch):
    import json
    import sys
    import types

    class FakeClient:
        def get_secret_value(self, SecretId):
            assert SecretId == "foodchain/llm-api-keys"
            return {"SecretString": json.dumps({"GROQ_API_KEY": "x", "HF_TOKEN": "hf_from_secret"})}
    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=lambda name: FakeClient()))
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.setenv("LLM_SECRET_NAME", "foodchain/llm-api-keys")
    assert off_refresh.hf_token() == "hf_from_secret"


def test_storage_connection_gets_a_huggingface_secret_only_with_a_token(monkeypatch):
    import storage
    monkeypatch.setenv("DATA_DIR", "./data")
    monkeypatch.delenv("HF_TOKEN", raising=False)
    assert storage.connect().sql("SELECT count(*) FROM duckdb_secrets() WHERE type = 'huggingface'").fetchone()[0] == 0
    monkeypatch.setenv("HF_TOKEN", "hf_test")
    assert storage.connect().sql("SELECT count(*) FROM duckdb_secrets() WHERE type = 'huggingface'").fetchone()[0] == 1


@pytest.mark.parametrize("message, retried", [
    ("HTTP Error: HTTP GET error on 'hf://…' (HTTP 429 Too Many Requests)", True),
    ("HTTP Error: HTTP GET error on 'https://…' (HTTP 503 Service Unavailable)", True),
    ("HTTP Error: HTTP GET error on 'hf://…' (HTTP 404 Not Found)", False),
    ("HTTP Error: HTTP GET error on 'hf://…' (HTTP 403 Forbidden)", False),
])
def test_only_429_and_5xx_are_retried(message, retried):
    waits = []

    def fail():
        raise duckdb.HTTPException(message)
    with pytest.raises(duckdb.HTTPException):
        off_refresh.with_retries(fail, sleep=waits.append)
    assert (waits == [30, 60, 120, 240]) is retried and (waits == []) is (not retried)
