from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_hello_uses_name():
    response = client.get("/hello", params={"name": "Jordi"})
    assert response.status_code == 200
    assert "Jordi" in response.json()["message"]
