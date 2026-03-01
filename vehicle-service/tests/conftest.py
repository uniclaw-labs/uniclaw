"""Shared fixtures for vehicle-service tests."""

import asyncio
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

# Set required env vars before importing the app
os.environ.setdefault("KIA_USERNAME", "test@example.com")
os.environ.setdefault("KIA_PASSWORD", "testpass")
os.environ.setdefault("KIA_VEHICLE_ID", "TEST123")
os.environ.setdefault("VEHICLE_API_TOKEN", "test-token")
os.environ.setdefault("KIA_OTP_NOTIFY_TYPE", "EMAIL")
os.environ.setdefault("TOKEN_PERSIST_PATH", "/tmp/test_vehicle_session.json")


@pytest.fixture
def mock_kia_client():
    """A mock KiaClient that doesn't make real API calls."""
    client = MagicMock()
    client.session_id = "fake-sid"
    client.refresh_token = "fake-rmtoken"
    client.device_id = "fake-device"
    client.otp_key = None
    client.vehicles = [
        {"vehicleIdentifier": "TEST123", "vehicleKey": "vk-123", "nickName": "Test EV9"}
    ]

    client.get_vehicles = AsyncMock(return_value=client.vehicles)
    client.get_cached_vehicle_status = AsyncMock(return_value=_sample_vehicle_status())
    client.lock = AsyncMock(return_value={"xid": "action-1"})
    client.unlock = AsyncMock(return_value={"xid": "action-2"})
    client.start_climate = AsyncMock(return_value={"xid": "action-3"})
    client.stop_climate = AsyncMock(return_value={"xid": "action-4"})
    client.start_charge = AsyncMock(return_value={"xid": "action-5"})
    client.stop_charge = AsyncMock(return_value={"xid": "action-6"})
    client.set_charge_limits = AsyncMock(return_value={})
    client.request_vehicle_data_sync = AsyncMock(return_value={"xid": "action-7"})
    client.check_last_action_finished = AsyncMock(return_value=True)
    client.refresh_with_token = AsyncMock(return_value=True)
    client.login_with_password = AsyncMock(return_value={})
    client.save_session = MagicMock()
    client.close = AsyncMock()
    client.find_vehicle_key = MagicMock(return_value="vk-123")

    return client


@pytest.fixture
async def app_client(mock_kia_client):
    """An async HTTP test client with a mocked auth manager."""
    from vehicle_service.auth import AuthManager
    from vehicle_service.main import app

    mgr = AuthManager(
        username="test@example.com",
        password="testpass",
        vehicle_id="TEST123",
        token_path="/tmp/test_vehicle_session.json",
    )
    mgr.client = mock_kia_client
    mgr._authenticated = True

    # Patch the global auth_manager
    import vehicle_service.main as main_mod

    main_mod.auth_manager = mgr

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


AUTH_HEADER = {"Authorization": "Bearer test-token"}


def _sample_vehicle_status():
    """Return a realistic nested vehicle status response."""
    return {
        "lastVehicleInfo": {
            "vehicleStatusRpt": {
                "vehicleStatus": {
                    "evStatus": {
                        "batteryStatus": 78,
                        "batteryCharge": False,
                        "batteryPlugin": 0,
                        "batteryPrecondition": False,
                        "remainChargeTime": [
                            {"timeInterval": {"value": 45}}
                        ],
                        "targetSOC": [
                            {"plugType": 0, "targetSOClevel": 90},
                            {"plugType": 1, "targetSOClevel": 80},
                        ],
                        "drvDistance": [
                            {
                                "rangeByFuel": {
                                    "evModeRange": {"value": 215.5},
                                    "gasModeRange": {"value": None},
                                    "totalAvailableRange": {"value": 215.5},
                                }
                            }
                        ],
                    },
                    "doorLock": True,
                    "doorStatus": {
                        "frontLeft": 0,
                        "frontRight": 0,
                        "backLeft": 0,
                        "backRight": 0,
                        "trunk": 0,
                        "hood": 0,
                    },
                    "engine": False,
                    "climate": {
                        "airCtrl": False,
                        "airTemp": {"value": "72"},
                        "defrost": False,
                    },
                    "batteryStatus": {"stateOfCharge": 92},
                    "tirePressure": {"all": False},
                    "lowFuelLight": False,
                    "syncDate": {"utc": "2026-02-20T12:00:00Z"},
                }
            },
            "location": {
                "coord": {"lat": 37.4988, "lon": -122.2536}
            },
        },
        "vehicleConfig": {
            "vehicleDetail": {
                "vehicle": {"mileage": 12500}
            }
        },
    }
