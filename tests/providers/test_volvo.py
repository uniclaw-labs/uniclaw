"""Tests for the Volvo provider adapter and client.

Source: providers.volvo.adapter, providers.volvo.client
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
class TestVolvoClient:
    """Volvo-specific tests: ROPC auth, refresh, commands."""

    @pytest.fixture
    def client(self):
        with patch("providers.volvo.client._build_ssl_context", return_value=MagicMock()):
            from providers.volvo.client import VolvoClient
            return VolvoClient("user", "pass", vcc_api_key="key")

    @pytest.mark.asyncio
    async def test_authenticate_success(self, client):
        session = make_mock_session(200, json_data={
            "access_token": "vol-tok", "refresh_token": "vol-ref", "expires_in": 1800
        })
        client._session = session
        result = await client.authenticate()
        assert result is True
        assert client._access_token == "vol-tok"

    @pytest.mark.asyncio
    async def test_authenticate_failure(self, client):
        session = make_mock_session(401, text="bad creds")
        client._session = session
        with pytest.raises(AuthError, match="Volvo OAuth login failed"):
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
            "access_token": "new-tok", "expires_in": 1800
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

    def test_auth_headers_include_vcc_key(self, client):
        client._access_token = "tok"
        headers = client._auth_headers()
        assert headers["vcc-api-key"] == "key"

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"vehicles": [{"vin": "VOL1"}]})
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_lock(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"data": {"invokeStatus": "DELIVERED"}})
        client._session = session
        await client.lock("VIN1")
        assert client.last_command_id == "DELIVERED"

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"data": {"invokeStatus": "DELIVERED"}})
        client._session = session
        await client.unlock("VIN1")

    @pytest.mark.asyncio
    async def test_start_climatization(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"data": {"invokeStatus": "DELIVERED"}})
        client._session = session
        await client.start_climatization("VIN1")

    @pytest.mark.asyncio
    async def test_stop_climatization(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"data": {"invokeStatus": "DELIVERED"}})
        client._session = session
        await client.stop_climatization("VIN1")

    @pytest.mark.asyncio
    async def test_start_charging(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"data": {"invokeStatus": "DELIVERED"}})
        client._session = session
        await client.start_charging("VIN1")

    @pytest.mark.asyncio
    async def test_stop_charging(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"data": {"invokeStatus": "DELIVERED"}})
        client._session = session
        await client.stop_charging("VIN1")

    @pytest.mark.asyncio
    async def test_set_charge_limit(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={})
        client._session = session
        await client.set_charge_limit("VIN1", limit_percent=80)

    @pytest.mark.asyncio
    async def test_start_engine(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"data": {"invokeStatus": "DELIVERED"}})
        client._session = session
        await client.start_engine("VIN1", duration_minutes=10)

    @pytest.mark.asyncio
    async def test_stop_engine(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"data": {"invokeStatus": "DELIVERED"}})
        client._session = session
        await client.stop_engine("VIN1")

    @pytest.mark.asyncio
    async def test_check_command_status_no_command(self, client):
        client.last_command_id = None
        result = await client.check_command_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_command_status_delivered(self, client):
        client.last_command_id = "DELIVERED"
        result = await client.check_command_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_handle_response_204(self, client):
        resp = MockResponse(204, text="")
        result = await client._handle_response(resp)
        assert result == {}

    @pytest.mark.asyncio
    async def test_handle_response_403_raises(self, client):
        resp = MockResponse(403, text="Forbidden")
        with pytest.raises(AuthError, match="forbidden"):
            await client._handle_response(resp)


# Source: tests/test_client_deep_2.py
class TestVolvoClient_ClientDeep2:
    def _make(self):
        from providers.volvo.client import VolvoClient
        c = _make_client(VolvoClient)
        c.username = "user"
        c.password = "pass"
        c.vcc_api_key = "key"
        c.vehicles = []
        c.last_command_id = None
        return c

    # Lines 32-33: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.volvo.client import _build_ssl_context
        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # Line 100: _handle_response non-JSON + status < 400 returns {}
    @pytest.mark.asyncio
    async def test_handle_response_non_json_success(self):
        c = self._make()
        resp = MockResponse(200, text="not json at all")
        result = await c._handle_response(resp)
        assert result == {}

    # Line 143: authenticate ClientError
    @pytest.mark.asyncio
    async def test_authenticate_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Volvo OAuth connection error"):
            await c.authenticate()

    # Lines 185-187: refresh_auth ClientError
    @pytest.mark.asyncio
    async def test_refresh_auth_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # Line 195: refresh_auth no access_token returns False
    @pytest.mark.asyncio
    async def test_refresh_auth_no_access_token(self):
        c = self._make()
        session = make_mock_session(200, {"refresh_token": "rt"})
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # Lines 206-208: _ensure_auth refresh fails then authenticates
    @pytest.mark.asyncio
    async def test_ensure_auth_refresh_fails(self):
        c = self._make()
        c._token_expiry = 0
        c._access_token = None
        c.refresh_auth = AsyncMock(return_value=False)
        c.authenticate = AsyncMock(return_value=True)
        await c._ensure_auth()
        c.authenticate.assert_awaited_once()

    # Line 237: get_vehicles returns dict instead of list
    @pytest.mark.asyncio
    async def test_get_vehicles_dict_vehicle(self):
        c = self._make()
        c._get = AsyncMock(return_value={"vehicles": {"vin": "V1"}})
        result = await c.get_vehicles()
        assert result == [{"vin": "V1"}]

    # Line 245: get_vehicle_details
    @pytest.mark.asyncio
    async def test_get_vehicle_details(self):
        c = self._make()
        c._get = AsyncMock(return_value={"vin": "V1"})
        result = await c.get_vehicle_details("V1")
        assert result == {"vin": "V1"}

    # Line 249: get_door_status
    @pytest.mark.asyncio
    async def test_get_door_status(self):
        c = self._make()
        c._get = AsyncMock(return_value={"doors": "locked"})
        result = await c.get_door_status("V1")
        assert result == {"doors": "locked"}

    # Line 253: get_diagnostics
    @pytest.mark.asyncio
    async def test_get_diagnostics(self):
        c = self._make()
        c._get = AsyncMock(return_value={"diag": True})
        result = await c.get_diagnostics("V1")
        assert result == {"diag": True}

    # Line 259: get_odometer
    @pytest.mark.asyncio
    async def test_get_odometer(self):
        c = self._make()
        c._get = AsyncMock(return_value={"odo": 1000})
        result = await c.get_odometer("V1")
        assert result == {"odo": 1000}

    # Line 265: get_statistics
    @pytest.mark.asyncio
    async def test_get_statistics(self):
        c = self._make()
        c._get = AsyncMock(return_value={"trips": 10})
        result = await c.get_statistics("V1")
        assert result == {"trips": 10}

    # Line 271: get_tyres
    @pytest.mark.asyncio
    async def test_get_tyres(self):
        c = self._make()
        c._get = AsyncMock(return_value={"tyres": "ok"})
        result = await c.get_tyres("V1")
        assert result == {"tyres": "ok"}

    # Line 277: get_warnings
    @pytest.mark.asyncio
    async def test_get_warnings(self):
        c = self._make()
        c._get = AsyncMock(return_value={"warnings": []})
        result = await c.get_warnings("V1")
        assert result == {"warnings": []}

    # Line 283: get_recharge_status
    @pytest.mark.asyncio
    async def test_get_recharge_status(self):
        c = self._make()
        c._get = AsyncMock(return_value={"battery": 80})
        result = await c.get_recharge_status("V1")
        assert result == {"battery": 80}

    # Lines 289-305: get_vehicle_status (combined, handles errors)
    @pytest.mark.asyncio
    async def test_get_vehicle_status_with_errors(self):
        c = self._make()
        call_count = 0
        async def mock_get(url):
            nonlocal call_count
            call_count += 1
            if call_count == 2:  # diagnostics fails
                raise VehicleApiError("diagnostics unavailable")
            return {"data": call_count}
        c._ensure_auth = AsyncMock()
        c._ensure_session = AsyncMock(return_value=MagicMock())
        # Override individual methods
        c.get_door_status = AsyncMock(return_value={"doors": "ok"})
        c.get_diagnostics = AsyncMock(side_effect=VehicleApiError("fail"))
        c.get_odometer = AsyncMock(return_value={"odo": 100})
        c.get_warnings = AsyncMock(return_value={"warnings": []})
        c.get_recharge_status = AsyncMock(return_value={"battery": 80})
        result = await c.get_vehicle_status("V1")
        assert result["doors"] == {"doors": "ok"}
        assert result["diagnostics"] == {}
        assert result["odometer"] == {"odo": 100}

    # Line 310: request_refresh
    @pytest.mark.asyncio
    async def test_request_refresh(self):
        c = self._make()
        c.get_vehicle_status = AsyncMock(return_value={"ok": True})
        await c.request_refresh("V1")
        c.get_vehicle_status.assert_awaited_once_with("V1")



# ── Adapter: Lifecycle & Discovery ──────────────────────────────

# Source: tests/test_providers_adapters.py
class TestVolvoProvider:
    """Tests for the Volvo provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.volvo.adapter.VolvoClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.volvo.adapter import VolvoProvider

            p = VolvoProvider(
                username="user",
                password="pass",
                vcc_api_key="api_key",
            )
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "volvo"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# Source: tests/test_adapter_status_custom.py
class TestVolvoAdapter:
    def _make_provider(self):
        from providers.volvo.adapter import VolvoProvider
        p = VolvoProvider.__new__(VolvoProvider)
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.volvo.adapter import VolvoProvider
        raw = {
            "recharge": {
                "data": {
                    "batteryChargeLevel": {"value": "75"},
                    "chargingSystemStatus": {"value": "CHARGING"},
                    "chargingConnectionStatus": {"value": "CONNECTED"},
                    "electricRange": {"value": "200"},
                    "estimatedChargingTime": {"value": "60"},
                },
            },
            "diagnostics": {
                "data": {
                    "fuelRange": "150",
                    "engineStatus": "RUNNING",
                },
            },
            "doors": {
                "data": {
                    "frontLeftDoor": "OPEN",
                    "frontRightDoor": "Closed",
                    "rearLeftDoor": "Closed",
                    "rearRightDoor": "Closed",
                    "tailgate": "Closed",
                    "hood": "OPEN",
                    "centralLock": "LOCKED",
                },
            },
            "odometer": {
                "data": {"odometer": "50000"},
                "timestamp": "2025-01-01T00:00:00Z",
            },
            "warnings": {
                "data": {
                    "tyrePressureWarning": "low",
                    "lowFuelWarning": "active",
                },
            },
        }
        result = VolvoProvider._parse_status(raw)
        _assert_normalized(result)
        assert result["battery_percent"] == 75
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["doors"]["front_left"] == 1
        assert result["doors"]["hood"] == 1
        assert result["doors_locked"] is True
        assert result["engine_on"] is True
        assert result["tire_pressure_warning"] is True
        assert result["low_fuel_light"] is True

    def test_parse_status_empty(self):
        from providers.volvo.adapter import VolvoProvider
        result = VolvoProvider._parse_status({})
        _assert_normalized(result)
        assert result["battery_percent"] is None
        assert result["is_charging"] is False

    def test_parse_status_ev_only_range(self):
        from providers.volvo.adapter import VolvoProvider
        raw = {"recharge": {"data": {"electricRange": {"value": "100"}}}}
        result = VolvoProvider._parse_status(raw)
        assert result["ev_range_miles"] is not None
        assert result["total_range_miles"] == result["ev_range_miles"]

    def test_parse_status_fuel_only_range(self):
        from providers.volvo.adapter import VolvoProvider
        raw = {"diagnostics": {"data": {"fuelRange": "200"}}}
        result = VolvoProvider._parse_status(raw)
        assert result["fuel_range_miles"] is not None
        assert result["total_range_miles"] == result["fuel_range_miles"]

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        for method, client_method, msg in [
            ("lock", "lock", "Volvo lock failed"),
            ("unlock", "unlock", "Volvo unlock failed"),
            ("start_charge", "start_charging", "Volvo start charge failed"),
            ("stop_charge", "stop_charging", "Volvo stop charge failed"),
            ("start_climate", "start_climatization", "Volvo start climate failed"),
            ("stop_climate", "stop_climatization", "Volvo stop climate failed"),
        ]:
            getattr(p._client, client_method).side_effect = RuntimeError("err")
            with pytest.raises(VehicleApiError, match=msg):
                await getattr(p, method)("VIN1")

    @pytest.mark.asyncio
    async def test_set_charge_limits_error(self):
        p = self._make_provider()
        p._client.set_charge_limit.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Volvo set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.request_refresh.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Volvo refresh failed"):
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
class TestVolvoProviderExtended:
    """Gap-fill tests for the Volvo provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.volvo.adapter.VolvoClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.volvo.adapter import VolvoProvider

            p = VolvoProvider(
                username="user",
                password="pass",
                vcc_api_key="api_key",
            )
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
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "YV1LFA2BCR1234567", "description": "My XC40", "modelName": "XC40 Recharge", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "YV1LFA2BCR1234567"
        assert vehicles[0].provider_type == "volvo"
        assert isinstance(vehicles[0], VehicleInfo)

    @pytest.mark.asyncio
    async def test_get_vehicles_exception(self, provider):
        provider._client.get_vehicles = AsyncMock(
            side_effect=Exception("API failure")
        )
        with pytest.raises(VehicleApiError, match="Volvo failed to fetch vehicles"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "recharge": {
                    "data": {
                        "batteryChargeLevel": {"value": "72"},
                        "chargingSystemStatus": {"value": "IDLE"},
                        "chargingConnectionStatus": {"value": "DISCONNECTED"},
                        "electricRange": {"value": "250"},
                    }
                },
                "doors": {
                    "data": {
                        "centralLock": {"value": "LOCKED"},
                        "frontLeftDoor": {"value": "CLOSED"},
                        "frontRightDoor": {"value": "CLOSED"},
                        "rearLeftDoor": {"value": "CLOSED"},
                        "rearRightDoor": {"value": "CLOSED"},
                        "tailgate": {"value": "CLOSED"},
                        "hood": {"value": "CLOSED"},
                    }
                },
                "diagnostics": {},
                "odometer": {
                    "data": {"odometer": {"value": "30000"}}
                },
                "warnings": {},
            }
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 72

    @pytest.mark.asyncio
    async def test_get_vehicle_status_exception(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
            side_effect=Exception("API down")
        )
        with pytest.raises(VehicleApiError, match="Volvo failed to get status"):
            await provider.get_vehicle_status("VIN123")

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
        provider._login_error = "old error"
        provider.invalidate()
        assert provider.authenticated is False
        assert provider.login_error is None



# ── Adapter: Commands ───────────────────────────────────────────

# Source: tests/test_adapter_commands.py
class TestVolvoProviderCommands:
    """Tests for VolvoProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.volvo.adapter import VolvoProvider
        obj = VolvoProvider.__new__(VolvoProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._client = AsyncMock()
        return obj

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
        await provider.start_climate(VID)
        provider._client.start_climatization.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_success(self, provider):
        await provider.stop_climate(VID)
        provider._client.stop_climatization.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_start_charge_success(self, provider):
        await provider.start_charge(VID)
        provider._client.start_charging.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_success(self, provider):
        await provider.stop_charge(VID)
        provider._client.stop_charging.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_success(self, provider):
        await provider.set_charge_limits(VID, ac=80, dc=90)
        provider._client.set_charge_limit.assert_awaited_once_with(
            VID, limit_percent=80
        )

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="Volvo lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {
            "doors": {}, "diagnostics": {}, "odometer": {},
            "warnings": {}, "recharge": {},
        }
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)



