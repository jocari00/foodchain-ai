"""Radar, backtest and risk endpoints on fixture data (the scenario fixture + prices, HICP, backtest, C4 model)."""

import json

import duckdb
import pytest

from api import radar
from api.tests.test_scenario import client as scenario_client  # noqa: F401 (pytest fixture)


@pytest.fixture()
def client(scenario_client, tmp_path):  # noqa: F811
    data, models = tmp_path / "data", tmp_path / "models"
    # 14 months of cocoa prices: 2.0 EUR/kg rising by 0.1 a month; wheat flat. One cocoa row has no EUR price.
    duckdb.sql(f"""
        COPY (
            SELECT d::DATE AS date, c AS commodity, TRUE AS is_main, 'EUR/kg' AS unit_eur,
                   CASE WHEN c = 'cocoa' THEN 2.0 + 0.1 * i ELSE 300.0 END AS price_eur
            FROM range(14) r(i), (VALUES ('cocoa'), ('wheat')) t(c),
                 LATERAL (SELECT DATE '2025-01-01' + INTERVAL (i) MONTH AS d)
            UNION ALL SELECT DATE '1965-01-01', 'cocoa', TRUE, 'EUR/kg', NULL
        ) TO '{data}/clean/commodity_prices.parquet' (FORMAT parquet)
    """)
    duckdb.sql(f"""
        COPY (SELECT DATE '2025-01-01' + INTERVAL (i) MONTH AS date, 'ES' AS geo, 'CP01185' AS coicop,
                     100.0 + i AS "index"
              FROM range(14) r(i)) TO '{data}/clean/hicp.parquet' (FORMAT parquet)
    """)
    duckdb.sql(f"""
        COPY (SELECT * FROM (VALUES
            (DATE '2025-06-01', 'cocoa', 0.01, 0.005, 1.01, 1.005),
            (DATE '2025-07-01', 'cocoa', 0.02, 0.010, 1.03, 1.015),
            (DATE '2025-08-01', 'cocoa', NULL, NULL, NULL, NULL)
        ) t(date, commodity, actual_change, predicted_change, actual_index, simulated_index))
        TO '{models}/passthrough/artifacts/backtest.parquet' (FORMAT parquet)
    """)
    (models / "shock_detector" / "artifacts").mkdir(parents=True)
    (models / "shock_detector" / "artifacts" / "model.json").write_text(json.dumps({
        "forecast_bad_harvest_probability": {"CIV 2025": 0.21, "GHA 2025": 0.588},
        "auc": {"model": 0.70, "climatology": 0.49},
        "coefficients_standardised": {"rain_prev": 0.8},
    }))
    for cached in (radar.radar, radar.backtest, radar.risk):
        cached.cache_clear()
    yield scenario_client
    for cached in (radar.radar, radar.backtest, radar.risk):
        cached.cache_clear()


def test_radar_reports_latest_price_and_changes(client):
    r = client.get("/radar").json()
    assert r["as_of"] == "2026-02"
    cocoa = next(c for c in r["commodities"] if c["id"] == "cocoa")
    price = cocoa["price"]
    assert price["latest_month"] == "2026-02" and price["value"] == pytest.approx(3.3)
    assert price["change_1m_pct"] == pytest.approx((3.3 / 3.2 - 1) * 100, abs=0.1)
    assert price["change_12m_pct"] == pytest.approx((3.3 / 2.1 - 1) * 100, abs=0.1)
    assert len(price["history"]) == 14  # the 1965 row without a EUR price is left out
    assert cocoa["retail"]["code"] == "CP01185" and cocoa["retail"]["change_12m_pct"] == pytest.approx(
        (113 / 101 - 1) * 100, abs=0.1)
    assert cocoa["exposed_products"] == 3 and cocoa["price_model_reliable"] is True
    assert {c["iso3"] for c in cocoa["supply_risk"]} == {"CIV", "GHA"}
    wheat = next(c for c in r["commodities"] if c["id"] == "wheat")
    assert wheat["price"]["change_12m_pct"] == 0.0 and wheat["supply_risk"] is None
    assert {c["id"] for c in r["commodities"]} == {"cocoa", "wheat"}  # no prices → not on the radar


def test_backtest_rebases_everything_to_100_before_the_test(client):
    r = client.get("/commodities/cocoa/backtest").json()
    assert r["months"][0] == {"date": "2025-05", "actual": 100.0, "model": 100.0, "world": 100.0}
    assert r["months"][2]["actual"] == 103.0 and r["months"][2]["model"] == 101.5
    assert r["through"] == "2025-07"  # the last month has no simulation yet
    assert r["actual_change_pct"] == 3.0 and r["model_change_pct"] == 1.5
    assert r["world_change_pct"] == pytest.approx((2.6 / 2.4 - 1) * 100, abs=0.1)


def test_backtest_unknown_commodity_is_404_and_missing_backtest_is_empty(client):
    assert client.get("/commodities/gold/backtest").status_code == 404
    assert client.get("/commodities/wheat/backtest").json()["months"] == []


def test_risk_lists_producers_with_coordinates(client):
    r = client.get("/risk").json()
    ghana = next(c for c in r["countries"] if c["iso3"] == "GHA")
    assert ghana["bad_harvest_probability"] == 0.588 and ghana["name"] == "Ghana" and ghana["lat"] is not None
    assert r["model"]["auc"] == 0.7 and r["model"]["baselines_auc"] == {"climatology": 0.49}


def test_product_exposure_scales_the_category_impact(client):
    r = client.get("/products/bar/exposure?shock_pct=40").json()
    cocoa = r["commodities"][0]
    assert cocoa["commodity"] == "cocoa" and cocoa["exposure_pct"] == 60.0
    # same method as /scenario: category impact (10% pass-through of +40%) × 60 / typical 40
    assert cocoa["estimated_price_change_pct"] == pytest.approx((1.4 ** 0.1 - 1) * 100 * 60 / 40, abs=0.01)
    bread = client.get("/products/bread/exposure").json()["commodities"][0]
    assert bread["commodity"] == "wheat" and bread["estimated_price_change_pct"] is None  # model not reliable
    assert client.get("/products/nope/exposure").status_code == 404


def test_garbled_list_that_names_a_commodity_is_flagged_unreadable():
    # QA2-19: data/exposure.py hides a list it can't read; the page must not then claim "no cocoa found".
    import duckdb
    from api import radar
    con = duckdb.connect()
    con.sql("""CREATE TABLE products AS SELECT * FROM (VALUES
        ('choc', '[{"text": "Energia Grasas", "id": null}, {"text": "x", "id": null, "ingredients": [{"text": "manteca de cacao", "id": null}]}]'),
        ('salt', '[{"text": "sal marina", "id": "en:sea-salt"}]'),
        ('bad',  'not json'),
        ('none', NULL)) t(code, ingredients)""")
    assert radar._mentions_a_commodity(con, "choc")       # nested "manteca de cacao" → cocoa
    assert not radar._mentions_a_commodity(con, "salt")   # really nothing we track
    assert not radar._mentions_a_commodity(con, "bad") and not radar._mentions_a_commodity(con, "none")


def test_product_with_exposure_is_not_unreadable(client):
    assert client.get("/products/bar/exposure").json()["unreadable"] is False
