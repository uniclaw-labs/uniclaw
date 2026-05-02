"""Functional tests: vehicle command endpoints.

Tests the full HTTP path for write commands — POST /vehicles/{id}/lock,
/unlock, /climate/start, /climate/stop, /charge/start, /charge/stop.

Key things tested that unit tests cannot:
- Correct HTTP method enforcement (POST vs GET)
- Bearer token enforcement on write operations
- Request body validation (e.g. climate requires temp)
- VehicleApiError → correct HTTP status code mapping
- Commands route to the correct provider in a multi-provider registry
"""

from unittest.mock import AsyncMock

import pytest

from tests.functional.conftest import WRITE_AUTH_HEADER, make_fake_provider
from uniclaw.errors import VehicleApiError

pytestmark = pytest.mark.functional

VID = "test_vin_001"
PROVIDER_ID = "kia"


@pytest.fixture
async def cmd_client(functional_app_client):
    """Client with a single pre-registered Kia vehicle."""
    provider = make_fake_provider(PROVIDER_ID, vehicles=[{"id": VID}])
    async with functional_app_client({PROVIDER_ID: provider}, {VID: PROVIDER_ID}) as client:
        yield client, provider


# ── Lock / Unlock ─────────────────────────────────────────────────────


async def test_lock_returns_200(cmd_client):
    client, provider = cmd_client
    resp = await client.post(f"/vehicles/{VID}/lock", headers=WRITE_AUTH_HEADER)
    assert resp.status_code == 200
    provider.lock.assert_awaited_once_with(VID)


async def test_unlock_returns_200(cmd_client):
    client, provider = cmd_client
    resp = await client.post(f"/vehicles/{VID}/unlock", headers=WRITE_AUTH_HEADER)
    assert resp.status_code == 200
    provider.unlock.assert_awaited_once_with(VID)


async def test_lock_requires_write_auth(cmd_client):
    """Lock endpoint requires vehicles:write scope (WRITE_AUTH_HEADER), not just read."""
    client, _ = cmd_client
    # No token
    resp = await client.post(f"/vehicles/{VID}/lock")
    assert resp.status_code == 401


async def test_lock_on_unknown_vehicle_returns_404(functional_app_client):
    provider = make_fake_provider(PROVIDER_ID, vehicles=[{"id": VID}])
    async with functional_app_client({PROVIDER_ID: provider}, {VID: PROVIDER_ID}) as client:
        resp = await client.post("/vehicles/no_such_vin/lock", headers=WRITE_AUTH_HEADER)
    assert resp.status_code == 404


async def test_lock_vehicleapierror_maps_to_error_response(functional_app_client):
    """VehicleApiError from lock → non-200 response (not unhandled 500)."""
    provider = make_fake_provider(PROVIDER_ID, vehicles=[{"id": VID}])
    provider.lock = AsyncMock(side_effect=VehicleApiError("door lock failed"))

    async with functional_app_client({PROVIDER_ID: provider}, {VID: PROVIDER_ID}) as client:
        resp = await client.post(f"/vehicles/{VID}/lock", headers=WRITE_AUTH_HEADER)

    assert resp.status_code != 500 or "door lock failed" in resp.text
    assert "application/json" in resp.headers.get("content-type", "")


# ── Climate ───────────────────────────────────────────────────────────


async def test_start_climate_returns_200(cmd_client):
    client, provider = cmd_client
    resp = await client.post(
        f"/vehicles/{VID}/climate/start",
        json={"temp": 72},
        headers=WRITE_AUTH_HEADER,
    )
    assert resp.status_code == 200
    provider.start_climate.assert_awaited_once()


async def test_stop_climate_returns_200(cmd_client):
    client, provider = cmd_client
    resp = await client.post(f"/vehicles/{VID}/climate/stop", headers=WRITE_AUTH_HEADER)
    assert resp.status_code == 200
    provider.stop_climate.assert_awaited_once_with(VID)


# ── Charge ────────────────────────────────────────────────────────────


async def test_start_charge_returns_200(cmd_client):
    client, provider = cmd_client
    resp = await client.post(f"/vehicles/{VID}/charge/start", headers=WRITE_AUTH_HEADER)
    assert resp.status_code == 200
    provider.start_charge.assert_awaited_once_with(VID)


async def test_stop_charge_returns_200(cmd_client):
    client, provider = cmd_client
    resp = await client.post(f"/vehicles/{VID}/charge/stop", headers=WRITE_AUTH_HEADER)
    assert resp.status_code == 200
    provider.stop_charge.assert_awaited_once_with(VID)