# ── Adapter: Status Parsing ─────────────────────────────────────

# Source: tests/test_adapter_deep_final.py
class TestVolvoParseStatusDeep:
    def test_full(self):
        from providers.volvo.adapter import VolvoProvider
        raw = {
            "recharge": {
                "data": {
                    "batteryChargeLevel": {"value": "80"},
                    "chargingSystemStatus": {"value": "CHARGING"},
                    "chargingConnectionStatus": {"value": "CONNECTED"},
                    "electricRange": {"value": "200"},
                    "estimatedChargingTime": {"value": "45"},
                },
            },
            "diagnostics": {
                "data": {
                    "fuelRange": {"value": "300"},
                    "engineStatus": {"value": "RUNNING"},
                },
            },
            "doors": {
                "data": {
                    "frontLeftDoor": {"value": "OPEN"},
                    "frontRightDoor": {"value": "CLOSED"},
                    "rearLeftDoor": {"value": "CLOSED"},
                    "rearRightDoor": {"value": "CLOSED"},
                    "tailgate": {"value": "CLOSED"},
                    "hood": {"value": "CLOSED"},
                    "centralLock": {"value": "LOCKED"},
                },
            },
            "odometer": {
                "data": {"odometer": {"value": "50000"}},
            },
            "warnings": {
                "data": {
                    "tyrePressureWarning": {"value": True},
                    "lowFuelWarning": {"value": True},
                },
            },
        }
        result = VolvoProvider._parse_status(raw)
        assert result["is_charging"] is True
        assert result["doors"]["front_left"] == 1
        assert result["engine_on"] is True

    def test_fuel_only_range(self):
        from providers.volvo.adapter import VolvoProvider
        raw = {
            "recharge": {},
            "diagnostics": {"data": {"fuelRange": {"value": "300"}}},
            "doors": {},
            "odometer": {},
            "warnings": {},
        }
        result = VolvoProvider._parse_status(raw)
        assert result["fuel_range_miles"] is not None
        assert result["total_range_miles"] == result["fuel_range_miles"]



