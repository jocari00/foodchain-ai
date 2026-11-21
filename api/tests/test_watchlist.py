"""Watchlist endpoints behind the Cognito login (#100): real RS256 tokens signed with a test key and a fake JWKS,
and a fake DynamoDB table. No AWS needed."""

import json
import time
from decimal import Decimal

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from api import auth, auth_config, watchlist
from api.main import app

POOL, CLIENT, REGION = "us-east-1_TestPool", "test-client-id", "us-east-1"
ISSUER = f"https://cognito-idp.{REGION}.amazonaws.com/{POOL}"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)  # not in the pool's JWKS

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
    monkeypatch.setenv("COGNITO_USER_POOL_ID", POOL)
    monkeypatch.setenv("COGNITO_APP_CLIENT_ID", CLIENT)
    monkeypatch.setenv("COGNITO_REGION", REGION)
    auth_config.reset()
    auth.reset()
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    jwk.update({"kid": "k1", "alg": "RS256", "use": "sig"})
    fetched = []

    def fake_fetch(url):
        fetched.append(url)
        return {"keys": [jwk]}
    monkeypatch.setattr(auth, "fetch_jwks", fake_fetch)
    t = FakeTable()
    monkeypatch.setattr(watchlist, "table", lambda: t)
    yield t, fetched
    auth_config.reset()
    auth.reset()


def token(email="ana@example.com", key=KEY, kid="k1", **overrides) -> str:
    now = int(time.time())
    claims = {"sub": "user-1", "email": email, "email_verified": True, "iss": ISSUER, "aud": CLIENT,
              "token_use": "id", "iat": now, "exp": now + 3600}
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


def bearer(t: str) -> dict:
    return {"Authorization": f"Bearer {t}"}


def test_add_list_delete_your_own_watches(fake):
    table, fetched = fake
    ana = bearer(token("Ana@Example.com"))
    r = client.post("/watchlist", json={"commodity": "cocoa", "threshold_pct": 10}, headers=ana)
    assert r.status_code == 201 and r.json()["subscriber"] == "ana@example.com"  # from the token, lower case
    client.post("/watchlist", json={"commodity": "sugar", "threshold_pct": -5}, headers=ana)
    body = client.get("/watchlist", headers=ana).json()
    assert body["subscriber"] == "ana@example.com"
    assert sorted((w["commodity"], w["threshold_pct"]) for w in body["watches"]) == [("cocoa", 10.0), ("sugar", -5.0)]
    assert client.delete("/watchlist/cocoa", headers=ana).status_code == 204
    assert [w["commodity"] for w in client.get("/watchlist", headers=ana).json()["watches"]] == ["sugar"]
    assert len(fetched) == 1  # JWKS fetched once, then cached


def test_users_cannot_see_or_delete_each_others_watches(fake):
    table, _ = fake
    client.post("/watchlist", json={"commodity": "cocoa", "threshold_pct": 10}, headers=bearer(token("ana@x.com")))
    ben = bearer(token("ben@x.com"))
    assert client.get("/watchlist", headers=ben).json()["watches"] == []
    assert client.delete("/watchlist/cocoa", headers=ben).status_code == 204  # deletes ben's (none), not ana's
    assert ("cocoa", "ana@x.com") in table.items
    # a subscriber in the body is ignored: the token decides
    client.post("/watchlist", json={"commodity": "sugar", "threshold_pct": 5, "subscriber": "ana@x.com"}, headers=ben)
    assert ("sugar", "ben@x.com") in table.items and ("sugar", "ana@x.com") not in table.items


@pytest.mark.parametrize("make, reason", [
    (lambda: token(aud="another-client"), "aud"),
    (lambda: token(iss="https://cognito-idp.us-east-1.amazonaws.com/us-east-1_Other"), "iss"),
    (lambda: token(exp=int(time.time()) - 10), "expired"),
    (lambda: token(token_use="access"), "ID token"),
    (lambda: token(email_verified=False), "not verified"),
    (lambda: token(key=OTHER_KEY), "signature"),
    (lambda: token(kid="unknown-kid"), "unknown key"),
    (lambda: "not-a-jwt", "Malformed"),
])
def test_invalid_tokens_are_401_with_www_authenticate(fake, make, reason):
    table, _ = fake
    r = client.post("/watchlist", json={"commodity": "cocoa", "threshold_pct": 10}, headers=bearer(make()))
    assert r.status_code == 401, reason
    assert r.headers["WWW-Authenticate"].startswith("Bearer")
    assert table.items == {}


def test_missing_header_is_401(fake):
    for r in (client.get("/watchlist"), client.delete("/watchlist/cocoa"),
              client.post("/watchlist", json={"commodity": "cocoa", "threshold_pct": 10}),
              client.get("/watchlist", headers={"Authorization": "Basic abc"})):
        assert r.status_code == 401 and r.headers["WWW-Authenticate"].startswith("Bearer")


@pytest.mark.parametrize("body, status", [
    ({"commodity": "gold", "threshold_pct": 10}, 404),   # not in our taxonomy
    ({"commodity": "cocoa", "threshold_pct": 0}, 422),
    ({"commodity": "cocoa", "threshold_pct": 900}, 422),
])
def test_rejects_bad_input(fake, body, status):
    table, _ = fake
    assert client.post("/watchlist", json=body, headers=bearer(token())).status_code == status
    assert table.items == {}


def test_login_not_configured_answers_503(monkeypatch):
    for var in ("COGNITO_USER_POOL_ID", "COGNITO_APP_CLIENT_ID", "AUTH_CONFIG_SECRET"):
        monkeypatch.delenv(var, raising=False)
    auth_config.reset()
    r = client.get("/watchlist", headers=bearer("anything"))
    assert r.status_code == 503
    auth_config.reset()


def test_unknown_kids_refetch_the_jwks_at_most_once_a_minute(fake, monkeypatch):
    _, fetched = fake
    clock = [1000.0]
    monkeypatch.setattr(auth, "_now", lambda: clock[0])
    assert client.get("/watchlist", headers=bearer(token())).status_code == 200  # first fetch
    for i in range(5):  # made-up kids: 401, and no new call to Cognito within the minute
        assert client.get("/watchlist", headers=bearer(token(kid=f"fake-{i}"))).status_code == 401
    assert len(fetched) == 1
    clock[0] += 61
    assert client.get("/watchlist", headers=bearer(token(kid="fake-later"))).status_code == 401
    assert len(fetched) == 2  # one refetch after the minute


def test_rotated_key_is_fetched_again(fake, monkeypatch):
    _, fetched = fake
    clock = [1000.0]
    monkeypatch.setattr(auth, "_now", lambda: clock[0])
    assert client.get("/watchlist", headers=bearer(token())).status_code == 200
    clock[0] += 61  # Cognito rotates keys rarely; a real rotation is always more than a minute after the first fetch
    new_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(OTHER_KEY.public_key()))
    new_jwk.update({"kid": "k2", "alg": "RS256"})
    monkeypatch.setattr(auth, "fetch_jwks", lambda url: (fetched.append(url), {"keys": [new_jwk]})[1])
    assert client.get("/watchlist", headers=bearer(token(key=OTHER_KEY, kid="k2"))).status_code == 200
    assert len(fetched) == 2
