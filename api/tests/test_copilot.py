"""POST /copilot/reformulate on a synthetic product and nutrient tables (no real data)."""

import json

import duckdb
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import config, copilot, i18n, products
from api.main import app
from models.optimizer.tests.test_optimizer import NUTRIENTS, PROFILE, TOKENS


def ingredient(token, pct):
    return {"id": token, "text": token.split(":")[1].replace("-", " "), "percent": None, "percent_estimate": pct,
            "ingredients": None}


def product(code, items, grade="d", name=None):
    return {"code": code, "product_name": [{"lang": "main", "text": name or f"Product {code}"}], "brands": "B",
            "categories_tags": ["en:biscuits"], "ingredients_text": [{"lang": "main", "text": "x"}],
            "ingredients": json.dumps([ingredient(t, p) for t, p in items]),
            "nutriments": [{"name": "energy-kcal", "100g": 450.0}, {"name": "sugars", "100g": 30.0}],
            "nutriscore_grade": grade, "nova_group": 4}


def spanish_product(code):
    """Same recipe as 1111111, but the label texts are Spanish (as in OFF products from Spain)."""
    texts = {"en:wheat-flour": "Harina de trigo", "en:sugar": "azúcar", "en:palm-oil": "aceite de palma", "en:cocoa": "cacao",
             "en:salt": "sal"}
    items = [("en:wheat-flour", 40), ("en:sugar", 30), ("en:palm-oil", 20), ("en:cocoa", 8), ("en:salt", 2)]
    row = product(code, items)
    row["ingredients"] = json.dumps([{**ingredient(t, p), "text": texts[t]} for t, p in items])
    return row


@pytest.fixture()
def client(tmp_path, monkeypatch):
    (tmp_path / "clean").mkdir()
    (tmp_path / "features").mkdir()
    con = duckdb.connect()
    rows = [product("1111111", [("en:wheat-flour", 40), ("en:sugar", 30), ("en:palm-oil", 20), ("en:cocoa", 8), ("en:salt", 2)]),
            product("2222222", [("en:sugar", 100)]),
            product("3333333", [("en:unknown-blob", 80), ("en:sugar", 20)]),  # a garbled list: one unrecognised blob
            product("4444444", [("en:sugar", 90), ("en:salt", 10)], grade="a"),  # printed A, but only sugar and salt
            spanish_product("5555555"),
            product("7777777", [("en:wheat-flour", 40), ("en:sugar", 30), ("en:palm-oil", 20), ("en:cocoa", 8), ("en:salt", 2)],
                    name="Salt biscuits")]
    con.register("frame", pd.DataFrame(rows))
    con.sql(f"COPY frame TO '{(tmp_path / 'clean' / 'off_spain.parquet').as_posix()}' (FORMAT parquet)")
    profile = pd.DataFrame({"token": TOKENS, **{n: [float(PROFILE[t][i]) for t in TOKENS] for i, n in enumerate(NUTRIENTS)}})
    con.register("profile", profile)
    con.sql(f"COPY profile TO '{(tmp_path / 'features' / 'ingredient_nutrients.parquet').as_posix()}' (FORMAT parquet)")
    pairs = pd.DataFrame([(a, b, 0.5) for a in TOKENS for b in TOKENS if a < b], columns=["a", "b", "pmi"])
    con.register("pairs", pairs)
    con.sql(f"COPY pairs TO '{(tmp_path / 'features' / 'ingredient_pairs.parquet').as_posix()}' (FORMAT parquet)")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    products.reset()
    copilot.reset()
    yield TestClient(app)
    products.reset()
    copilot.reset()


def test_reformulation_improves_the_goal_keeps_functions_and_says_what_it_did_not_check(client):
    body = client.post("/copilot/reformulate", json={"code": "1111111", "goal": "nutriscore"}).json()
    assert body["goal"] == "nutriscore" and body["original"]["nutri_points"] is not None
    assert body["reformulations"], body
    best = body["reformulations"][0]
    assert best["points_gained"] >= 1 and best["nutri_points"] < body["original"]["nutri_points"]
    assert all(best["constraints"].values()) and best["changes"] and "function" in best["why"]
    assert abs(sum(i["share_pct"] for i in best["recipe"]) - 100) < 1.0
    assert body["checks"]["flavour_checked"] is False and body["checks"]["bert_checked"] is False
    assert len(body["caveats"]) == 3 and "not as a new letter grade" in body["caveats"][0]
    assert body["checks"]["grade_is_indicative"] is True


def test_exposure_goal_defaults_to_the_most_exposed_commodity_and_cuts_a_chosen_one(client):
    default = client.post("/copilot/reformulate", json={"code": "1111111", "goal": "exposure"}).json()
    assert default["commodity"] == "wheat"  # 40% wheat flour beats 30% sugar
    chosen = client.post("/copilot/reformulate", json={"code": "1111111", "goal": "exposure", "commodity": "sugar"}).json()
    assert chosen["commodity"] == "sugar" and chosen["reformulations"][0]["exposure_cut_pp"] >= 5

def test_the_answer_is_deterministic(client):
    request = {"code": "1111111", "goal": "both", "max_results": 2}
    assert client.post("/copilot/reformulate", json=request).json() == client.post("/copilot/reformulate", json=request).json()


def test_errors(client, tmp_path):
    assert client.post("/copilot/reformulate", json={"code": "9999999"}).status_code == 404
    assert client.post("/copilot/reformulate", json={"code": "2222222"}).status_code == 422  # one ingredient only
    assert client.post("/copilot/reformulate", json={"code": "1111111", "goal": "cheaper"}).status_code == 422
    assert client.post("/copilot/reformulate", json={"code": "1111111", "max_results": 9}).status_code == 422


