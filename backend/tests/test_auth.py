"""Authentication and per-device token management tests."""

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.models import DeviceTokenModel


def test_health_is_unauthenticated(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "server_time" in body


def test_protected_endpoint_rejects_missing_and_bad_tokens(client: TestClient) -> None:
    assert client.get("/api/v1/tasks").status_code == 401
    resp = client.get("/api/v1/tasks", headers={"Authorization": "Bearer wrong"})
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "unauthorized"


def test_device_token_lifecycle_and_hashing(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    created = client.post(
        "/api/v1/auth/tokens", json={"name": "Android Phone"}, headers=admin_headers
    )
    assert created.status_code == 201
    data = created.json()
    token_id = data["id"]
    raw_token = data["token"]
    assert raw_token.startswith("ppa_")

    # Plaintext token must never be stored in the database.
    with client.app.state.session_factory() as session:
        record = session.scalar(select(DeviceTokenModel).where(DeviceTokenModel.id == token_id))
        assert record is not None
        assert record.token_hash != raw_token
        assert len(record.token_hash) == 64

    # Device token works for client endpoints, NOT admin endpoints.
    dev_headers = {"Authorization": f"Bearer {raw_token}"}
    assert client.get("/api/v1/tasks", headers=dev_headers).status_code == 200
    assert client.get("/api/v1/auth/tokens", headers=dev_headers).status_code == 403

    # Listing tokens never reveals plaintext token.
    listing = client.get("/api/v1/auth/tokens", headers=admin_headers)
    assert listing.status_code == 200
    assert all("token" not in item for item in listing.json()["tokens"])

    # Revoking immediately blocks the token.
    revoked = client.delete(f"/api/v1/auth/tokens/{token_id}", headers=admin_headers)
    assert revoked.status_code == 204
    assert client.get("/api/v1/tasks", headers=dev_headers).status_code == 401
