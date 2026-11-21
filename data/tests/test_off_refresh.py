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

import sys  # noqa: E402
import types  # noqa: E402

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
    assert "nothing published" in err and "429" in err
    assert not (data_dir / "clean").exists()


class FakeHTTPError(Exception):
    """Like huggingface_hub's HfHubHTTPError: the status code is on e.response."""
    def __init__(self, status):
        super().__init__(f"{status} Client Error")
        self.response = types.SimpleNamespace(status_code=status)


def fake_hf(monkeypatch, outcomes, local="/tmp/off/food.parquet"):
    """Replace huggingface_hub.hf_hub_download: each call takes the next outcome (an exception or 'ok')."""
    calls = []

    def hf_hub_download(**kwargs):
        calls.append(kwargs)
        outcome = outcomes[min(len(calls), len(outcomes)) - 1]
        if isinstance(outcome, Exception):
            raise outcome
        return local
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(hf_hub_download=hf_hub_download))
    return calls


def test_off_source_is_used_as_is(monkeypatch):
    monkeypatch.setenv("OFF_SOURCE", "/tmp/food.parquet")
    assert off_refresh.fetch_dump() == "/tmp/food.parquet"


def test_downloads_from_hf_with_the_token_and_retries_429(monkeypatch, data_dir):
    monkeypatch.delenv("OFF_SOURCE", raising=False)
    monkeypatch.setenv("HF_TOKEN", "hf_test")
    calls = fake_hf(monkeypatch, [FakeHTTPError(429), "ok"])
    waits = []
    assert off_refresh.fetch_dump(sleep=waits.append) == "/tmp/off/food.parquet"
    assert len(calls) == 2 and waits == [30]
    expected = {"repo_id": "openfoodfacts/product-database", "repo_type": "dataset", "filename": "food.parquet",
                "token": "hf_test"}
    assert expected.items() <= calls[0].items()


def test_hf_failure_falls_back_to_the_mirror(monkeypatch, data_dir, capsys):
    monkeypatch.delenv("OFF_SOURCE", raising=False)
    monkeypatch.setenv("HF_TOKEN", "hf_test")
    fake_hf(monkeypatch, [FakeHTTPError(429)])  # every attempt: 429
    mirror = data_dir / "raw" / "off" / "food.parquet"
    mirror.parent.mkdir(parents=True)
    mirror.write_bytes(b"PAR1")
    assert off_refresh.fetch_dump(sleep=lambda s: None) == str(mirror)
    assert "Using the S3 mirror instead" in capsys.readouterr().out


def test_hf_failure_without_a_mirror_is_dump_unavailable(monkeypatch, data_dir):
    monkeypatch.delenv("OFF_SOURCE", raising=False)
    fake_hf(monkeypatch, [FakeHTTPError(404)])  # not retried
    with pytest.raises(off_refresh.DumpUnavailable, match="no mirror"):
        off_refresh.fetch_dump(sleep=lambda s: None)


def test_main_reports_dump_unavailable_with_exit_2(monkeypatch, data_dir, capsys):
    def unavailable():
        raise off_refresh.DumpUnavailable("Hugging Face failed (429) and there is no mirror")
    monkeypatch.setattr(off_refresh, "fetch_dump", unavailable)
    assert off_refresh.main("t10") == 2
    assert "nothing published" in capsys.readouterr().err
    assert not (data_dir / "clean").exists()


def test_successful_download_updates_the_s3_mirror(monkeypatch):
    uploads = []

    class FakeS3:
        def upload_file(self, local, bucket, key):
            uploads.append((local, bucket, key))
    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=lambda name: FakeS3()))
    monkeypatch.setenv("DATA_DIR", "s3://foodchain-bucket")
    off_refresh.upload_mirror("/tmp/off/food.parquet")
    assert uploads == [("/tmp/off/food.parquet", "foodchain-bucket", "raw/off/food.parquet")]


def test_mirror_upload_failure_is_not_fatal(monkeypatch, capsys):
    class BrokenS3:
        def upload_file(self, *a):
            raise RuntimeError("AccessDenied")
    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=lambda name: BrokenS3()))
    monkeypatch.setenv("DATA_DIR", "s3://foodchain-bucket")
    off_refresh.upload_mirror("/tmp/off/food.parquet")  # no exception
    assert "Mirror not updated" in capsys.readouterr().out


def test_retryable_status_codes():
    assert off_refresh.retryable(FakeHTTPError(429)) and off_refresh.retryable(FakeHTTPError(503))
    assert not off_refresh.retryable(FakeHTTPError(404)) and not off_refresh.retryable(FakeHTTPError(403))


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


def test_mirror_is_updated_only_after_validation_passes(data_dir, monkeypatch):
    mirrored = []
    monkeypatch.setattr(off_refresh, "upload_mirror", mirrored.append)

    def run_with_download(tables):
        def run_steps(run_id):
            off_refresh.downloaded = "/tmp/off/food.parquet"  # as fetch_dump() does after a download
            fake_run(tables)(run_id)
        return run_steps

    # a dump that validation refuses (shrunk vs live) never becomes the mirror
    big = pd.DataFrame({"code": [str(i) for i in range(100)], "ingredients": ["[]"] * 100,
                        "categories_tags": [["a"]] * 100})
    write(off_refresh.live("clean/off_spain"), big)
    monkeypatch.setattr(off_refresh, "run_steps", run_with_download(GOOD))
    assert off_refresh.main("t11") == 1
    assert mirrored == []

    # a dump that passes validation and gets published does
    (data_dir / "clean" / "off_spain.parquet").unlink()
    assert off_refresh.main("t12") == 0
    assert mirrored == ["/tmp/off/food.parquet"]


def test_fetch_dump_does_not_upload_the_mirror_itself(monkeypatch, data_dir):
    monkeypatch.delenv("OFF_SOURCE", raising=False)
    fake_hf(monkeypatch, ["ok"])
    monkeypatch.setattr(off_refresh, "upload_mirror", lambda local: pytest.fail("mirror before validation"))
    assert off_refresh.fetch_dump(sleep=lambda s: None) == "/tmp/off/food.parquet"
    assert off_refresh.downloaded == "/tmp/off/food.parquet"
