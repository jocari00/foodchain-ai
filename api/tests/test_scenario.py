"""Scenario endpoints on fixture data (tiny products/exposure Parquet + a hand-written pass-through model)."""

import json

import duckdb
import pytest
from fastapi.testclient import TestClient

from api import config, products
from api.main import app

# Cocoa model: 10% of a commodity change passes through in the same month, nothing after → +40% gives
# exp(0.1 * ln 1.4) - 1 = +3.42% for the category. Wheat model is not reliable.
MODELS = {
    "cocoa": {"commodity": "cocoa", "lags": 0, "intercept": 0.0, "b": [0.1], "r": 0.0, "f": 0.0,
              "reliable": True, "long_run_elasticity": 0.1},
    "wheat": {"commodity": "wheat", "lags": 0, "intercept": 0.0, "b": [-0.01], "r": 0.0, "f": 0.0,
              "reliable": False, "long_run_elasticity": -0.01},
}
CATEGORY_IMPACT = (1.4 ** 0.1 - 1) * 100


@pytest.fixture()
def client(tmp_path, monkeypatch):
    (tmp_path / "data" / "clean").mkdir(parents=True)
    (tmp_path / "data" / "features").mkdir()
    (tmp_path / "models" / "passthrough" / "artifacts").mkdir(parents=True)
    ing = '[{"id": "en:x", "text": "x", "percent": null, "percent_estimate": 100, "ingredients": null}]'
    duckdb.sql(f"""
        COPY (SELECT * FROM (VALUES
            ('bar',  [{{'lang': 'main', 'text': 'Dark bar'}}],     'B1', ['en:chocolates'], [{{'lang': 'main', 'text': 'x'}}], '{ing}', [], 'e', 4),
            ('milk', [{{'lang': 'main', 'text': 'Milk bar'}}],     'B2', ['en:chocolates'], [{{'lang': 'main', 'text': 'x'}}], '{ing}', [], 'e', 4),
            ('bisc', [{{'lang': 'main', 'text': 'Biscuit'}}],      'B3', ['en:biscuits'],   [{{'lang': 'main', 'text': 'x'}}], '{ing}', [], 'd', 4),
            ('bread',[{{'lang': 'main', 'text': 'Bread'}}],        'B4', ['en:breads'],     [{{'lang': 'main', 'text': 'x'}}], '{ing}', [], 'a', 3)
        ) t(code, product_name, brands, categories_tags, ingredients_text, ingredients, nutriments, nutriscore_grade, nova_group))
        TO '{tmp_path}/data/clean/off_spain.parquet' (FORMAT parquet)
    """)
    duckdb.sql(f"""
        COPY (SELECT * FROM (VALUES
            ('bar', 'cocoa', 60.0, 1.0, 2), ('milk', 'cocoa', 20.0, 0.0, 2), ('bisc', 'cocoa', 10.0, 0.0, 1),
            ('bisc', 'wheat', 50.0, 0.0, 1), ('bread', 'wheat', 70.0, 0.0, 1), ('milk', 'sugar', 0.5, 0.0, 1)
        ) t(code, commodity, exposure_pct, declared_share, n_ingredients))
        TO '{tmp_path}/data/features/exposure.parquet' (FORMAT parquet)
    """)
    (tmp_path / "models" / "passthrough" / "artifacts" / "passthrough.json").write_text(json.dumps(MODELS))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(config, "MODELS_DIR", str(tmp_path / "models"))
    products.reset()
    yield TestClient(app)
    products.reset()


def test_cocoa_scenario_scales_category_impact_by_relative_exposure(client):
    r = client.post("/scenario", json={"commodity": "cocoa", "shock_pct": 40}).json()
    cat = r["category"]
    assert cat["price_model_reliable"] is True
    assert cat["typical_exposure_pct"] == 40.0  # median of the two chocolates (60, 20)
    assert cat["impact_pct"] == pytest.approx(CATEGORY_IMPACT, abs=0.01)
    assert [p["code"] for p in r["products"]] == ["bar", "milk", "bisc"]  # by exposure
    by_code = {p["code"]: p["estimated_price_change_pct"] for p in r["products"]}
    assert by_code["bar"] == pytest.approx(CATEGORY_IMPACT * 60 / 40, abs=0.01)
    assert by_code["bisc"] == pytest.approx(CATEGORY_IMPACT * 10 / 40, abs=0.01)
    assert r["exposed_products"] == 3
    assert "per retail category" in r["note"]


