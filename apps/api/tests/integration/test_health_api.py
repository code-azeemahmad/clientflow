from fastapi.testclient import TestClient

from app.main import create_app


def test_healthz_returns_ok(client: TestClient) -> None:
    response = client.get("/api/v1/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_healthz_sets_no_cookies(client: TestClient) -> None:
    response = client.get("/api/v1/healthz")

    assert "set-cookie" not in response.headers


def test_healthz_is_only_served_under_api_prefix(client: TestClient) -> None:
    response = client.get("/healthz")

    assert response.status_code == 404


def test_healthz_rejects_mutating_methods(client: TestClient) -> None:
    response = client.post("/api/v1/healthz")

    assert response.status_code == 405


def test_openapi_uses_route_names_as_operation_ids(client: TestClient) -> None:
    schema = client.get("/api/openapi.json").json()

    assert schema["paths"]["/api/v1/healthz"]["get"]["operationId"] == "healthz"


def test_openapi_operation_ids_are_unique() -> None:
    # RTK Query codegen silently overwrites hooks that share an operationId.
    schema = create_app().openapi()
    operation_ids = [
        operation["operationId"]
        for path_item in schema["paths"].values()
        for operation in path_item.values()
    ]

    assert len(operation_ids) == len(set(operation_ids))
