"""Product endpoints, tested on a tiny fixture Parquet (never the real data)."""

import duckdb
import pytest
from fastapi.testclient import TestClient

from api import config, products
from api.main import app

INGREDIENTS = '[{"id": "en:sugar", "text": "azúcar", "percent": null, "percent_estimate": 55.0, "ingredients": null}, {"id": "en:chocolate", "text": "chocolate", "percent": 20.0, "percent_estimate": 20.0, "ingredients": [{"id": "en:cocoa-paste", "text": "pasta de cacao", "percent": 70.0, "percent_estimate": 14.0, "ingredients": null}]}]'


@pytest.fixture()
def client(tmp_path, monkeypatch):
    (tmp_path / "clean").mkdir()
    duckdb.sql(f"""
        COPY (
            SELECT * FROM (VALUES
                ('111', [{{'lang': 'main', 'text': 'Crema Cacao'}}, {{'lang': 'es', 'text': 'Crema de cacao'}}], 'Nocilla',
                 ['en:spreads', 'en:chocolate-spreads'], [{{'lang': 'es', 'text': 'azúcar, chocolate (pasta de cacao 70%)'}}],
                 '{INGREDIENTS}',
                 [{{'name': 'sugars', '100g': 55.0::FLOAT}}, {{'name': 'salt', '100g': 0.1::FLOAT}}, {{'name': 'sodium', '100g': 0.04::FLOAT}}],
                 'e', 4),
                ('222', [{{'lang': 'main', 'text': 'Galletas chocolate'}}], 'Marca',
                 ['en:biscuits'], [{{'lang': 'main', 'text': 'harina'}}],
                 '[{{"id": "en:wheat-flour", "text": "harina", "percent": null, "percent_estimate": 100.0, "ingredients": null}}]',
                 [], 'unknown', NULL),
                ('333', [{{'lang': 'main', 'text': 'Chocolate sin ingredientes'}}], 'Marca',
                 [], [], NULL, [], 'c', NULL)
            ) t(code, product_name, brands, categories_tags, ingredients_text, ingredients, nutriments, nutriscore_grade, nova_group)
        ) TO '{tmp_path}/clean/off_spain.parquet' (FORMAT parquet)
    """)
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    products.reset()
    yield TestClient(app)
    products.reset()


def test_search_by_name_prefers_spanish_name(client):
    results = client.get("/products/search", params={"q": "cacao"}).json()["results"]
    assert [r["code"] for r in results] == ["111"]
    assert results[0]["name"] == "Crema de cacao"
    assert results[0]["category"] == "Chocolate spreads"  # a readable label (#81), not the raw OFF tag


def test_search_by_brand_and_skips_products_without_ingredients(client):
    results = client.get("/products/search", params={"q": "marca"}).json()["results"]
    assert [r["code"] for r in results] == ["222"]  # 333 has no ingredient list
    assert results[0]["nutriscore"] is None  # "unknown" is not a grade


def test_search_validates_query(client):
    assert client.get("/products/search", params={"q": "a"}).status_code == 422
    assert client.get("/products/search", params={"q": "cacao", "limit": 0}).status_code == 422


def test_product_detail(client):
    p = client.get("/products/111").json()
    assert p["nutriscore"] == "e"
    assert p["nutrition_100g"] == {"sugars": 55.0, "salt": 0.1}  # rounded, only listed nutrients
    chocolate = p["ingredients"][1]
    assert chocolate["percent_declared"] == 20.0
    cocoa = chocolate["ingredients"][0]
    assert (cocoa["text"], cocoa["percent_estimate"], cocoa["percent_declared"]) == ("pasta de cacao", 14.0, 70.0)


def test_unknown_product_is_404(client):
    assert client.get("/products/999").status_code == 404


def test_missing_data_is_503(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path / "nowhere"))
    products.reset()
    response = TestClient(app).get("/products/search", params={"q": "cacao"})
    products.reset()
    assert response.status_code == 503
    assert "off_spain.py" in response.json()["detail"]


def test_junk_ingredients_are_hidden_and_shares_rescaled():
    """QA-33: headings and nutrition-table OCR never show as ingredients; the rest is rescaled to 100."""
    items = [
        {"id": "es:valor", "text": "VALOR ENERGÉTICO GRASAS", "percent_estimate": 50.0, "ingredients": None},
        {"id": "es:head", "text": "CREMA AL CACAO Ingredientes", "percent_estimate": 30.0,
         "ingredients": [{"id": "en:sugar", "text": "azúcar", "percent_estimate": 30.0, "ingredients": None}]},
        {"id": "en:wheat-flour", "text": "harina de trigo", "percent_estimate": 20.0, "ingredients": None},
    ]
    cleaned = products.clean_ingredients(items)
    assert [i["text"] for i in cleaned] == ["azúcar", "harina de trigo"]          # heading's child moved up
    assert [round(i["percent_estimate"], 1) for i in cleaned] == [60.0, 40.0]     # 30 + 20 rescaled to 100


def test_clean_lists_keep_their_shares():
    items = [{"id": "en:sugar", "text": "azúcar", "percent_estimate": 60.0, "ingredients": None},
             {"id": "en:water", "text": "agua", "percent_estimate": 40.0, "ingredients": None}]
    assert products.clean_ingredients(items) == items


def test_shares_are_normalised_to_the_leaf_total():
    """QA2-16: OFF's leaves can sum to 99.4%; the page shows the same normalised share as the commodity bars."""
    items = [{"id": "en:sugar", "text": "azúcar", "percent_estimate": 51.2, "ingredients": None},
             {"id": "en:palm-oil", "text": "aceite de palma", "percent_estimate": 48.2, "ingredients": None}]
    assert round(products.clean_ingredients(items)[0]["percent_estimate"], 1) == 51.5


def test_label_prefix_and_parser_leftovers_are_cleaned():
    """QA-39 (Spar 8480013150237): "contiene 4.5% de …" loses its prefix; "equivalente a …" and "ylo …" disappear."""
    items = [
        {"id": "en:sugar", "text": "Azúcar", "percent_estimate": 60.0, "ingredients": None},
        {"id": "es:contiene", "text": "contiene 4.5% de leche desnatada en polvo", "percent_estimate": 30.0,
         "ingredients": [{"id": "es:eq", "text": "equivalente a 36% de leche desnatada reconstituida",
                          "percent_estimate": 30.0, "ingredients": None}]},
        {"id": "es:ylo", "text": "ylo productos derivados", "percent_estimate": 10.0, "ingredients": None},
    ]
    cleaned = products.clean_ingredients(items)
    assert [i["text"] for i in cleaned] == ["Azúcar", "leche desnatada en polvo"]
    assert cleaned[1]["ingredients"] is None


def test_ingredient_listed_twice_shows_once():
    """QA2-22: Coca-Cola plus Coffee listed E338/E952/… twice (a second language copy of the list)."""
    items = [{"id": "en:e338", "text": "E338", "percent_estimate": 1.0, "ingredients": None},
             {"id": "en:water", "text": "agua", "percent_estimate": 98.0, "ingredients": None},
             {"id": "en:e338", "text": "E338", "percent_estimate": 1.0, "ingredients": None}]
    assert [i["text"] for i in products.clean_ingredients(items)] == ["E338", "agua"]
