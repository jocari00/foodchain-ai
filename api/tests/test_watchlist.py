"""Watchlist endpoints (api/watchlist.py) with a fake DynamoDB table: no AWS needed."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from api import watchlist
from api.main import app

client = TestClient(app)


class FakeTable:
    def __init__(self):
        self.items = {}

    def put_item(self, Item):
        assert isinstance(Item["threshold_pct"], Decimal)  # boto3 rejects floats
        self.items[(Item["commodity"], Item["subscriber"])] = Item

    def get_item(self, Key):
        item = self.items.get((Key["commodity"], Key["subscriber"]))
        return {"Item": item} if item else {}

    def delete_item(self, Key):
        self.items.pop((Key["commodity"], Key["subscriber"]), None)


@pytest.fixture()
def fake(monkeypatch):
    t = FakeTable()
    monkeypatch.setattr(watchlist, "table", lambda: t)
    return t


def test_add_list_delete(fake):
    r = client.post("/watchlist", json={"commodity": "cocoa", "subscriber": "Ana@Example.com", "threshold_pct": 10})
    assert r.status_code == 201
    assert r.json()["subscriber"] == "ana@example.com" and r.json()["threshold_pct"] == 10.0
    client.post("/watchlist", json={"commodity": "sugar", "subscriber": "ana@example.com", "threshold_pct": -5})

    watches = client.get("/watchlist", params={"subscriber": "ana@example.com"}).json()["watches"]
    assert sorted((w["commodity"], w["threshold_pct"]) for w in watches) == [("cocoa", 10.0), ("sugar", -5.0)]

    assert client.delete("/watchlist/cocoa/ana@example.com").status_code == 204
    watches = client.get("/watchlist", params={"subscriber": "ana@example.com"}).json()["watches"]
    assert [w["commodity"] for w in watches] == ["sugar"]


@pytest.mark.parametrize("body, status", [
    ({"commodity": "gold", "subscriber": "ana@example.com", "threshold_pct": 10}, 404),   # not in our taxonomy
    ({"commodity": "cocoa", "subscriber": "not-an-email", "threshold_pct": 10}, 422),
    ({"commodity": "cocoa", "subscriber": "ana@example.com", "threshold_pct": 0}, 422),
    ({"commodity": "cocoa", "subscriber": "ana@example.com", "threshold_pct": 900}, 422),
])
def test_rejects_bad_input(fake, body, status):
    assert client.post("/watchlist", json=body).status_code == status
    assert fake.items == {}


def test_not_configured_answers_503(monkeypatch):
    monkeypatch.delenv("WATCHLIST_TABLE", raising=False)
    r = client.post("/watchlist", json={"commodity": "cocoa", "subscriber": "ana@example.com", "threshold_pct": 10})
    assert r.status_code == 503
