"""API smoke tests for productized routes."""

from fastapi.testclient import TestClient

from app.main import app


def test_health_endpoint_returns_versioned_ok_response() -> None:
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"]


def test_openapi_schema_contains_product_spine_tags() -> None:
    with TestClient(app) as client:
        response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    tags = {
        tag
        for path in schema["paths"].values()
        for method in path.values()
        for tag in method.get("tags", [])
    }

    assert "产品线/客户" in tags
    assert "统一事项池" in tags
