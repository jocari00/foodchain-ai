"""Product search (QA-35, QA-36, QA-40) on a tiny fixture Parquet (never the real data)."""

import duckdb
import pytest
from fastapi.testclient import TestClient

from api import config, products
from api.main import app


def ingredients(first: str) -> str:
    return f'[{{"id": "en:x", "text": "{first}", "percent": null, "percent_estimate": 60.0, "ingredients": null}}]'


@pytest.fixture()
def client(tmp_path, monkeypatch):
    rows = [
        # code, Spanish name, brand, category, first ingredient
        ("3017620420047", "Nutella", "Ferrero", "en:cocoa-and-hazelnuts-spreads", "azúcar"),
        ("02841021", "Azucar", "Azucarera", "en:sugars", "azúcar"),
        ("84100000001", "Azúcar glas", "Hacendado", "en:powdered-sugars", "azúcar"),
        ("84100000002", "Leche", "Lindt", "en:milk-chocolates", "azúcar"),
        ("84100000003", "Leche entera", "Pascual", "en:milks", "leche entera"),
        ("84100000004", "Galletas", "", None, "harina de trigo"),
        ("84100000005", "Galletas Digestive", "Marca", "en:biscuits", "harina de trigo"),
    ]
    values = ", ".join(
        f"('{c}', [{{'lang': 'es', 'text': '{n}'}}], '{b}', {('[' + repr(cat) + ']') if cat else '[]::VARCHAR[]'}, "
        f"[{{'lang': 'es', 'text': '{i}'}}], '{ingredients(i)}', [], 'c', NULL)"
        for c, n, b, cat, i in rows)
    (tmp_path / "clean").mkdir()
    duckdb.sql(f"""
        COPY (SELECT * FROM (VALUES {values})
              t(code, product_name, brands, categories_tags, ingredients_text, ingredients, nutriments, nutriscore_grade, nova_group))
        TO '{tmp_path}/clean/off_spain.parquet' (FORMAT parquet)
    """)
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    products.reset()
    yield TestClient(app)
    products.reset()


def codes(client, q):
    return [r["code"] for r in client.get("/products/search", params={"q": q}).json()["results"]]


def test_barcode_finds_the_product_directly(client):
    assert codes(client, "3017620420047") == ["3017620420047"]


def test_barcode_ignores_leading_zeros(client):
    assert codes(client, "02841021") == ["02841021"]
    assert codes(client, "0002841021") == ["02841021"]   # same barcode written with extra zeros


def test_short_numbers_are_not_barcodes(client):
    assert codes(client, "1234") == []


def test_accents_and_case_do_not_matter(client):
    with_accent, without, upper = codes(client, "azúcar"), codes(client, "azucar"), codes(client, "AZUCAR")
    assert with_accent == without == upper
    assert set(with_accent) >= {"02841021", "84100000001"}


def test_products_whose_first_ingredient_matches_come_first(client):
    # Both names start with "Leche"; the milk (first ingredient: leche) beats the chocolate bar called "Leche".
    assert codes(client, "leche")[0] == "84100000003"


def test_branded_products_come_before_bare_entries(client):
    # Both start with "Galletas" and share the first ingredient: the one with a brand and a category comes first.
    assert codes(client, "galletas")[:2] == ["84100000005", "84100000004"]
