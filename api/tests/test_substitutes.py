"""GET /products/{code}/substitutes on a fixture Parquet: 12 chocolates with cocoa exposure 70% → 15%."""

import duckdb
import pytest
from fastapi.testclient import TestClient

from api import config, products
from api.agent import tools
from api.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    (tmp_path / "clean").mkdir()
    (tmp_path / "features").mkdir()
    ing = '[{"id": "en:x", "text": "x", "percent": null, "percent_estimate": 100, "ingredients": null}]'
    rows = ", ".join(
        f"""('c{i}', [{{'lang': 'main', 'text': 'Choco {i}'}}], 'B', ['en:snacks', 'en:chocolates'],
             [{{'lang': 'main', 'text': 'x'}}], '{ing}',
             [{{'name': 'energy-kcal', '100g': {550 - i}::FLOAT}}, {{'name': 'fat', '100g': {35 - i}::FLOAT}},
              {{'name': 'sugars', '100g': {30 + i}::FLOAT}}, {{'name': 'proteins', '100g': 5::FLOAT}},
              {{'name': 'salt', '100g': 0.1::FLOAT}}], 'e', 4)"""
        for i in range(12)
    )
    duckdb.sql(f"""COPY (SELECT * FROM (VALUES {rows}) t(code, product_name, brands, categories_tags,
                   ingredients_text, ingredients, nutriments, nutriscore_grade, nova_group))
                   TO '{tmp_path}/clean/off_spain.parquet' (FORMAT parquet)""")
    exposure = ", ".join(f"('c{i}', 'cocoa', {70 - 5 * i}.0, 0.0, 1)" for i in range(12))
    duckdb.sql(f"""COPY (SELECT * FROM (VALUES {exposure}) t(code, commodity, exposure_pct, declared_share, n_ingredients))
                   TO '{tmp_path}/features/exposure.parquet' (FORMAT parquet)""")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    products.reset()
    yield TestClient(app)
    products.reset()


def test_substitutes_endpoint(client):
    body = client.get("/products/c0/substitutes?commodity=cocoa&limit=2").json()
    assert body["category"] == "Chocolates"  # a readable label (#81), not the raw OFF tag
    assert [s["code"] for s in body["substitutes"]] == ["c3", "c4"]  # ≤ 56% cocoa, closest nutrition first
    assert body["substitutes"][0]["exposure_drop_pp"] == 15.0


def test_substitutes_errors(client):
    assert client.get("/products/c0/substitutes?commodity=palm_oil").status_code == 404
    assert client.get("/products/nope/substitutes?commodity=cocoa").status_code == 404
    assert "no sugar" in client.get("/products/c0/substitutes?commodity=sugar").json()["note"]


def test_agent_tool_gives_the_same_alternatives_as_the_endpoint(client):
    endpoint = client.get("/products/c0/substitutes?commodity=cocoa&limit=2").json()
    tool = tools.call("find_substitutes", {"code": "c0", "commodity": "cocoa", "limit": 2})
    assert [s["code"] for s in tool["substitutes"]] == [s["code"] for s in endpoint["substitutes"]]
    assert tool["product_exposure_pct"] == 70.0
    assert set(tool["substitutes"][0]) == {"code", "name", "brands", "exposure_pct", "exposure_drop_pp"}


def test_agent_tool_errors_are_returned_not_raised(client):
    assert "No product" in tools.call("find_substitutes", {"code": "nope", "commodity": "cocoa"})["error"]
    assert "not in scope" in tools.call("find_substitutes", {"code": "c0", "commodity": "palm_oil"})["error"]
