"""Tests for the FastAPI endpoints."""

import pytest

from tests.conftest import AUTH_HEADER, WRITE_AUTH_HEADER

pytestmark = pytest.mark.asyncio


async def _confirm_headers(app_client, action: str, params: dict | None = None) -> dict[str, str]:
    intent = await app_client.post(
        "/vehicles/TEST123/intent",
        headers=WRITE_AUTH_HEADER,
        json={"action": action, "params": params or {}},
    )
    assert intent.status_code == 200
    intent_data = intent.json()

    approved = await app_client.post(
        f"/vehicles/TEST123/intent/{intent_data['intent_id']}/approve",
        headers=WRITE_AUTH_HEADER,
        json={"approval_method": intent_data["policy"]},
    )
    assert approved.status_code == 200
    return {**WRITE_AUTH_HEADER, "X-Confirm-Token": approved.json()["confirm_token"]}


async def test_health(app_client):
    resp = await app_client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


# ── Provider endpoints ─────────────────────────────────────────────


async def test_providers_list(app_client):
    resp = await app_client.get("/providers", headers=AUTH_HEADER)
    assert resp.status_code == 200
    providers = resp.json()["providers"]
    assert len(providers) == 1
    assert providers[0]["id"] == "kia"
    assert providers[0]["authenticated"] is True


async def test_provider_auth_status(app_client):
    resp = await app_client.get("/providers/kia/auth/status", headers=AUTH_HEADER)
    assert resp.status_code == 200
    data = resp.json()
    assert data["authenticated"] is True
    assert data["vehicle_id"] == "TEST123"


async def test_provider_auth_status_no_token(app_client):
    resp = await app_client.get("/providers/kia/auth/status")
    assert resp.status_code == 401


async def test_provider_auth_status_bad_token(app_client):
    resp = await app_client.get(
        "/providers/kia/auth/status",
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert resp.status_code == 401


async def test_provider_not_found(app_client):
    resp = await app_client.get("/providers/tesla/auth/status", headers=AUTH_HEADER)
    assert resp.status_code == 404


# ── Vehicle endpoints ──────────────────────────────────────────────


async def test_vehicles_list(app_client):
    resp = await app_client.get("/vehicles", headers=AUTH_HEADER)
    assert resp.status_code == 200
    vehicles = resp.json()["vehicles"]
    assert len(vehicles) == 1
    assert vehicles[0]["id"] == "TEST123"
    assert vehicles[0]["name"] == "Test EV9"
    assert vehicles[0]["provider"] == "kia"


async def test_vehicle_status(app_client, mock_kia_client):
    resp = await app_client.get("/vehicles/TEST123/status", headers=AUTH_HEADER)
    assert resp.status_code == 200
    data = resp.json()
    assert data["battery_percent"] == 78
    assert data["doors_locked"] is True
    assert data["ev_range_miles"] == 215.5
    assert data["climate_on"] is False
    assert data["location"]["lat"] == 37.4988
    assert data["odometer"] == 12500
    mock_kia_client.get_cached_vehicle_status.assert_called_once_with("TEST123")


async def test_vehicle_not_found(app_client):
    resp = await app_client.get("/vehicles/UNKNOWN/status", headers=AUTH_HEADER)
    assert resp.status_code == 404


async def test_vehicle_lock(app_client, mock_kia_client):
    resp = await app_client.post(
        "/vehicles/TEST123/lock", headers=await _confirm_headers(app_client, "lock")
    )
    assert resp.status_code == 200
    assert "Lock" in resp.json()["message"]
    mock_kia_client.lock.assert_called_once_with("TEST123")


async def test_vehicle_unlock(app_client, mock_kia_client):
    resp = await app_client.post(
        "/vehicles/TEST123/unlock", headers=await _confirm_headers(app_client, "unlock")
    )
    assert resp.status_code == 200
    assert "Unlock" in resp.json()["message"]
    mock_kia_client.unlock.assert_called_once_with("TEST123")


async def test_climate_start_defaults(app_client, mock_kia_client):
    headers = await _confirm_headers(
        app_client,
        "climate_start",
        {"temp": 72},
    )
    resp = await app_client.post(
        "/vehicles/TEST123/climate/start",
        headers=headers,
        json={"temp": 72},
    )
    assert resp.status_code == 200
    assert "72°F" in resp.json()["message"]
    mock_kia_client.start_climate.assert_called_once()


async def test_climate_stop(app_client, mock_kia_client):
    resp = await app_client.post(
        "/vehicles/TEST123/climate/stop",
        headers=await _confirm_headers(app_client, "climate_stop"),
    )
    assert resp.status_code == 200
    mock_kia_client.stop_climate.assert_called_once_with("TEST123")


async def test_charge_start(app_client, mock_kia_client):
    resp = await app_client.post(
        "/vehicles/TEST123/charge/start",
        headers=await _confirm_headers(app_client, "charge_start"),
    )
    assert resp.status_code == 200
    mock_kia_client.start_charge.assert_called_once_with("TEST123")


async def test_charge_stop(app_client, mock_kia_client):
    resp = await app_client.post(
        "/vehicles/TEST123/charge/stop",
        headers=await _confirm_headers(app_client, "charge_stop"),
    )
    assert resp.status_code == 200
    mock_kia_client.stop_charge.assert_called_once_with("TEST123")


async def test_charge_limits(app_client, mock_kia_client):
    body = {"ac": 80, "dc": 90}
    resp = await app_client.post(
        "/vehicles/TEST123/charge/limits",
        headers=await _confirm_headers(app_client, "charge_limits", body),
        json=body,
    )
    assert resp.status_code == 200
    assert "80%" in resp.json()["message"]
    mock_kia_client.set_charge_limits.assert_called_once_with(
        vehicle_id="TEST123", ac_limit=80, dc_limit=90
    )


async def test_vehicle_refresh(app_client, mock_kia_client):
    resp = await app_client.post("/vehicles/TEST123/refresh", headers=WRITE_AUTH_HEADER)
    assert resp.status_code == 200
    mock_kia_client.request_vehicle_data_sync.assert_called_once_with("TEST123")


async def test_action_status(app_client, mock_kia_client):
    resp = await app_client.get("/vehicles/TEST123/action/status", headers=AUTH_HEADER)
    assert resp.status_code == 200
    assert resp.json()["finished"] is True


# ── Vehicle delete ────────────────────────────────────────────────


async def test_vehicle_delete(app_client):
    resp = await app_client.delete("/vehicles/TEST123", headers=WRITE_AUTH_HEADER)
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    # Vehicle should be gone after deletion
    resp2 = await app_client.get("/vehicles", headers=AUTH_HEADER)
    assert len(resp2.json()["vehicles"]) == 0


async def test_vehicle_delete_not_found(app_client):
    resp = await app_client.delete("/vehicles/UNKNOWN", headers=WRITE_AUTH_HEADER)
    assert resp.status_code == 404


async def test_vehicle_delete_invalid_id(app_client):
    # Test that invalid characters in vehicle_id are rejected (path traversal prevention)
    # Use @ character which is invalid but won't cause path normalization
    resp = await app_client.delete("/vehicles/test@invalid", headers=WRITE_AUTH_HEADER)
    assert resp.status_code == 400


async def test_vehicle_delete_no_auth(app_client):
    resp = await app_client.delete("/vehicles/TEST123")
    assert resp.status_code == 401


# ── Security tests ───────────────────────────────────────────────


async def test_docs_disabled(app_client):
    """API docs should not be exposed."""
    for path in ("/docs", "/redoc", "/openapi.json"):
        resp = await app_client.get(path)
        assert resp.status_code == 404, f"{path} should return 404"
