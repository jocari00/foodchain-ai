"""GET /ingredients/functions: table lookup first, keyword rules otherwise; plus the batch scorer's pure part."""

import duckdb
import numpy as np
import pytest
from fastapi.testclient import TestClient

from api import config, functions
from api.main import app
from models.functions import classify


@pytest.fixture()
def client(tmp_path, monkeypatch):
    (tmp_path / "features").mkdir()
    duckdb.sql(f"""COPY (SELECT * FROM (VALUES ('Lecitina de soja', 'emulsifier'), ('harina de maíz', 'structure|thickener_gelling'))
                    t(text, functions)) TO '{(tmp_path / "features" / "ingredient_functions.parquet").as_posix()}' (FORMAT parquet)""")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    functions.reset()
    yield TestClient(app)
    functions.reset()


def test_known_ingredients_come_from_the_table_whatever_the_case(client):
    body = client.get("/ingredients/functions", params=[("text", "LECITINA DE SOJA"), ("text", "harina de maíz.")]).json()
    assert body["results"][0] == {"text": "LECITINA DE SOJA", "functions": ["emulsifier"], "source": "table"}
    assert body["results"][1]["functions"] == ["structure", "thickener_gelling"]


def test_unknown_texts_fall_back_to_the_rules(client):
    result = client.get("/ingredients/functions", params={"text": "e202"}).json()["results"][0]
    assert result == {"text": "e202", "functions": ["preservative"], "source": "rules"}


def test_without_the_table_everything_is_answered_by_the_rules(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    functions.reset()
    result = TestClient(app).get("/ingredients/functions", params={"text": "azúcar"}).json()["results"][0]
    assert result["source"] == "rules" and "sweetener" in result["functions"]
    functions.reset()


def test_text_is_required_and_capped_at_50(client):
    assert client.get("/ingredients/functions").status_code == 422
    assert client.get("/ingredients/functions", params=[("text", f"x{i}") for i in range(51)]).status_code == 422
    assert client.get("/ingredients/functions", params=[("text", f"x{i}") for i in range(50)]).status_code == 200


class FakeModel:
    def __init__(self, p):
        self.p = p

    def predict_proba(self, X):
        return np.column_stack([1 - np.full(len(X), self.p), np.full(len(X), self.p)])


def test_batch_scorer_unions_rules_and_confident_labels_without_adding_the_fallback_other():
    bundle = {"labels": ["fat", "sweetener", "other"], "models": [FakeModel(0.9), None, FakeModel(0.8)], "threshold": 0.5}
    out = classify.predict_hybrid(["azúcar", "zzzz"], np.zeros((2, 3)), bundle)
    assert out[0] == ["fat", "other", "sweetener"]  # the classifier's confident labels + the rules' sweetener
    assert out[1] == ["fat", "other"]
    quiet = {"labels": ["fat"], "models": [FakeModel(0.1)], "threshold": 0.5}
    assert classify.predict_hybrid(["zzzz"], np.zeros((1, 3)), quiet) == [["other"]]