def test_negative_shock_lowers_prices(client):
    r = client.post("/scenario", json={"commodity": "cocoa", "shock_pct": -30}).json()
    assert r["category"]["impact_pct"] < 0
    assert all(p["estimated_price_change_pct"] < 0 for p in r["products"])


def test_unreliable_model_gives_exposure_only(client):
    r = client.post("/scenario", json={"commodity": "wheat", "shock_pct": 40}).json()
    assert r["category"]["impact_pct"] is None
    assert [p["estimated_price_change_pct"] for p in r["products"]] == [None, None]
    assert [p["code"] for p in r["products"]] == ["bread", "bisc"]
    assert "No reliable pass-through model" in r["note"]


def test_min_exposure_filter_and_limit(client):
    r = client.post("/scenario", json={"commodity": "sugar", "shock_pct": 10}).json()
    assert r["exposed_products"] == 0 and r["products"] == []  # 0.5% is below the 1% floor
    r = client.post("/scenario", json={"commodity": "cocoa", "shock_pct": 10, "limit": 1}).json()
    assert len(r["products"]) == 1 and r["exposed_products"] == 3


def test_validation_and_unknown_commodity(client):
    assert client.post("/scenario", json={"commodity": "gold", "shock_pct": 10}).status_code == 404
    assert client.post("/scenario", json={"commodity": "cocoa", "shock_pct": 9999}).status_code == 422
    assert client.post("/scenario", json={"commodity": "cocoa", "shock_pct": 10, "horizon_months": 99}).status_code == 422


def test_commodities_list(client):
    c = {x["id"]: x for x in client.get("/commodities").json()["commodities"]}
    assert set(c) == {"cocoa", "coffee", "sugar", "wheat", "sunflower_oil"}
    assert c["cocoa"]["exposed_products"] == 3 and c["cocoa"]["price_model_reliable"] is True
    assert c["wheat"]["price_model_reliable"] is False and c["coffee"]["exposed_products"] == 0


def test_missing_model_file_means_not_reliable(client, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MODELS_DIR", str(tmp_path / "nowhere"))
    r = client.post("/scenario", json={"commodity": "cocoa", "shock_pct": 40}).json()
    assert r["category"]["impact_pct"] is None


def test_commodities_and_scenario_count_exposed_products_the_same_way(client):
    # The sugar fixture product has 0.5% sugar: below the 1% floor in both (v0 counted it in /commodities only).
    c = {x["id"]: x for x in client.get("/commodities").json()["commodities"]}
    for commodity in ("cocoa", "sugar"):
        r = client.post("/scenario", json={"commodity": commodity, "shock_pct": 10}).json()
        assert c[commodity]["exposed_products"] == r["exposed_products"]
    assert c["sugar"]["exposed_products"] == 0


def test_products_without_a_name_are_counted_but_not_listed(client):
    """QA-25: a product with no name in any language showed its barcode as the name; it still counts as exposed."""
    data = config.DATA_DIR
    ing = '[{"id": "en:x", "text": "x", "percent": null, "percent_estimate": 100, "ingredients": null}]'
    duckdb.sql(f"""
        COPY (SELECT * FROM read_parquet('{data}/clean/off_spain.parquet')
              UNION ALL SELECT '2033105693851', []::STRUCT(lang VARCHAR, text VARCHAR)[], NULL, ['en:chocolates'],
                               [{{'lang': 'main', 'text': 'x'}}], '{ing}', [], 'e', 4)
        TO '{data}/clean/off_spain2.parquet' (FORMAT parquet)
    """)
    duckdb.sql(f"""
        COPY (SELECT * FROM read_parquet('{data}/features/exposure.parquet')
              UNION ALL SELECT '2033105693851', 'cocoa', 90.0, 0.0, 1)
        TO '{data}/features/exposure2.parquet' (FORMAT parquet)
    """)
    import os
    os.replace(f"{data}/clean/off_spain2.parquet", f"{data}/clean/off_spain.parquet")
    os.replace(f"{data}/features/exposure2.parquet", f"{data}/features/exposure.parquet")
    products.reset()
    body = client.post("/scenario", json={"commodity": "cocoa", "shock_pct": 40}).json()
    assert body["exposed_products"] == 4                                   # bar, milk, bisc + the nameless one
    assert "2033105693851" not in [p["code"] for p in body["products"]]    # not shown with its barcode as a name
