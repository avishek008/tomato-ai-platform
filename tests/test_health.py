from fastapi.testclient import TestClient

from backend.gateway.main import app


client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")

    assert response.status_code == 200


def test_health_response():
    response = client.get("/health")

    data = response.json()

    assert data["status"] == "healthy"
    assert data["service"] == "tomato-ai-gateway"
    assert data["version"] == app.version


def test_invalid_endpoint():
    response = client.get("/invalid-endpoint")

    assert response.status_code == 404


def test_health_method_not_allowed():
    response = client.post("/health")

    assert response.status_code == 405