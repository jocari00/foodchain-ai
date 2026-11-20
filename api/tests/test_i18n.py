"""English / Spanish display strings (#81) on a tiny product + taxonomy fixture (never the real data)."""

import duckdb
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import config, i18n, products
from api.main import app

INGREDIENTS = ('[{"id": "en:sugar", "text": "Sucre", "percent_estimate": 55.0, "ingredients": null}, '
               '{"id": "en:hazelnut", "text": "_noisettes_", "percent_estimate": 13.0, "ingredients": null}, '
               '{"id": "fr:something-local", "text": "_lait_ écrémé", "percent_estimate": 32.0, "ingredients": null}]')

TAXONOMY = pd.DataFrame([
    ("ingredient", "en:sugar", "en", "sugar", False), ("ingredient", "en:sugar", "es", "azúcar", False),
    ("ingredient", "en:hazelnut", "en", "hazelnut", False), ("ingredient", "en:hazelnut", "es", "hazelnut", True),
    ("category", "en:cocoa-and-hazelnuts-spreads", "en", "Cocoa and hazelnuts spreads", False),
    ("category", "en:cocoa-and-hazelnuts-spreads", "es", "Cremas de cacao y avellanas", False),
], columns=["kind", "id", "lang", "name", "is_fallback"])


@pytest.fixture()
def client(tmp_path, monkeypatch):
    (tmp_path / "clean").mkdir()
    duckdb.sql(f"""
        COPY (
            SELECT * FROM (VALUES
                ('111', [{{'lang': 'main', 'text': 'Pâte à tartiner'}}, {{'lang': 'fr', 'text': 'Pâte à tartiner'}},
                         {{'lang': 'es', 'text': 'Crema de avellanas'}}, {{'lang': 'en', 'text': 'Hazelnut spread'}}],
                 'Nutella', ['en:spreads', 'en:cocoa-and-hazelnuts-spreads'],
                 [{{'lang': 'main', 'text': 'Sucre, _noisettes_'}}, {{'lang': 'es', 'text': 'azúcar, _avellanas_'}}],
                 '{INGREDIENTS}', [], 'e', 4),
                ('222', [{{'lang': 'main', 'text': 'Galletas'}}], 'Marca', ['fr:biscuits-au-beurre'],
                 [{{'lang': 'main', 'text': 'harina'}}],
                 '[{{"id": "en:wheat-flour", "text": "harina", "percent_estimate": 100.0, "ingredients": null}}]',
                 [], 'c', NULL)
            ) t(code, product_name, brands, categories_tags, ingredients_text, ingredients, nutriments,
                nutriscore_grade, nova_group)
        ) TO '{tmp_path}/clean/off_spain.parquet' (FORMAT parquet)
    """)
    duckdb.from_df(TAXONOMY).write_parquet(str(tmp_path / "clean" / "taxonomy_names.parquet"))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    products.reset()
    i18n.reset()
    yield TestClient(app)
    products.reset()
    i18n.reset()


def test_product_in_english_by_default(client):
    p = client.get("/products/111").json()
    assert p["name"] == "Hazelnut spread"
    assert p["brands"] == "Nutella"  # brands are never translated
    assert p["categories"] == ["Spreads", "Cocoa and hazelnuts spreads"]  # unknown tag → cleaned
    assert [i["text"] for i in p["ingredients"]] == ["sugar", "hazelnut", "lait écrémé"]  # unknown id → cleaned text
    assert [i["id"] for i in p["ingredients"]] == ["en:sugar", "en:hazelnut", "fr:something-local"]  # ids kept


def test_product_in_spanish(client):
    p = client.get("/products/111", params={"lang": "es"}).json()
    assert p["name"] == "Crema de avellanas"
    assert p["categories"][-1] == "Cremas de cacao y avellanas"
    assert [i["text"] for i in p["ingredients"]][:2] == ["azúcar", "hazelnut"]  # es missing → falls back to en
    assert p["ingredients_text"] == "azúcar, avellanas"  # the label in Spanish, allergen underscores removed


def test_name_falls_back_to_spanish_then_main(client):
    assert client.get("/products/222").json()["name"] == "Galletas"  # no en, no es → main
    assert i18n.pick([{"lang": "main", "text": "M"}, {"lang": "es", "text": "E"}], "en") == "E"


def test_search_matches_any_language_and_translates(client):
    results = client.get("/products/search", params={"q": "hazelnut"}).json()["results"]
    assert [r["code"] for r in results] == ["111"]  # matched on the English name
    assert results[0]["name"] == "Hazelnut spread" and results[0]["category"] == "Cocoa and hazelnuts spreads"
    es = client.get("/products/search", params={"q": "hazelnut", "lang": "es"}).json()["results"][0]
    assert es["name"] == "Crema de avellanas" and es["category"] == "Cremas de cacao y avellanas"


def test_bad_lang_is_rejected(client):
    assert client.get("/products/111", params={"lang": "fr"}).status_code == 422


def test_commodity_names_and_retail_labels():
    assert i18n.commodity_name("sunflower_oil", "es") == "Aceite de girasol"
    assert i18n.commodity_name("sunflower_oil", "en") == "Sunflower oil"
    assert i18n.retail_label("cocoa", "es") == "Chocolate, cacao y productos a base de cacao"
    result = i18n.scenario_response({"commodity": "coffee", "name": "Coffee", "category": {"label": "x"},
                                     "products": []}, "es")
    assert result["name"] == "Café" and result["category"]["label"] == "Café y sucedáneos del café"


