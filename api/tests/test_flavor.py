"""GET /ingredients/{name}/similar-flavor and the agent's similar_flavor tool, on a tiny hand-built flavor space."""

import pytest
from fastapi.testclient import TestClient

from api import flavor
from api.agent import tools
from api.main import app
from models.flavor.similarity import build

client = TestClient(app)


@pytest.fixture()
def fake(monkeypatch):
    space = build([("cocoa", "pyrazine"), ("cocoa", "theobromine"), ("chocolate", "pyrazine"),
                   ("chocolate", "theobromine"), ("lemon", "limonene"), ("lime", "limonene")],
                  {"cocoa": "Plant", "chocolate": "Bakery", "lemon": "Fruit", "lime": "Fruit"})
    monkeypatch.setattr(flavor, "space", lambda: space)


def test_similar_flavor_endpoint(fake):
    r = client.get("/ingredients/en:cocoa/similar-flavor", params={"limit": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["matched_to"] == "cocoa" and body["neighbors"][0]["ingredient"] == "chocolate"


def test_neutral_and_unknown(fake):
    assert client.get("/ingredients/sunflower oil/similar-flavor").json()["neutral"] is True
    assert client.get("/ingredients/carob/similar-flavor").json()["matched_to"] is None


def test_missing_data_answers_503(monkeypatch):
    def broken():
        raise flavor.DataNotAvailable("no flavor data")
    monkeypatch.setattr(flavor, "space", broken)
    assert client.get("/ingredients/cocoa/similar-flavor").status_code == 503
    assert "error" in tools.call("similar_flavor", {"ingredient": "cocoa"})


def test_agent_tool(fake):
    assert "similar_flavor" in {t["function"]["name"] for t in tools.TOOLS}
    out = tools.call("similar_flavor", {"ingredient": "lime", "limit": 1})
    assert out["neighbors"][0]["ingredient"] == "lemon"
