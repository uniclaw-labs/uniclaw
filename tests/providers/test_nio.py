"""Tests for the Nio provider adapter and client.

Source: providers.nio.adapter, providers.nio.client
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
class TestNioClient:
    """NIO-specific tests: auth, refresh, commands, battery info."""

    @pytest.fixture
    def client(self):
        with patch("providers.nio.client._build_ssl_context", return_value=MagicMock()):
            from providers.nio.client import NioClient
            return NioClient("user", "pass")

    @pytest.mark.asyncio
    async def test_authenticate_success(self, client):
        session = make_mock_session(200, json_data={
            "result_code": 0,
            "data": {"access_token": "nio-tok", "refresh_token": "nio-ref", "user_id": "uid", "expires_in": 7200}
        })
        client._session = session
        result = await client.authenticate()
        assert result is True
        assert client._access_token == "nio-tok"

    @pytest.mark.asyncio
    async def test_authenticate_failure(self, client):
        session = make_mock_session(401, text="Unauthorized")
        client._session = session
        with pytest.raises(AuthError):
            await client.authenticate()

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(200, json_data={
            "result_code": 0,
            "data": {"access_token": "new-tok", "expires_in": 7200}
        })
        client._session = session
        result = await client.refresh_session()
        assert result is True

    @pytest.mark.asyncio
    async def test_refresh_session_no_token(self, client):
        client._refresh_token = None
        result = await client.refresh_session()
        assert result is False

    def test_extract_tokens_success(self, client):
        client._extract_tokens({"access_token": "at", "refresh_token": "rt", "user_id": "uid", "expires_in": 7200})
        assert client._access_token == "at"

    def test_extract_tokens_no_token_raises(self, client):
        with pytest.raises(AuthError, match="No access token"):
            client._extract_tokens({})

    @pytest.mark.asyncio
    async def test_ensure_token_expired_raises(self, client):
        client._access_token = None
        client._refresh_token = None
        with pytest.raises(AuthError, match="expired"):
            await client._ensure_token()

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"result_code": 0, "data": {"vehicleList": [{"vin": "NIO1"}]}})
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_get_battery_info(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"result_code": 0, "data": {"soc": 85, "swapReady": True}})
        client._session = session
        result = await client.get_battery_info("VID1")
        assert result["soc"] == 85

    @pytest.mark.asyncio
    async def test_lock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"result_code": 0, "data": {"commandId": "c1"}})
        client._session = session
        await client.lock("VID1")

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"result_code": 0, "data": {"commandId": "c2"}})
        client._session = session
        await client.unlock("VID1")

    @pytest.mark.asyncio
    async def test_start_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"result_code": 0, "data": {"commandId": "c3"}})
        client._session = session
        await client.start_climate("VID1", temp_f=72)

    @pytest.mark.asyncio
    async def test_stop_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"result_code": 0, "data": {"commandId": "c4"}})
        client._session = session
        await client.stop_climate("VID1")

    @pytest.mark.asyncio
    async def test_start_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"result_code": 0, "data": {"commandId": "c5"}})
        client._session = session
        await client.start_charge("VID1")

    @pytest.mark.asyncio
    async def test_stop_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"result_code": 0, "data": {"commandId": "c6"}})
        client._session = session
        await client.stop_charge("VID1")

    @pytest.mark.asyncio
    async def test_check_action_status_no_pending(self, client):
        client.last_action_id = None
        result = await client.check_action_status("VID1")
        assert result is True

    def test_headers_include_region(self, client):
        headers = client._headers()
        assert headers["x-region"] == "cn"

    @pytest.mark.asyncio
    async def test_handle_response_nio_api_error(self, client):
        resp = MockResponse(200, json_data={"result_code": 500, "result_msg": "server error"})
        with pytest.raises(VehicleApiError, match="server error"):
            await client._handle_response(resp)


# Source: tests/test_client_deep_2.py
class TestNioClient_ClientDeep2:
    def _make(self):
        from providers.nio.client import NioClient
        c = _make_client(NioClient)
        c.username = "user"
        c.password = "pass"
        c.region = "cn"
        c._device_id = "dev-1"
        c._user_id = None
        c.vehicles = []
        c.last_action_id = None
        return c

    # Lines 37-38: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.nio.client import _build_ssl_context
        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # Line 130: _handle_response 204 -> {}
    @pytest.mark.asyncio
    async def test_handle_response_204(self):
        c = self._make()
        resp = MockResponse(204)
        result = await c._handle_response(resp)
        assert result == {}

    # Lines 143-145: _handle_response non-JSON
    @pytest.mark.asyncio
    async def test_handle_response_non_json(self):
        c = self._make()
        resp = MockResponse(200, text="<html>not json</html>")
        with pytest.raises(VehicleApiError, match="Non-JSON"):
            await c._handle_response(resp)

    # Line 150: result_code is string -> converted
    @pytest.mark.asyncio
    async def test_handle_response_string_result_code(self):
        c = self._make()
        resp = MockResponse(200, json_data={"result_code": "success", "data": {"ok": True}})
        result = await c._handle_response(resp)
        assert result == {"ok": True}

    # Line 154: auth error result_code
    @pytest.mark.asyncio
    async def test_handle_response_auth_error_result_code(self):
        c = self._make()
        resp = MockResponse(200, json_data={"result_code": 401, "result_msg": "bad auth"})
        with pytest.raises(AuthError, match="NIO auth error"):
            await c._handle_response(resp)

    # Lines 182-183: authenticate general exception wraps as AuthError
    @pytest.mark.asyncio
    async def test_authenticate_general_exception(self):
        c = self._make()
        c._session = make_mock_session(200, {"data": {}})
        c._ensure_session = AsyncMock(return_value=c._session)
        # _extract_tokens will fail because no access_token -> AuthError
        # But we want a non-AuthError to be wrapped
        c._post = AsyncMock(side_effect=RuntimeError("boom"))
        with pytest.raises(AuthError, match="NIO authentication failed"):
            await c.authenticate()

    # Lines 205-207: refresh_session fails
    @pytest.mark.asyncio
    async def test_refresh_session_fails(self):
        c = self._make()
        c._post = AsyncMock(side_effect=RuntimeError("fail"))
        result = await c.refresh_session()
        assert result is False

    # Lines 224-226: _ensure_token refresh succeeds
    @pytest.mark.asyncio
    async def test_ensure_token_refresh_succeeds(self):
        c = self._make()
        c._access_token = "tok"
        c._token_expiry = 0  # expired
        c._refresh_token = "rtok"
        c.refresh_session = AsyncMock(return_value=True)
        await c._ensure_token()
        c.refresh_session.assert_awaited_once()

    # Lines 245-247: get_vehicle_status
    @pytest.mark.asyncio
    async def test_get_vehicle_status(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"status": "ok"})
        result = await c.get_vehicle_status("VIN1")
        assert result == {"status": "ok"}

    # Lines 261-263: get_vehicle_location
    @pytest.mark.asyncio
    async def test_get_vehicle_location(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"lat": 1.0})
        result = await c.get_vehicle_location("VIN1")
        assert result == {"lat": 1.0}

    # Lines 267-269: refresh_vehicle_data
    @pytest.mark.asyncio
    async def test_refresh_vehicle_data(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._post = AsyncMock(return_value={"refreshed": True})
        result = await c.refresh_vehicle_data("VIN1")
        assert result == {"refreshed": True}

    # Line 304: start_climate with defrost=True
    @pytest.mark.asyncio
    async def test_start_climate_with_defrost(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._post = AsyncMock(return_value={"commandId": "cmd1"})
        result = await c.start_climate("VIN1", temp_f=72, defrost=True)
        assert result == {"commandId": "cmd1"}
        # Verify defrost was in the body
        call_kwargs = c._post.call_args
        body = call_kwargs.kwargs.get("json_body") or call_kwargs[1].get("json_body")
        assert body["defrost"] is True

    # Lines 335-341: set_charge_limits
    @pytest.mark.asyncio
    async def test_set_charge_limits(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._post = AsyncMock(return_value={"ok": True})
        result = await c.set_charge_limits("VIN1", ac_limit=80, dc_limit=85)
        assert result == {"ok": True}

    # Lines 352-362: check_action_status with pending action
    @pytest.mark.asyncio
    async def test_check_action_status_completed(self):
        c = self._make()
        c.last_action_id = "action1"
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"status": "completed"})
        result = await c.check_action_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_action_status_pending(self):
        c = self._make()
        c.last_action_id = "action1"
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"status": "pending"})
        result = await c.check_action_status("VIN1")
        assert result is False

    @pytest.mark.asyncio
    async def test_check_action_status_error_returns_true(self):
        c = self._make()
        c.last_action_id = "action1"
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        result = await c.check_action_status("VIN1")
        assert result is True



# ── Adapter: Lifecycle & Discovery ──────────────────────────────

# Source: tests/test_providers_adapters.py
class TestNioProvider:
    """Tests for the NIO provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.nio.adapter.NioClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.nio.adapter import NioProvider

            p = NioProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "nio"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock(return_value=True)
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
class TestNioAdapter:
    def _make_provider(self):
        from providers.nio.adapter import NioProvider
        p = NioProvider.__new__(NioProvider)
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.nio.adapter import NioProvider
        status = {
            "doors": {
                "frontLeft": "OPEN",
                "frontRight": "Closed",
                "rearLeft": "Closed",
                "rearRight": "Closed",
                "trunk": "Closed",
                "hood": "Closed",
                "locked": True,
            },
            "locked": True,
            "climate": {
                "active": True,
                "targetTemp": 22,
                "defrost": True,
            },
            "powerState": "drive",
            "odometer": 50000,
            "battery12v": 95,
            "tirePressureWarning": True,
            "batteryPreconditioning": True,
            "lastUpdated": "2025-01-01T00:00:00Z",
        }
        battery = {
            "soc": 80,
            "range": 200,
            "charging": {
                "status": "charging",
                "plugState": "connected",
                "remainingTime": 90,
                "targetSoc": 80,
                "dcTargetSoc": 90,
            },
            "swapInfo": {"preconditioning": True},
        }
        location = {"latitude": 37.77, "longitude": -122.42}
        result = NioProvider._parse_status(status, battery, location)
        _assert_normalized(result)
        assert result["battery_percent"] == 80
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["doors"]["front_left"] == 1
        assert result["doors_locked"] is True
        assert result["climate_on"] is True
        assert result["defrost_on"] is True
        assert result["engine_on"] is True
        assert result["battery_preconditioning"] is True

    def test_parse_status_empty(self):
        from providers.nio.adapter import NioProvider
        result = NioProvider._parse_status({}, {}, {})
        _assert_normalized(result)

    def test_parse_status_battery_from_status(self):
        """Test fallback to status when battery dict is empty."""
        from providers.nio.adapter import NioProvider
        status = {
            "soc": 60,
            "range": 150,
            "charging": {"status": "active", "plugState": "connected"},
        }
        result = NioProvider._parse_status(status, {}, {})
        assert result["battery_percent"] == 60
        assert result["is_charging"] is True

    def test_parse_status_charge_data_not_dict(self):
        from providers.nio.adapter import NioProvider
        status = {"chargeState": "something"}
        result = NioProvider._parse_status(status, {}, {})
        _assert_normalized(result)

    def test_parse_status_location_not_dict(self):
        from providers.nio.adapter import NioProvider
        status = {"location": "invalid"}
        result = NioProvider._parse_status(status, {}, {})
        assert result["location"]["lat"] is None

    def test_parse_status_bad_odometer(self):
        from providers.nio.adapter import NioProvider
        status = {"odometer": "invalid"}
        result = NioProvider._parse_status(status, {}, {})
        assert result["odometer"] is None

    def test_parse_status_bad_climate_temp(self):
        from providers.nio.adapter import NioProvider
        status = {"climate": {"active": True, "targetTemp": "invalid"}}
        result = NioProvider._parse_status(status, {}, {})
        assert result["climate_temp"] is None

    def test_bool_to_int(self):
        from providers.nio.adapter import _bool_to_int
        assert _bool_to_int(None) == 0
        assert _bool_to_int(True) == 1
        assert _bool_to_int(False) == 0
        assert _bool_to_int("open") == 1
        assert _bool_to_int("closed") == 0
        assert _bool_to_int(1) == 1

    def test_safe_int(self):
        from providers.nio.adapter import _safe_int
        assert _safe_int(None) is None
        assert _safe_int(80) == 80
        assert _safe_int("bad") is None

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        p._client.lock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="NIO lock failed"):
            await p.lock("VIN1")

        p._client.unlock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="NIO unlock failed"):
            await p.unlock("VIN1")

        p._client.start_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="NIO start climate failed"):
            await p.start_climate("VIN1")

        p._client.stop_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="NIO stop climate failed"):
            await p.stop_climate("VIN1")

        p._client.start_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="NIO start charge failed"):
            await p.start_charge("VIN1")

        p._client.stop_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="NIO stop charge failed"):
            await p.stop_charge("VIN1")

        p._client.set_charge_limits.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="NIO set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.refresh_vehicle_data.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="NIO failed to refresh"):
            await p.refresh_vehicle_data("VIN1")

    @pytest.mark.asyncio
    async def test_check_action_status_error(self):
        p = self._make_provider()
        p._client.check_action_status.side_effect = RuntimeError("err")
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
class TestNioProviderExtended:
    """Gap-fill tests for the NIO provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.nio.adapter.NioClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.nio.adapter import NioProvider

            p = NioProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    @pytest.mark.asyncio
    async def test_authenticate_auth_error_re_raised(self, provider):
        provider._client.authenticate = AsyncMock(
            side_effect=AuthError("bad creds")
        )
        with pytest.raises(AuthError, match="bad creds"):
            await provider._do_authenticate()

    @pytest.mark.asyncio
    async def test_authenticate_generic_exception_wrapped(self, provider):
        provider._client.authenticate = AsyncMock(
            side_effect=Exception("network error")
        )
        with pytest.raises(AuthError, match="NIO authentication failed"):
            await provider._do_authenticate()

    @pytest.mark.asyncio
    async def test_authenticate_returns_false(self, provider):
        provider._client.authenticate = AsyncMock(return_value=False)
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error is not None

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "VIN123", "nickname": "My ET5", "model": "ET5", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "VIN123"
        assert vehicles[0].provider_type == "nio"

    @pytest.mark.asyncio
    async def test_get_vehicles_not_authenticated(self, provider):
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicles_exception(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            side_effect=Exception("API failure")
        )
        with pytest.raises(VehicleApiError, match="NIO failed to fetch vehicles"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "soc": 75,
                "charging": {"status": "idle"},
                "doors": {"locked": True},
                "odometer": 20000,
                "lastUpdated": "2024-01-01",
            }
        )
        provider._client.get_battery_info = AsyncMock(
            return_value={
                "soc": 75,
                "range": 350,
                "charging": {},
            }
        )
        provider._client.get_vehicle_location = AsyncMock(
            return_value={"latitude": 31.2, "longitude": 121.5}
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 75

    @pytest.mark.asyncio
    async def test_get_vehicle_status_not_authenticated(self, provider):
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicle_status("VIN123")

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, provider):
        provider._client.refresh_session = AsyncMock(return_value=True)
        result = await provider.refresh_session()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_refresh_session_returns_false(self, provider):
        provider._client.refresh_session = AsyncMock(return_value=False)
        result = await provider.refresh_session()
        assert result is False
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_refresh_session_exception(self, provider):
        provider._client.refresh_session = AsyncMock(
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
class TestNioProviderCommands:
    """Tests for NioProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.nio.adapter import NioProvider
        return _make_custom_provider(NioProvider)

    @pytest.mark.asyncio
    async def test_lock_success(self, provider):
        await provider.lock(VID)
        provider._client.lock.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_lock_not_authenticated(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_unlock_success(self, provider):
        await provider.unlock(VID)
        provider._client.unlock.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_start_climate_success(self, provider):
        await provider.start_climate(VID, temp=72, defrost=True)
        provider._client.start_climate.assert_awaited_once()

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
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="NIO lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {}
        provider._client.get_battery_info.return_value = {}
        provider._client.get_vehicle_location.return_value = {}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)



