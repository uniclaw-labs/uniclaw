"""Tests for the FastAPI endpoints."""

import pytest

from tests.conftest import AUTH_HEADER

pytestmark = pytest.mark.asyncio


async def test_health(app_client):
    resp = await app_client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


async def test_auth_status(app_client):
    resp = await app_client.get("/auth/status", headers=AUTH_HEADER)
    assert resp.status_code == 200
    data = resp.json()
    assert data["authenticated"] is True
    assert data["vehicle_id"] == "TEST123"


async def test_auth_status_no_token(app_client):
    resp = await app_client.get("/auth/status")
    assert resp.status_code == 401


async def test_auth_status_bad_token(app_client):
    resp = await app_client.get(
        "/auth/status", headers={"Authorization": "Bearer wrong-token"}
    )
    assert resp.status_code == 401


async def test_vehicle_status(app_client, mock_kia_client):
    resp = await app_client.get("/vehicle/status", headers=AUTH_HEADER)
    assert resp.status_code == 200
    data = resp.json()
    assert data["battery_percent"] == 78
    assert data["doors_locked"] is True
    assert data["ev_range_miles"] == 215.5
    assert data["climate_on"] is False
    assert data["location"]["lat"] == 37.4988
    assert data["odometer"] == 12500
    mock_kia_client.get_cached_vehicle_status.assert_called_once_with("TEST123")


async def test_vehicle_lock(app_client, mock_kia_client):
    resp = await app_client.post("/vehicle/lock", headers=AUTH_HEADER)
    assert resp.status_code == 200
    assert "Lock" in resp.json()["message"]
    mock_kia_client.lock.assert_called_once_with("TEST123")


async def test_vehicle_unlock(app_client, mock_kia_client):
    resp = await app_client.post("/vehicle/unlock", headers=AUTH_HEADER)
    assert resp.status_code == 200
    assert "Unlock" in resp.json()["message"]
    mock_kia_client.unlock.assert_called_once_with("TEST123")


async def test_climate_start_defaults(app_client, mock_kia_client):
    resp = await app_client.post(
        "/vehicle/climate/start",
        headers=AUTH_HEADER,
        json={"temp": 72},
    )
    assert resp.status_code == 200
    assert "72°F" in resp.json()["message"]
    mock_kia_client.start_climate.assert_called_once()


async def test_climate_stop(app_client, mock_kia_client):
    resp = await app_client.post("/vehicle/climate/stop", headers=AUTH_HEADER)
    assert resp.status_code == 200
    mock_kia_client.stop_climate.assert_called_once_with("TEST123")


async def test_charge_start(app_client, mock_kia_client):
    resp = await app_client.post("/vehicle/charge/start", headers=AUTH_HEADER)
    assert resp.status_code == 200
    mock_kia_client.start_charge.assert_called_once_with("TEST123")


async def test_charge_stop(app_client, mock_kia_client):
    resp = await app_client.post("/vehicle/charge/stop", headers=AUTH_HEADER)
    assert resp.status_code == 200
    mock_kia_client.stop_charge.assert_called_once_with("TEST123")


async def test_charge_limits(app_client, mock_kia_client):
    resp = await app_client.post(
        "/vehicle/charge/limits",
        headers=AUTH_HEADER,
        json={"ac": 80, "dc": 90},
    )
    assert resp.status_code == 200
    assert "80%" in resp.json()["message"]
    mock_kia_client.set_charge_limits.assert_called_once_with(
        vehicle_id="TEST123", ac_limit=80, dc_limit=90
    )


async def test_vehicle_refresh(app_client, mock_kia_client):
    resp = await app_client.post("/vehicle/refresh", headers=AUTH_HEADER)
    assert resp.status_code == 200
    mock_kia_client.request_vehicle_data_sync.assert_called_once_with("TEST123")


async def test_vehicle_list(app_client, mock_kia_client):
    resp = await app_client.get("/vehicle/list", headers=AUTH_HEADER)
    assert resp.status_code == 200
    vehicles = resp.json()["vehicles"]
    assert len(vehicles) == 1
    assert vehicles[0]["id"] == "TEST123"
    assert vehicles[0]["name"] == "Test EV9"


async def test_action_status(app_client, mock_kia_client):
    resp = await app_client.get("/vehicle/action/status", headers=AUTH_HEADER)
    assert resp.status_code == 200
    assert resp.json()["finished"] is True
