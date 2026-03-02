"""Tests for the Toyota provider adapter and client.

Source: providers.toyota.adapter, providers.toyota.client
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.provider import VehicleInfo
from tests.helpers.aiohttp_mocks import (
    MockResponse, make_mock_session, make_multi_response_session,
)
from tests.providers.conftest import (
    make_custom_adapter, assert_normalized_status,
    EXPECTED_STATUS_KEYS, EXPECTED_DOOR_KEYS,
)


# -- Shared helpers --------------------------------------------------------

EXPECTED_STATUS_KEYS_LOCAL = {
    "battery_percent", "is_charging", "is_plugged_in", "battery_preconditioning",
    "charge_remaining_minutes", "charge_limits", "ev_range_miles",
    "fuel_range_miles", "total_range_miles", "doors_locked", "doors",
    "engine_on", "climate_on", "climate_temp", "defrost_on", "location",
    "odometer", "battery_12v_percent", "tire_pressure_warning",
    "low_fuel_light", "last_synced",
}
EXPECTED_DOOR_KEYS_LOCAL = {"front_left", "front_right", "back_left", "back_right", "trunk", "hood"}

VID = "TEST_VIN_123"


def _assert_normalized(result: dict):
    """Verify the result has all expected keys and sub-structure."""
    assert set(result.keys()) == EXPECTED_STATUS_KEYS_LOCAL
    assert set(result["doors"].keys()) == EXPECTED_DOOR_KEYS_LOCAL
    assert set(result["charge_limits"].keys()) == {"ac", "dc"}
    assert set(result["location"].keys()) == {"lat", "lon"}


def _assert_normalized_status(status: dict) -> None:
    """Verify all expected keys are present in the normalized status dict."""
    assert isinstance(status, dict)
    assert EXPECTED_STATUS_KEYS <= set(status.keys()), (
        f"Missing keys: {EXPECTED_STATUS_KEYS - set(status.keys())}"
    )
    assert isinstance(status["doors"], dict)
    assert EXPECTED_DOOR_KEYS <= set(status["doors"].keys()), (
        f"Missing door keys: {EXPECTED_DOOR_KEYS - set(status['doors'].keys())}"
    )
    assert isinstance(status["location"], dict)
    assert "lat" in status["location"]
    assert "lon" in status["location"]
    assert isinstance(status["charge_limits"], dict)
    assert "ac" in status["charge_limits"]
    assert "dc" in status["charge_limits"]


def _make_custom_provider(cls, *, authenticated=True):
    """Instantiate a custom-client adapter bypassing __init__."""
    obj = cls.__new__(cls)
    obj._authenticated = authenticated
    obj._login_error = None
    obj._client = AsyncMock()
    return obj



import ssl
import time
import json

def _make_client(cls, **extra):
    """Instantiate a client using __new__ to skip __init__ side-effects."""
    c = cls.__new__(cls)
    c._session = None
    c._ssl = MagicMock()
    c._access_token = "tok"
    c._refresh_token = "rtok"
    c._token_expiry = time.time() + 9999
    c._last_request_time = 0.0
    for k, v in extra.items():
        setattr(c, k, v)
    return c


def _make_custom(cls, **extra):
    """Alias for make_custom_adapter with extra attrs."""
    obj = cls.__new__(cls)
    obj._authenticated = True
    obj._login_error = None
    obj._client = AsyncMock()
    for k, v in extra.items():
        setattr(obj, k, v)
    return obj


import aiohttp

# Patch SSL globally so no real SSL context is created
_mock_ssl = MagicMock(spec=ssl.SSLContext)


@pytest.fixture(autouse=True)
def _patch_ssl():
    with patch("ssl.create_default_context", return_value=_mock_ssl):
        yield


def _make(cls, *, authenticated=True):
    """Instantiate a custom adapter without calling __init__."""
    obj = cls.__new__(cls)
    obj._authenticated = authenticated
    obj._login_error = None
    obj._client = AsyncMock()
    return obj


# ── Client Tests ────────────────────────────────────────────────

# Source: tests/test_custom_clients.py
class TestToyotaClient:
    """Toyota-specific tests: region config, auth, refresh, commands."""

    @pytest.fixture
    def client(self):
        with patch("providers.toyota.client._build_ssl_context", return_value=MagicMock()):
            from providers.toyota.client import ToyotaClient
            return ToyotaClient("user", "pass", region="NA")

    def test_region_config_na(self, client):
        assert "toyota.com" in client._auth_url
        assert client._client_id == "toyota-oneapp-prod"

    def test_region_config_eu(self):
        with patch("providers.toyota.client._build_ssl_context", return_value=MagicMock()):
            from providers.toyota.client import ToyotaClient
            c = ToyotaClient("u", "p", region="EU")
            assert "toyota-europe" in c._auth_url

    def test_region_config_fallback(self):
        with patch("providers.toyota.client._build_ssl_context", return_value=MagicMock()):
            from providers.toyota.client import ToyotaClient
            c = ToyotaClient("u", "p", region="XX")
            assert c._client_id == "toyota-oneapp-prod"  # falls back to NA

    @pytest.mark.asyncio
    async def test_authenticate_success(self, client):
        session = make_mock_session(200, json_data={
            "access_token": "toy-tok", "refresh_token": "toy-ref",
            "user_id": "uid-1", "expires_in": 3600
        })
        client._session = session
        result = await client.authenticate()
        assert result is True
        assert client._access_token == "toy-tok"
        assert client._user_id == "uid-1"

    @pytest.mark.asyncio
    async def test_authenticate_failure(self, client):
        session = make_mock_session(401, text="bad")
        client._session = session
        with pytest.raises(AuthError, match="Toyota login failed"):
            await client.authenticate()

    @pytest.mark.asyncio
    async def test_authenticate_no_access_token(self, client):
        session = make_mock_session(200, json_data={"refresh_token": "rt"})
        client._session = session
        with pytest.raises(AuthError, match="did not return an access token"):
            await client.authenticate()

    @pytest.mark.asyncio
    async def test_refresh_auth_success(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(200, json_data={
            "access_token": "new-tok", "expires_in": 3600
        })
        client._session = session
        result = await client.refresh_auth()
        assert result is True

    @pytest.mark.asyncio
    async def test_refresh_auth_no_token(self, client):
        client._refresh_token = None
        result = await client.refresh_auth()
        assert result is False

    @pytest.mark.asyncio
    async def test_refresh_auth_failure(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(401, text="bad")
        client._session = session
        result = await client.refresh_auth()
        assert result is False

    def test_is_token_valid(self, client):
        assert client.is_token_valid is False
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        assert client.is_token_valid is True

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"vehicles": [{"vin": "TOY1"}]})
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_lock(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-1"})
        client._session = session
        await client.lock("VIN1")
        assert client.last_command_id == "cmd-1"

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-2"})
        client._session = session
        await client.unlock("VIN1")

    @pytest.mark.asyncio
    async def test_start_climate(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-3"})
        client._session = session
        await client.start_climate("VIN1", temp_f=72)

    @pytest.mark.asyncio
    async def test_stop_climate(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-4"})
        client._session = session
        await client.stop_climate("VIN1")

    @pytest.mark.asyncio
    async def test_start_charge(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-5"})
        client._session = session
        await client.start_charge("VIN1")

    @pytest.mark.asyncio
    async def test_stop_charge(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-6"})
        client._session = session
        await client.stop_charge("VIN1")

    @pytest.mark.asyncio
    async def test_set_charge_schedule(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={})
        client._session = session
        await client.set_charge_schedule("VIN1", ac_limit=80, dc_limit=90)

    @pytest.mark.asyncio
    async def test_request_refresh(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={})
        client._session = session
        await client.request_refresh("VIN1")

    @pytest.mark.asyncio
    async def test_check_command_status_no_command(self, client):
        client.last_command_id = None
        result = await client.check_command_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_command_status_completed(self, client):
        client.last_command_id = "cmd-1"
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"status": "COMPLETED"})
        client._session = session
        result = await client.check_command_status("VIN1")
        assert result is True

    def test_auth_headers(self, client):
        client._access_token = "tok"
        headers = client._auth_headers()
        assert headers["X-Brand"] == "T"
        assert "X-Device-Id" in headers


# Source: tests/test_client_deep_1.py
class TestToyotaClient_ClientDeep1:
    """Tests for providers.toyota.client.ToyotaClient."""

    def _make(self):
        from providers.toyota.client import ToyotaClient
        c = _make_client(ToyotaClient)
        c.username = "user"
        c.password = "pass"
        c.region = "NA"
        c._auth_url = "https://api.toyota.com/v1/auth/token"
        c._api_url = "https://api.toyota.com"
        c._client_id = "toyota-oneapp-prod"
        c._user_id = "user123"
        c._device_id = "dev-uuid"
        c.vehicles = []
        c.last_command_id = None
        return c

    # -- Lines 46-47: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.toyota.client import _build_ssl_context
        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # -- Line 108: _handle_response 403
    @pytest.mark.asyncio
    async def test_handle_response_403(self):
        c = self._make()
        resp = MockResponse(403, text="Forbidden")
        with pytest.raises(AuthError, match="Toyota API access forbidden"):
            await c._handle_response(resp)

    # -- Line 111: _handle_response 204 returns {}
    @pytest.mark.asyncio
    async def test_handle_response_204(self):
        c = self._make()
        resp = MockResponse(204, text="")
        result = await c._handle_response(resp)
        assert result == {}

    # -- Line 125: _handle_response non-JSON with status < 400 returns {}
    @pytest.mark.asyncio
    async def test_handle_response_non_json_200(self):
        c = self._make()
        resp = MockResponse(200, text="not json")
        result = await c._handle_response(resp)
        assert result == {}

    # -- Line 125: _handle_response non-JSON with status >= 400
    @pytest.mark.asyncio
    async def test_handle_response_non_json_400(self):
        c = self._make()
        resp = MockResponse(500, text="server error")
        with pytest.raises(VehicleApiError, match="Toyota API error"):
            await c._handle_response(resp)

    # -- Line 170: authenticate network error
    @pytest.mark.asyncio
    async def test_authenticate_network_error(self):
        import aiohttp
        c = self._make()
        c._access_token = None
        session = MagicMock()
        for m in ("get", "post", "put", "request"):
            getattr(session, m).side_effect = aiohttp.ClientError("fail")
        session.close = AsyncMock()
        session.closed = False
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Toyota login connection error"):
            await c.authenticate()

    # -- Lines 215-217: refresh_auth connection error returns False
    @pytest.mark.asyncio
    async def test_refresh_auth_connection_error(self):
        import aiohttp
        c = self._make()
        session = MagicMock()
        for m in ("get", "post", "put", "request"):
            getattr(session, m).side_effect = aiohttp.ClientError("fail")
        session.close = AsyncMock()
        session.closed = False
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # -- Line 225: refresh_auth no access_token returns False
    @pytest.mark.asyncio
    async def test_refresh_auth_no_access_token(self):
        c = self._make()
        token_data = {"expires_in": 3600}
        session = make_mock_session(200, json_data=token_data)
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # -- Lines 236-238: _ensure_auth calls authenticate if refresh fails
    @pytest.mark.asyncio
    async def test_ensure_auth_refresh_fails_authenticates(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = "rtok"
        c.refresh_auth = AsyncMock(return_value=False)
        c.authenticate = AsyncMock(return_value=True)
        await c._ensure_auth()
        c.authenticate.assert_awaited_once()

    # -- Line 280: get_vehicles returns dict as single-item list
    @pytest.mark.asyncio
    async def test_get_vehicles_dict_payload(self):
        c = self._make()
        c._get = AsyncMock(return_value={"payload": {"vin": "VIN1"}})
        result = await c.get_vehicles()
        assert result == [{"vin": "VIN1"}]

    # -- Lines 288-289: get_vehicle_status
    @pytest.mark.asyncio
    async def test_get_vehicle_status(self):
        c = self._make()
        c._get = AsyncMock(return_value={"battery": 80})
        result = await c.get_vehicle_status("VIN1")
        assert result == {"battery": 80}

    # -- Lines 293-297: get_vehicle_location with error
    @pytest.mark.asyncio
    async def test_get_vehicle_location_error(self):
        c = self._make()
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        result = await c.get_vehicle_location("VIN1")
        assert result == {}

    @pytest.mark.asyncio
    async def test_get_vehicle_location_success(self):
        c = self._make()
        c._get = AsyncMock(return_value={"lat": 1.0, "lon": 2.0})
        result = await c.get_vehicle_location("VIN1")
        assert result == {"lat": 1.0, "lon": 2.0}

    # -- Lines 301-305: get_vehicle_health with error
    @pytest.mark.asyncio
    async def test_get_vehicle_health_error(self):
        c = self._make()
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        result = await c.get_vehicle_health("VIN1")
        assert result == {}

    @pytest.mark.asyncio
    async def test_get_vehicle_health_success(self):
        c = self._make()
        c._get = AsyncMock(return_value={"engine": "ok"})
        result = await c.get_vehicle_health("VIN1")
        assert result == {"engine": "ok"}

    # -- Lines 309-329: get_full_status with errors
    @pytest.mark.asyncio
    async def test_get_full_status_all_errors(self):
        c = self._make()
        c.get_vehicle_status = AsyncMock(side_effect=VehicleApiError("s"))
        c.get_vehicle_location = AsyncMock(side_effect=VehicleApiError("l"))
        c.get_vehicle_health = AsyncMock(side_effect=VehicleApiError("h"))
        result = await c.get_full_status("VIN1")
        assert result["status"] == {}
        assert result["location"] == {}
        assert result["health"] == {}

    @pytest.mark.asyncio
    async def test_get_full_status_success(self):
        c = self._make()
        c.get_vehicle_status = AsyncMock(return_value={"s": 1})
        c.get_vehicle_location = AsyncMock(return_value={"l": 2})
        c.get_vehicle_health = AsyncMock(return_value={"h": 3})
        result = await c.get_full_status("VIN1")
        assert result["status"] == {"s": 1}
        assert result["location"] == {"l": 2}
        assert result["health"] == {"h": 3}

    # -- Lines 355-358: start_engine
    @pytest.mark.asyncio
    async def test_start_engine(self):
        c = self._make()
        c._post = AsyncMock(return_value={"commandId": "CMD1"})
        result = await c.start_engine("VIN1")
        assert c.last_command_id == "CMD1"

    # -- Lines 362-365: stop_engine
    @pytest.mark.asyncio
    async def test_stop_engine(self):
        c = self._make()
        c._post = AsyncMock(return_value={"commandId": "CMD2"})
        result = await c.stop_engine("VIN1")
        assert c.last_command_id == "CMD2"

    # -- Lines 445-446: check_command_status error returns True
    @pytest.mark.asyncio
    async def test_check_command_status_error(self):
        c = self._make()
        c.last_command_id = "CMD1"
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        result = await c.check_command_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_command_status_completed(self):
        c = self._make()
        c.last_command_id = "CMD1"
        c._get = AsyncMock(return_value={"status": "COMPLETED"})
        result = await c.check_command_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_command_status_pending(self):
        c = self._make()
        c.last_command_id = "CMD1"
        c._get = AsyncMock(return_value={"status": "PENDING"})
        result = await c.check_command_status("VIN1")
        assert result is False

    # -- Authenticate success
    @pytest.mark.asyncio
    async def test_authenticate_success(self):
        c = self._make()
        c._access_token = None
        token_data = {"access_token": "at", "refresh_token": "rt", "user_id": "u1", "expires_in": 3600}
        session = make_mock_session(200, json_data=token_data)
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.authenticate()
        assert result is True
        assert c._access_token == "at"

    # -- Authenticate no token
    @pytest.mark.asyncio
    async def test_authenticate_no_token(self):
        c = self._make()
        c._access_token = None
        token_data = {"expires_in": 3600}
        session = make_mock_session(200, json_data=token_data)
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Toyota did not return an access token"):
            await c.authenticate()

    # -- Authenticate HTTP error
    @pytest.mark.asyncio
    async def test_authenticate_http_error(self):
        c = self._make()
        c._access_token = None
        session = make_mock_session(401, text="Unauthorized")
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Toyota login failed"):
            await c.authenticate()

    # -- refresh_auth success
    @pytest.mark.asyncio
    async def test_refresh_auth_success(self):
        c = self._make()
        token_data = {"access_token": "at2", "expires_in": 3600}
        session = make_mock_session(200, json_data=token_data)
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is True

    # -- refresh_auth HTTP failure
    @pytest.mark.asyncio
    async def test_refresh_auth_http_failure(self):
        c = self._make()
        session = make_mock_session(401, text="fail")
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # -- refresh_auth no refresh token
    @pytest.mark.asyncio
    async def test_refresh_auth_no_refresh_token(self):
        c = self._make()
        c._refresh_token = None
        result = await c.refresh_auth()
        assert result is False



# ── Adapter: Lifecycle & Discovery ──────────────────────────────

# Source: tests/test_providers_adapters.py
class TestToyotaProvider:
    """Tests for the Toyota provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.toyota.adapter.ToyotaClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.toyota.adapter import ToyotaProvider

            p = ToyotaProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "toyota"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "VIN123", "nickName": "My Toyota", "modelName": "RAV4 Prime", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "toyota"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._client.get_full_status = AsyncMock(
            return_value={
                "status": {
                    "vehicleStatus": {
                        "electricVehicle": {"batteryLevel": 60},
                        "doors": {},
                        "lockStatus": "LOCKED",
                    }
                },
                "location": {"latitude": 35.0, "longitude": 135.0},
                "health": {},
            }
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        provider._client.start_climate = AsyncMock()
        provider._client.stop_climate = AsyncMock()
        provider._client.start_charge = AsyncMock()
        provider._client.stop_charge = AsyncMock()

        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")
        await provider.start_climate("VIN123")
        await provider.stop_climate("VIN123")
        await provider.start_charge("VIN123")
        await provider.stop_charge("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()
        provider._client.close.assert_awaited_once()


# Source: tests/test_adapter_status_custom.py
class TestToyotaAdapter:
    def _make_provider(self):
        from providers.toyota.adapter import ToyotaProvider
        p = ToyotaProvider.__new__(ToyotaProvider)
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.toyota.adapter import ToyotaProvider
        raw = {
            "status": {
                "vehicleStatus": {
                    "electricVehicle": {
                        "batteryLevel": 85,
                        "chargingStatus": "CHARGING",
                        "plugStatus": "CONNECTED",
                        "cruisingRange": {"value": "200"},
                        "remainingChargeTime": 90,
                        "acTargetPercent": 80,
                        "dcTargetPercent": 90,
                    },
                    "fuel": {
                        "cruisingRange": "300",
                        "fuelLevel": 5,
                    },
                    "doors": {
                        "driverDoor": {"status": "OPEN"},
                        "passengerDoor": {"status": "Closed"},
                        "rearLeftDoor": {"status": "Closed"},
                        "rearRightDoor": {"status": "Closed"},
                        "trunk": {"status": "Closed"},
                        "hood": {"status": "Closed"},
                        "overallLockStatus": "LOCKED",
                    },
                    "lockStatus": "LOCKED",
                    "engineStatus": "RUNNING",
                    "climateStatus": {"active": True, "temperature": 72},
                    "odometer": {"value": "50000"},
                    "tirePressure": {
                        "frontLeft": {"warning": True},
                    },
                    "battery12v": 12.5,
                    "lastUpdated": "2025-01-01T00:00:00Z",
                },
            },
            "location": {
                "location": {"latitude": "34.0", "longitude": "-118.0"},
            },
        }
        result = ToyotaProvider._parse_status(raw)
        _assert_normalized(result)
        assert result["battery_percent"] == 85
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["doors"]["front_left"] == 1
        assert result["doors_locked"] is True
        assert result["engine_on"] is True
        assert result["climate_on"] is True
        assert result["tire_pressure_warning"] is True
        assert result["low_fuel_light"] is True

    def test_parse_status_empty(self):
        from providers.toyota.adapter import ToyotaProvider
        result = ToyotaProvider._parse_status({})
        _assert_normalized(result)

    def test_parse_status_climate_string(self):
        from providers.toyota.adapter import ToyotaProvider
        raw = {
            "status": {
                "vehicleStatus": {
                    "climateStatus": "ACTIVE",
                    "fuel": {"cruisingRange": {"value": "100"}},
                },
            },
        }
        result = ToyotaProvider._parse_status(raw)
        assert result["climate_on"] is True
        # fuel_range_km is a dict that gets _safe_float'd
        assert result["fuel_range_miles"] is not None

    def test_parse_status_ev_only_range(self):
        from providers.toyota.adapter import ToyotaProvider
        raw = {
            "status": {
                "vehicleStatus": {
                    "electricVehicle": {"cruisingRange": "200"},
                },
            },
        }
        result = ToyotaProvider._parse_status(raw)
        assert result["ev_range_miles"] is not None
        assert result["total_range_miles"] == result["ev_range_miles"]

    def test_parse_status_fuel_only_range(self):
        from providers.toyota.adapter import ToyotaProvider
        raw = {
            "status": {
                "vehicleStatus": {
                    "fuel": {"cruisingRange": "300"},
                },
            },
        }
        result = ToyotaProvider._parse_status(raw)
        assert result["fuel_range_miles"] is not None
        assert result["total_range_miles"] == result["fuel_range_miles"]

    def test_safe_float_dict(self):
        from providers.toyota.adapter import _safe_float
        assert _safe_float({"value": "10"}) == 10.0
        assert _safe_float({"value": None}) is None

    def test_safe_int_dict(self):
        from providers.toyota.adapter import _safe_int
        assert _safe_int({"value": "10"}) == 10
        assert _safe_int({"value": None}) is None
        assert _safe_int("bad") is None

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        for method, client_method, msg in [
            ("lock", "lock", "Toyota lock failed"),
            ("unlock", "unlock", "Toyota unlock failed"),
            ("start_charge", "start_charge", "Toyota start charge failed"),
            ("stop_charge", "stop_charge", "Toyota stop charge failed"),
            ("start_climate", "start_climate", "Toyota start climate failed"),
            ("stop_climate", "stop_climate", "Toyota stop climate failed"),
        ]:
            getattr(p._client, client_method).side_effect = RuntimeError("err")
            with pytest.raises(VehicleApiError, match=msg):
                await getattr(p, method)("VIN1")

    @pytest.mark.asyncio
    async def test_set_charge_limits_error(self):
        p = self._make_provider()
        p._client.set_charge_schedule.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Toyota set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.request_refresh.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Toyota refresh failed"):
            await p.refresh_vehicle_data("VIN1")

    @pytest.mark.asyncio
    async def test_check_action_status_error(self):
        p = self._make_provider()
        p._client.check_command_status.side_effect = RuntimeError("err")
        result = await p.check_action_status("VIN1")
        assert result is True

    def test_properties(self):
        p = self._make_provider()
        assert p.otp_pending is False
        assert p.otp_destination is None

    @pytest.mark.asyncio
    async def test_close(self):
        p = self._make_provider()
        await p.close()
        p._client.close.assert_awaited_once()


# Source: tests/test_provider_adapters_extended.py
class TestToyotaProviderExtended:
    """Gap-fill tests for the Toyota provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.toyota.adapter.ToyotaClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.toyota.adapter import ToyotaProvider

            p = ToyotaProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    @pytest.mark.asyncio
    async def test_authenticate_auth_error(self, provider):
        provider._client.authenticate = AsyncMock(
            side_effect=AuthError("bad creds")
        )
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error == "bad creds"

    @pytest.mark.asyncio
    async def test_authenticate_generic_exception(self, provider):
        provider._client.authenticate = AsyncMock(
            side_effect=Exception("network error")
        )
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error is not None

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, provider):
        provider._client.refresh_auth = AsyncMock(return_value=True)
        result = await provider.refresh_session()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_refresh_session_falls_back_to_authenticate(self, provider):
        provider._client.refresh_auth = AsyncMock(return_value=False)
        provider._client.authenticate = AsyncMock()
        result = await provider.refresh_session()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, provider):
        provider._client.refresh_auth = AsyncMock(
            side_effect=Exception("error")
        )
        result = await provider.refresh_session()
        assert result is False
        assert provider.authenticated is False

    def test_get_auth_status(self, provider):
        status = provider.get_auth_status()
        assert "authenticated" in status
        assert "otp_pending" in status
        assert "login_error" in status
        assert status["otp_pending"] is False

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider._login_error = "old"
        provider.invalidate()
        assert provider.authenticated is False
        assert provider.login_error is None



# ── Adapter: Commands ───────────────────────────────────────────

# Source: tests/test_adapter_commands.py
class TestToyotaProviderCommands:
    """Tests for ToyotaProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.toyota.adapter import ToyotaProvider
        return _make_custom_provider(ToyotaProvider)

    @pytest.mark.asyncio
    async def test_lock_success(self, provider):
        await provider.lock(VID)
        provider._client.lock.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_unlock_success(self, provider):
        await provider.unlock(VID)
        provider._client.unlock.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_start_climate_success(self, provider):
        await provider.start_climate(VID, temp=70, defrost=False, steering_wheel_heat=1)
        provider._client.start_climate.assert_awaited_once_with(
            vin=VID, temp_f=70, defrost=False,
            heated_steering=True, duration_minutes=10,
        )

    @pytest.mark.asyncio
    async def test_stop_climate_success(self, provider):
        await provider.stop_climate(VID)
        provider._client.stop_climate.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_start_charge_success(self, provider):
        await provider.start_charge(VID)
        provider._client.start_charge.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_success(self, provider):
        await provider.stop_charge(VID)
        provider._client.stop_charge.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_success(self, provider):
        await provider.set_charge_limits(VID, ac=80, dc=90)
        provider._client.set_charge_schedule.assert_awaited_once_with(
            VID, ac_limit=80, dc_limit=90
        )

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="Toyota lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_full_status.return_value = {"status": {}, "location": {}, "health": {}}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)
        provider._client.get_full_status.assert_awaited_once_with(VID)


# Source: tests/test_provider_adapters_extended.py
class TestToyotaAdapterCommands:
    """Tests for Toyota adapter command methods and status parsing."""

    @pytest.fixture
    def adapter(self):
        with patch("providers.toyota.adapter.ToyotaClient") as MockClient:
            mock_client = AsyncMock()
            MockClient.return_value = mock_client

            from providers.toyota.adapter import ToyotaProvider

            a = ToyotaProvider.__new__(ToyotaProvider)
            a._client = mock_client
            a._authenticated = True
            a._login_error = None
            yield a

    async def test_lock_success(self, adapter):
        adapter._client.lock = AsyncMock()
        await adapter.lock("VIN1")
        adapter._client.lock.assert_called_once_with("VIN1")

    async def test_lock_vehicleapi_error_reraises(self, adapter):
        adapter._client.lock = AsyncMock(side_effect=VehicleApiError("denied"))
        with pytest.raises(VehicleApiError, match="denied"):
            await adapter.lock("VIN1")

    async def test_lock_generic_error_wraps(self, adapter):
        adapter._client.lock = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Toyota lock failed"):
            await adapter.lock("VIN1")

    async def test_unlock_success(self, adapter):
        adapter._client.unlock = AsyncMock()
        await adapter.unlock("VIN1")
        adapter._client.unlock.assert_called_once_with("VIN1")

    async def test_unlock_generic_error_wraps(self, adapter):
        adapter._client.unlock = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Toyota unlock failed"):
            await adapter.unlock("VIN1")

    async def test_start_climate_success(self, adapter):
        adapter._client.start_climate = AsyncMock()
        await adapter.start_climate("VIN1", temp=72)
        adapter._client.start_climate.assert_called_once()

    async def test_start_climate_error_wraps(self, adapter):
        adapter._client.start_climate = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Toyota start climate failed"):
            await adapter.start_climate("VIN1")

    async def test_stop_climate_success(self, adapter):
        adapter._client.stop_climate = AsyncMock()
        await adapter.stop_climate("VIN1")
        adapter._client.stop_climate.assert_called_once_with("VIN1")

    async def test_stop_climate_error_wraps(self, adapter):
        adapter._client.stop_climate = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Toyota stop climate failed"):
            await adapter.stop_climate("VIN1")

    async def test_start_charge_success(self, adapter):
        adapter._client.start_charge = AsyncMock()
        await adapter.start_charge("VIN1")
        adapter._client.start_charge.assert_called_once_with("VIN1")

    async def test_start_charge_error_wraps(self, adapter):
        adapter._client.start_charge = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Toyota start charge failed"):
            await adapter.start_charge("VIN1")

    async def test_stop_charge_success(self, adapter):
        adapter._client.stop_charge = AsyncMock()
        await adapter.stop_charge("VIN1")
        adapter._client.stop_charge.assert_called_once_with("VIN1")

    async def test_stop_charge_error_wraps(self, adapter):
        adapter._client.stop_charge = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Toyota stop charge failed"):
            await adapter.stop_charge("VIN1")

    async def test_set_charge_limits_success(self, adapter):
        adapter._client.set_charge_schedule = AsyncMock()
        await adapter.set_charge_limits("VIN1", ac=80, dc=90)
        adapter._client.set_charge_schedule.assert_called_once_with("VIN1", ac_limit=80, dc_limit=90)

    async def test_set_charge_limits_error_wraps(self, adapter):
        adapter._client.set_charge_schedule = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Toyota set charge limits failed"):
            await adapter.set_charge_limits("VIN1", ac=80, dc=90)

    def test_parse_status_full(self):
        """_parse_status with Toyota multi-endpoint data."""
        from providers.toyota.adapter import ToyotaProvider

        raw = {
            "status": {
                "vehicleStatus": {
                    "electricVehicle": {
                        "batteryLevel": 88,
                        "chargingStatus": "CHARGING",
                        "plugStatus": "CONNECTED",
                        "cruisingRange": {"value": 300},
                        "acTargetPercent": 90,
                        "dcTargetPercent": 80,
                    },
                    "doors": {
                        "driverDoor": "CLOSED",
                        "passengerDoor": "CLOSED",
                        "rearLeftDoor": "CLOSED",
                        "rearRightDoor": "CLOSED",
                        "trunk": "CLOSED",
                        "hood": "CLOSED",
                    },
                    "lockStatus": "LOCKED",
                    "engineStatus": "OFF",
                    "odometer": {"value": 12000},
                    "lastUpdated": "2026-02-20T12:00:00Z",
                }
            },
            "location": {"latitude": 35.0, "longitude": 139.0},
            "health": {},
        }
        status = ToyotaProvider._parse_status(raw)
        _assert_normalized_status(status)
        assert status["battery_percent"] == 88
        assert status["is_charging"] is True
        assert status["doors_locked"] is True

    def test_parse_status_empty(self):
        from providers.toyota.adapter import ToyotaProvider

        status = ToyotaProvider._parse_status({})
        _assert_normalized_status(status)



# ── Adapter: Status Parsing ─────────────────────────────────────

# Source: tests/test_adapter_deep_final.py
class TestToyotaParseStatusDeep:
    def test_full(self):
        from providers.toyota.adapter import ToyotaProvider, _safe_float, _safe_int, _door_val
        raw = {
            "status": {
                "vehicleStatus": {
                    "electricVehicle": {
                        "batteryLevel": 80,
                        "chargingStatus": "CHARGING",
                        "plugStatus": "CONNECTED",
                        "cruisingRange": {"value": 200},
                        "remainingChargeTime": 45,
                        "acTargetPercent": 80,
                        "dcTargetPercent": 90,
                    },
                    "fuel": {"cruisingRange": 300, "fuelLevel": 5},
                    "doors": {
                        "driverDoor": {"status": "OPEN"},
                        "passengerDoor": {"value": "Closed"},
                        "rearLeftDoor": "CLOSED",
                        "trunk": "OPEN",
                        "hood": "OPEN",
                        "overallLockStatus": "LOCKED",
                    },
                    "lockStatus": "LOCKED",
                    "engineStatus": "RUNNING",
                    "climateStatus": {"active": True, "temperature": "72"},
                    "odometer": {"value": 50000},
                    "tirePressure": {"FL": {"warning": True}},
                    "battery12v": 95,
                    "lastUpdated": "2025-01-01T00:00:00Z",
                },
            },
            "location": {"latitude": 37.5, "longitude": -122.3},
            "health": {},
        }
        result = ToyotaProvider._parse_status(raw)
        assert result["battery_percent"] == 80
        assert result["is_charging"] is True
        assert result["tire_pressure_warning"] is True
        assert result["doors"]["trunk"] == 1

        # Helpers
        assert _safe_float({"value": "bad"}) is None
        assert _safe_int({"value": "bad"}) is None
        assert _safe_int(None) is None
        assert _door_val({}, "missing") == 0

    def test_climate_as_string(self):
        from providers.toyota.adapter import ToyotaProvider
        raw = {"status": {"vehicleStatus": {"climateStatus": "ACTIVE"}}, "location": {}, "health": {}}
        result = ToyotaProvider._parse_status(raw)
        assert result["climate_on"] is True

    def test_fuel_range_as_dict(self):
        from providers.toyota.adapter import ToyotaProvider
        raw = {"status": {"vehicleStatus": {"fuel": {"cruisingRange": {"value": 300}}}}, "location": {}, "health": {}}
        result = ToyotaProvider._parse_status(raw)
        assert result["fuel_range_miles"] is not None



# ── Adapter: Error Handling & Auth Guards ───────────────────────

# Source: tests/test_adapter_auth_guards.py
class TestToyotaVehicleApiErrorPassthrough:

    @pytest.fixture
    def provider(self):
        from providers.toyota.adapter import ToyotaProvider
        return _make(ToyotaProvider)

    @pytest.mark.asyncio
    async def test_get_vehicles_exception(self, provider):
        """Lines 108-109."""
        provider._client.get_vehicles = AsyncMock(
            side_effect=RuntimeError("net")
        )
        with pytest.raises(VehicleApiError, match="Toyota failed to fetch"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status_passthrough(self, provider):
        provider._client.get_full_status = AsyncMock(
            side_effect=VehicleApiError("status")
        )
        with pytest.raises(VehicleApiError, match="status"):
            await provider.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_passthrough(self, provider):
        provider._client.request_refresh = AsyncMock(
            side_effect=VehicleApiError("refresh")
        )
        with pytest.raises(VehicleApiError, match="refresh"):
            await provider.refresh_vehicle_data(VID)

    @pytest.mark.asyncio
    async def test_lock_passthrough(self, provider):
        provider._client.lock = AsyncMock(side_effect=VehicleApiError("lock"))
        with pytest.raises(VehicleApiError):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_unlock_passthrough(self, provider):
        provider._client.unlock = AsyncMock(
            side_effect=VehicleApiError("unlock")
        )
        with pytest.raises(VehicleApiError):
            await provider.unlock(VID)

    @pytest.mark.asyncio
    async def test_start_climate_passthrough(self, provider):
        provider._client.start_climate = AsyncMock(
            side_effect=VehicleApiError("climate")
        )
        with pytest.raises(VehicleApiError):
            await provider.start_climate(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_passthrough(self, provider):
        provider._client.stop_climate = AsyncMock(
            side_effect=VehicleApiError("stop")
        )
        with pytest.raises(VehicleApiError):
            await provider.stop_climate(VID)

    @pytest.mark.asyncio
    async def test_start_charge_passthrough(self, provider):
        provider._client.start_charge = AsyncMock(
            side_effect=VehicleApiError("charge")
        )
        with pytest.raises(VehicleApiError):
            await provider.start_charge(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_passthrough(self, provider):
        provider._client.stop_charge = AsyncMock(
            side_effect=VehicleApiError("stop charge")
        )
        with pytest.raises(VehicleApiError):
            await provider.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_passthrough(self, provider):
        provider._client.set_charge_schedule = AsyncMock(
            side_effect=VehicleApiError("limit")
        )
        with pytest.raises(VehicleApiError):
            await provider.set_charge_limits(VID, 80, 90)

    @pytest.mark.asyncio
    async def test_start_keepalive(self, provider):
        with patch("asyncio.create_task") as mock_ct:
            await provider.start_keepalive()
            mock_ct.assert_called_once()


# Source: tests/test_final_gaps.py
class TestToyotaAdapterGaps:
    """Cover Toyota adapter missed lines."""

    def _make_provider(self):
        from providers.toyota.adapter import ToyotaProvider
        provider = ToyotaProvider.__new__(ToyotaProvider)
        provider._authenticated = True
        provider._login_error = None
        provider._client = AsyncMock()
        return provider

    async def test_get_vehicles_exception(self):
        """Lines 108-109 — get_vehicles wraps Exception."""
        provider = self._make_provider()
        provider._client.get_vehicles = AsyncMock(side_effect=RuntimeError("fetch fail"))
        with pytest.raises(VehicleApiError, match="Toyota failed to fetch"):
            await provider.get_vehicles()

    async def test_get_vehicle_status_passthrough(self):
        """Line 135 — VehicleApiError passthrough in get_vehicle_status."""
        provider = self._make_provider()
        provider._client.get_full_status = AsyncMock(
            side_effect=VehicleApiError("status err")
        )
        with pytest.raises(VehicleApiError, match="status err"):
            await provider.get_vehicle_status("VIN1")

    async def test_refresh_vehicle_data_passthrough(self):
        """Line 143 — VehicleApiError passthrough in refresh_vehicle_data."""
        provider = self._make_provider()
        provider._client.request_refresh = AsyncMock(
            side_effect=VehicleApiError("refresh err")
        )
        with pytest.raises(VehicleApiError, match="refresh err"):
            await provider.refresh_vehicle_data("VIN1")

    async def test_lock_generic_exception(self):
        """Line 159 — lock wraps generic Exception."""
        provider = self._make_provider()
        provider._client.lock = AsyncMock(side_effect=RuntimeError("lock fail"))
        with pytest.raises(VehicleApiError, match="Toyota lock failed"):
            await provider.lock("VIN1")

    async def test_start_climate_passthrough(self):
        """Line 185 — VehicleApiError passthrough in start_climate."""
        provider = self._make_provider()
        provider._client.start_climate = AsyncMock(
            side_effect=VehicleApiError("climate err")
        )
        with pytest.raises(VehicleApiError, match="climate err"):
            await provider.start_climate("VIN1")

    async def test_stop_climate_generic_exception(self):
        """Line 193 — stop_climate wraps generic Exception."""
        provider = self._make_provider()
        provider._client.stop_climate = AsyncMock(side_effect=RuntimeError("stop fail"))
        with pytest.raises(VehicleApiError, match="Toyota stop climate failed"):
            await provider.stop_climate("VIN1")

    async def test_start_charge_generic_exception(self):
        """Line 201 — start_charge wraps generic Exception."""
        provider = self._make_provider()
        provider._client.start_charge = AsyncMock(side_effect=RuntimeError("charge fail"))
        with pytest.raises(VehicleApiError, match="Toyota start charge failed"):
            await provider.start_charge("VIN1")

    async def test_stop_charge_generic_exception(self):
        """Line 209 — stop_charge wraps generic Exception."""
        provider = self._make_provider()
        provider._client.stop_charge = AsyncMock(side_effect=RuntimeError("stop charge fail"))
        with pytest.raises(VehicleApiError, match="Toyota stop charge failed"):
            await provider.stop_charge("VIN1")

    async def test_set_charge_limits_generic_exception(self):
        """Line 221 — set_charge_limits wraps generic Exception."""
        provider = self._make_provider()
        provider._client.set_charge_schedule = AsyncMock(side_effect=RuntimeError("limits fail"))
        with pytest.raises(VehicleApiError, match="Toyota set charge limits failed"):
            await provider.set_charge_limits("VIN1", 80, 90)

    async def test_start_keepalive(self):
        """Line 234 — start_keepalive creates asyncio task."""
        provider = self._make_provider()
        async def _fake_loop():
            pass
        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()

    async def test_parse_status_fuel_range_dict(self):
        """Line 292 — fuel_range_km is a dict with 'value' key."""
        from providers.toyota.adapter import ToyotaProvider
        raw = {
            "status": {
                "vehicleStatus": {
                    "electricVehicle": {},
                    "fuel": {
                        "cruisingRange": {"value": 500},
                        "fuelLevel": 50,
                    },
                    "doors": {},
                    "engineStatus": "",
                    "climateStatus": {},
                }
            },
            "location": {},
            "health": {},
        }
        status = ToyotaProvider._parse_status(raw)
        assert status["fuel_range_miles"] is not None