# ── Adapter: Status Parsing ─────────────────────────────────────

# Source: tests/test_adapter_deep_final.py
class TestNioParseStatusDeep:
    def test_parse_and_helpers(self):
        from providers.nio.adapter import NioProvider
        p = _make_custom(NioProvider)
        assert hasattr(NioProvider, '_parse_status')



# ── Adapter: Error Handling & Auth Guards ───────────────────────

# Source: tests/test_adapter_auth_guards.py
class TestNioAuthGuardsAndPassthrough:

    @pytest.fixture
    def provider(self):
        from providers.nio.adapter import NioProvider
        return _make(NioProvider)

    # Lines 143-144, 147-148: inner try for battery + location
    @pytest.mark.asyncio
    async def test_get_vehicle_status_inner_failures(self, provider):
        provider._client.get_vehicle_status = AsyncMock(return_value={})
        provider._client.get_battery_info = AsyncMock(
            side_effect=RuntimeError("no bat")
        )
        provider._client.get_vehicle_location = AsyncMock(
            side_effect=RuntimeError("no loc")
        )
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)

    # Line 151: (AuthError, VehicleApiError) passthrough
    @pytest.mark.asyncio
    async def test_get_vehicle_status_auth_passthrough(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
            side_effect=AuthError("expired")
        )
        with pytest.raises(AuthError, match="expired"):
            await provider.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_vapi_passthrough(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
            side_effect=VehicleApiError("api err")
        )
        with pytest.raises(VehicleApiError, match="api err"):
            await provider.get_vehicle_status(VID)

    # Not-authenticated guards
    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.refresh_vehicle_data(VID)

    @pytest.mark.asyncio
    async def test_lock_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_start_climate_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.start_climate(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.stop_climate(VID)

    @pytest.mark.asyncio
    async def test_start_charge_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.start_charge(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.set_charge_limits(VID, 80, 90)

    @pytest.mark.asyncio
    async def test_start_keepalive(self, provider):
        with patch("asyncio.create_task") as mock_ct:
            await provider.start_keepalive()
            mock_ct.assert_called_once()

