"""api/auth_config.py: Cognito settings from local env vars or the Secrets Manager secret, and GET /auth/config."""

import json
import sys
import types

import pytest
from fastapi.testclient import TestClient

from api import auth_config
from api.main import app


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for var in ("COGNITO_USER_POOL_ID", "COGNITO_APP_CLIENT_ID", "COGNITO_DOMAIN", "AUTH_CONFIG_SECRET"):
        monkeypatch.delenv(var, raising=False)
    auth_config.reset()
    yield
    auth_config.reset()


def test_not_configured_means_login_disabled():
    assert auth_config.get() is None
    assert TestClient(app).get("/auth/config").json() == {"enabled": False}


def test_local_env_vars(monkeypatch):
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "us-east-1_abc")
    monkeypatch.setenv("COGNITO_APP_CLIENT_ID", "client123")
    monkeypatch.setenv("COGNITO_DOMAIN", "https://foodchain.auth.us-east-1.amazoncognito.com")
    config = auth_config.get()
    assert config["issuer"] == "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_abc"
    assert TestClient(app).get("/auth/config").json() == {
        "enabled": True, "domain": "https://foodchain.auth.us-east-1.amazoncognito.com",
        "clientId": "client123", "region": "us-east-1"}


def test_secret_on_aws_is_read_once(monkeypatch):
    calls = []

    class FakeClient:
        def get_secret_value(self, SecretId):
            calls.append(SecretId)
            return {"SecretString": json.dumps({"userPoolId": "us-east-1_xyz", "clientId": "c9",
                                                "domain": "https://d.auth.us-east-1.amazoncognito.com",
                                                "region": "us-east-1"})}

    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=lambda service: FakeClient()))
    monkeypatch.setenv("AUTH_CONFIG_SECRET", "foodchain/auth-config")
    assert auth_config.get()["clientId"] == "c9"
    assert auth_config.get()["userPoolId"] == "us-east-1_xyz"
    assert calls == ["foodchain/auth-config"]  # cached after the first read
    assert "secret" not in json.dumps(auth_config.public()).lower()


def test_unreadable_secret_disables_login_instead_of_failing(monkeypatch):
    class Denied:
        def get_secret_value(self, SecretId):
            raise RuntimeError("AccessDeniedException")

    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=lambda service: Denied()))
    monkeypatch.setenv("AUTH_CONFIG_SECRET", "foodchain/auth-config")
    assert auth_config.get() is None
    assert TestClient(app).get("/auth/config").json() == {"enabled": False}