def test_a_garbled_ingredient_list_is_refused_instead_of_graded_A(client):
    response = client.post("/copilot/reformulate", json={"code": "3333333"})
    assert response.status_code == 422 and "no nutrient profile" in response.json()["detail"]


def test_the_official_grade_comes_with_the_estimated_one_and_a_far_estimate_is_flagged(client):
    normal = client.post("/copilot/reformulate", json={"code": "1111111"}).json()
    assert normal["original"]["official_grade"] == "D" and normal["original"]["nutri_grade"] in "ABCDE"
    far = client.post("/copilot/reformulate", json={"code": "4444444"}).json()
    assert far["original"]["official_grade"] == "A" and far["original"]["nutri_grade"] != "A"
    assert [w["code"] for w in far["warnings"]] == ["grade_far_from_official"]
    assert far["warnings"][0]["text"].startswith("The grade estimated")
    spanish = client.post("/copilot/reformulate?lang=es", json={"code": "4444444"}).json()
    assert spanish["warnings"][0]["text"].startswith("La nota estimada")


def test_the_why_sentence_uses_the_localized_ingredient_names_not_the_labels_language(client):  # QA-53
    for lang, start, end in (("en", "Moves ", "Every original function is still covered."),
                             ("es", "Pasa ", "Todas las funciones originales siguen cubiertas.")):
        body = client.post(f"/copilot/reformulate?lang={lang}", json={"code": "5555555", "goal": "nutriscore"}).json()
        assert body["reformulations"], body
        for r in body["reformulations"]:
            moved = [c for c in r["changes"] if c["to_pct"] < c["from_pct"]]
            gained = sorted((c for c in r["changes"] if c["to_pct"] > c["from_pct"]), key=lambda c: c["from_pct"] - c["to_pct"])  # biggest rise first
            if moved and gained:  # the sentence names the same ingredients as the table next to it
                assert r["why"].startswith(start) and moved[0]["name"] in r["why"] and gained[0]["name"] in r["why"]
            assert r["why"].endswith(end)


def test_the_error_explanations_come_in_spanish_too(client):  # QA-54
    garbled = client.post("/copilot/reformulate?lang=es", json={"code": "3333333"})
    assert garbled.status_code == 422 and garbled.json()["detail"].startswith("El 80% de esta receta no tiene perfil nutricional")
    missing = client.post("/copilot/reformulate?lang=es", json={"code": "9999999"})
    assert missing.status_code == 404 and missing.json()["detail"] == "No hay ningún producto con el código 9999999"
    assert client.post("/copilot/reformulate", json={"code": "9999999"}).json()["detail"] == "No product with code 9999999"


def test_proposals_that_look_identical_are_not_repeated(client):
    body = client.post("/copilot/reformulate", json={"code": "1111111", "goal": "both", "max_results": 5}).json()
    recipes = [{i["id"]: i["share_pct"] for i in r["recipe"]} for r in body["reformulations"]]
    for n, a in enumerate(recipes):
        for b in recipes[n + 1:]:
            assert max(abs(a.get(t, 0) - b.get(t, 0)) for t in set(a) | set(b)) >= 1.0 - 0.1  # rounding to 0.1 pp


def test_without_the_tables_the_endpoint_says_503(client, tmp_path):
    (tmp_path / "features" / "ingredient_nutrients.parquet").unlink()
    copilot.reset()
    assert client.post("/copilot/reformulate", json={"code": "1111111"}).status_code == 503

def test_an_ingredient_the_product_is_named_after_is_never_removed(client):  # QA2-6 (hazelnut in a hazelnut spread)
    def salt(recipe):
        return next((i["share_pct"] for i in recipe if i["id"] == "en:salt"), 0)
    plain = client.post("/copilot/reformulate", json={"code": "1111111", "goal": "nutriscore"}).json()
    assert any(salt(r["recipe"]) == 0 for r in plain["reformulations"]), "the optimizer must drop the salt here, or this proves nothing"
    named = client.post("/copilot/reformulate", json={"code": "7777777", "goal": "nutriscore"}).json()  # "Salt biscuits"
    assert named["reformulations"] and all(salt(r["recipe"]) >= 1 for r in named["reformulations"])

def test_defining_tokens_come_from_the_name_and_the_categories():
    original = {"en:hazelnut": 0.1, "en:cocoa": 0.1, "en:sugar": 0.5, "en:palm-oil": 0.3}
    spread = {"name": "Nocilla", "categories": ["en:spreads", "en:cocoa-and-hazelnuts-spreads"]}
    assert copilot.defining_tokens(spread, original) == {"en:hazelnut", "en:cocoa"}
    assert copilot.defining_tokens({"name": "Galletas", "categories": []}, original) == set()

def test_the_why_sentence_names_the_biggest_gain_not_the_smallest():  # QA3 (sponge cake: "chocolate chunk" +0.8 instead of oat flour +19.6)
    changed = [{"name": "wheat flour", "from_pct": 40.0, "to_pct": 30.0},
               {"name": "oat flour", "from_pct": 0.0, "to_pct": 19.6},
               {"name": "chocolate chunk", "from_pct": 1.2, "to_pct": 2.0},
               {"name": "rye flour", "from_pct": 0.0, "to_pct": 11.0}]
    assert "from wheat flour to oat flour" in copilot.why(changed, 1, 0, None)
    proposal = {"changes": changed, "points_gained": 1, "exposure_cut_pp": 0}
    assert "de wheat flour a oat flour" in i18n.why_text(proposal, None, "es")