def test_copilot_ingredient_names(client):
    result = {"product": {"code": "111", "name": "Pâte à tartiner"},
              "original": {"recipe": [{"id": "en:sugar", "name": "Sucre", "share_pct": 55.0}]},
              "reformulations": [{"recipe": [{"id": "en:hazelnut", "name": "_noisettes_", "share_pct": 20.0}],
                                  "changes": [{"id": "en:sugar", "name": "Sucre", "from_pct": 55, "to_pct": 50}]}]}
    out = i18n.copilot_response(result, "es")
    assert out["product"]["name"] == "Crema de avellanas"
    assert out["original"]["recipe"][0]["name"] == "azúcar"
    assert out["reformulations"][0]["recipe"][0]["name"] == "hazelnut"
    assert out["reformulations"][0]["changes"][0]["name"] == "azúcar"


def test_without_taxonomy_table_names_are_cleaned_not_lost(client, tmp_path):
    (tmp_path / "clean" / "taxonomy_names.parquet").unlink()
    i18n.reset()
    p = client.get("/products/111").json()
    assert [i["text"] for i in p["ingredients"]] == ["Sucre", "noisettes", "lait écrémé"]
    assert p["categories"][-1] == "Cocoa and hazelnuts spreads"


def test_radar_names_and_retail_labels():
    radar = {"as_of": "2026-10", "commodities": [
        {"id": "wheat", "name": "Wheat", "price": {"unit": "$/mt"}, "retail": {"code": "CP01113", "label": "Bread"}},
    ]}
    out = i18n.radar_response(radar, "es")["commodities"][0]
    assert out["name"] == "Trigo" and out["retail"]["label"] == "Pan y productos de panadería"
    assert out["retail"]["code"] == "CP01113" and out["price"]["unit"] == "$/mt"  # everything else untouched


SCENARIO_NOTE = ("No reliable pass-through model for sugar yet (it does not beat simple baselines on 2024–2026 data), "
                 "so only exposure is shown.")


def test_notes_in_spanish_and_unknown_notes_stay_english():
    assert i18n.note_text(SCENARIO_NOTE, "es", "sugar").startswith("Todavía no hay un modelo fiable de traslado al "
                                                                  "precio para azúcar")
    assert i18n.note_text("This product contains no sunflower oil that we can detect.", "es", "sunflower_oil") == \
        "No detectamos aceite de girasol en este producto."
    assert i18n.note_text("No clearly less-exposed product in this category.", "es").startswith("No hay ningún")
    assert i18n.note_text("Something new the code says.", "es") == "Something new the code says."
    assert i18n.note_text(SCENARIO_NOTE, "en", "sugar") == SCENARIO_NOTE and i18n.note_text(None, "es") is None


def test_every_copilot_caveat_and_scenario_method_note_has_a_spanish_version():
    from api import copilot, scenario
    assert all(c in i18n.CAVEATS_ES for c in copilot.CAVEATS)
    assert scenario.METHOD_NOTE in i18n.NOTES_ES


def test_copilot_why_rebuilt_in_spanish(client):
    result = {"product": {"code": "111", "name": "x"}, "commodity": "cocoa", "original": {"recipe": []},
              "caveats": list(__import__("api.copilot", fromlist=["CAVEATS"]).CAVEATS), "note": None,
              "reformulations": [{"recipe": [], "points_gained": 4, "exposure_cut_pp": 2.4, "why": "Moves ...",
                                  "changes": [{"id": "en:sugar", "name": "Sucre", "from_pct": 55.0, "to_pct": 45.0},
                                              {"id": "en:hazelnut", "name": "_noisettes_", "from_pct": 13.0,
                                               "to_pct": 23.0}]}]}
    out = i18n.copilot_response(result, "es")
    assert out["reformulations"][0]["why"] == ("Pasa 10 puntos de azúcar a hazelnut. 4 puntos de Nutri-Score mejor, "
                                               "2 pp menos de cacao. Todas las funciones originales siguen cubiertas.")
    assert out["caveats"][2].startswith("Los cambios salen de una pequeña tabla")


def test_risk_countries_and_the_cache_is_never_translated_in_place(monkeypatch):
    from api import radar
    cached = {"countries": [{"iso3": "CIV", "name": "Côte d'Ivoire", "commodity": "cocoa"}], "model": None}
    monkeypatch.setattr(radar, "risk", lambda: cached)
    client = TestClient(app)
    assert client.get("/risk", params={"lang": "es"}).json()["countries"][0]["name"] == "Costa de Marfil"
    assert client.get("/risk").json()["countries"][0]["name"] == "Côte d'Ivoire"  # English again
    assert cached["countries"][0]["name"] == "Côte d'Ivoire"  # the cached object is untouched


def test_radar_cache_is_never_translated_in_place(monkeypatch):
    from api import radar
    cached = {"as_of": "2026-10", "commodities": [
        {"id": "cocoa", "name": "Cocoa", "retail": {"label": "Chocolate, cocoa and cocoa-based food products"},
         "supply_risk": [{"iso3": "CIV", "name": "Côte d'Ivoire", "commodity": "cocoa"}]}]}
    monkeypatch.setattr(radar, "radar", lambda: cached)
    client = TestClient(app)
    es = client.get("/radar", params={"lang": "es"}).json()["commodities"][0]
    assert es["name"] == "Cacao" and es["supply_risk"][0]["name"] == "Costa de Marfil"
    en = client.get("/radar").json()["commodities"][0]
    assert en["name"] == "Cocoa" and en["supply_risk"][0]["name"] == "Côte d'Ivoire"
    assert cached["commodities"][0]["supply_risk"][0]["name"] == "Côte d'Ivoire"