# ── Adapter: Error Handling & Auth Guards ───────────────────────

# Source: tests/test_adapter_auth_guards.py
class TestVolvoVehicleApiErrorPassthrough:

    @pytest.fixture
    def provider(self):
        from providers.volvo.adapter import VolvoProvider
        return _make(VolvoProvider)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_passthrough(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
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
        with pytest.raises(VehicleApiError, match="lock"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_unlock_passthrough(self, provider):
        provider._client.unlock = AsyncMock(
            side_effect=VehicleApiError("unlock")
        )
        with pytest.raises(VehicleApiError, match="unlock"):
            await provider.unlock(VID)

    @pytest.mark.asyncio
    async def test_start_climate_passthrough(self, provider):
        provider._client.start_climatization = AsyncMock(
            side_effect=VehicleApiError("climate")
        )
        with pytest.raises(VehicleApiError, match="climate"):
            await provider.start_climate(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_passthrough(self, provider):
        provider._client.stop_climatization = AsyncMock(
            side_effect=VehicleApiError("stop")
        )
        with pytest.raises(VehicleApiError, match="stop"):
            await provider.stop_climate(VID)

    @pytest.mark.asyncio
    async def test_start_charge_passthrough(self, provider):
        provider._client.start_charging = AsyncMock(
            side_effect=VehicleApiError("charge")
        )
        with pytest.raises(VehicleApiError, match="charge"):
            await provider.start_charge(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_passthrough(self, provider):
        provider._client.stop_charging = AsyncMock(
            side_effect=VehicleApiError("stop charge")
        )
        with pytest.raises(VehicleApiError, match="stop charge"):
            await provider.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_passthrough(self, provider):
        provider._client.set_charge_limit = AsyncMock(
            side_effect=VehicleApiError("limit")
        )
        with pytest.raises(VehicleApiError, match="limit"):
            await provider.set_charge_limits(VID, 80, 90)

    @pytest.mark.asyncio
    async def test_start_keepalive(self, provider):
        with patch("asyncio.create_task") as mock_ct:
            await provider.start_keepalive()
            mock_ct.assert_called_once()


# Source: tests/test_adapter_auth_guards.py
class TestVolvoHelperEdgeCases:
    """Lines 365-366, 374-375, 399: _safe_float, _safe_int, _door_open_value."""

    def test_safe_float_invalid(self):
        from providers.volvo.adapter import _safe_float
        assert _safe_float("not_a_number") is None

    def test_safe_int_invalid(self):
        from providers.volvo.adapter import _safe_int
        assert _safe_int("not_a_number") is None

    def test_door_open_value_dict_val(self):
        from providers.volvo.adapter import _door_open_value
        data = {"frontLeftDoor": {"value": "OPEN"}}
        assert _door_open_value(data, "frontLeftDoor") == 1

