"""Tests for the Xpeng provider adapter and client.

Source: providers.xpeng.adapter, providers.xpeng.client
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
class TestXpengClient:
    """XPeng-specific tests: auth, refresh, commands."""

    @pytest.fixture
    def client(self):
        with patch("providers.xpeng.client._build_ssl_context", return_value=MagicMock()):
            from providers.xpeng.client import XpengClient
            return XpengClient("user", "pass")

    @pytest.mark.asyncio
    async def test_authenticate_success(self, client):
        session = make_mock_session(200, json_data={
            "code": 0,
            "data": {"access_token": "xp-tok", "refresh_token": "xp-ref", "user_id": "uid", "expires_in": 7200}
        })
        client._session = session
        result = await client.authenticate()
        assert result is True
        assert client._access_token == "xp-tok"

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
            "code": 0,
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
        session = make_mock_session(200, json_data={"code": 0, "data": {"vehicleList": [{"vin": "XP1"}]}})
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_get_battery_status(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"code": 0, "data": {"soc": 75}})
        client._session = session
        result = await client.get_battery_status("VID1")
        assert result["soc"] == 75

    @pytest.mark.asyncio
    async def test_lock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"code": 0, "data": {"commandId": "c1"}})
        client._session = session
        await client.lock("VID1")

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"code": 0, "data": {"commandId": "c2"}})
        client._session = session
        await client.unlock("VID1")

    @pytest.mark.asyncio
    async def test_start_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"code": 0, "data": {"commandId": "c3"}})
        client._session = session
        await client.start_climate("VID1", temp_f=72)

    @pytest.mark.asyncio
    async def test_stop_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"code": 0, "data": {"commandId": "c4"}})
        client._session = session
        await client.stop_climate("VID1")

    @pytest.mark.asyncio
    async def test_start_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"code": 0, "data": {"commandId": "c5"}})
        client._session = session
        await client.start_charge("VID1")

    @pytest.mark.asyncio
    async def test_stop_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"code": 0, "data": {"commandId": "c6"}})
        client._session = session
        await client.stop_charge("VID1")

    @pytest.mark.asyncio
    async def test_set_charge_limits(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"code": 0, "data": {}})
        client._session = session
        await client.set_charge_limits("VID1", ac_limit=80, dc_limit=90)

    @pytest.mark.asyncio
    async def test_check_action_status_no_pending(self, client):
        client.last_action_id = None
        result = await client.check_action_status("VID1")
        assert result is True

    @pytest.mark.asyncio
    async def test_handle_response_xpeng_api_error(self, client):
        resp = MockResponse(200, json_data={"code": 500, "message": "server error"})
        with pytest.raises(VehicleApiError, match="server error"):
            await client._handle_response(resp)


# Source: tests/test_client_deep_2.py
class TestXpengClient_ClientDeep2:
    def _make(self):
        from providers.xpeng.client import XpengClient
        c = _make_client(XpengClient)
        c.username = "user"
        c.password = "pass"
        c._device_id = "dev-1"
        c._user_id = None
        c.vehicles = []
        c.last_action_id = None
        return c

    # Lines 38-39: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.xpeng.client import _build_ssl_context
        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # Line 129: _handle_response 204
    @pytest.mark.asyncio
    async def test_handle_response_204(self):
        c = self._make()
        resp = MockResponse(204)
        assert await c._handle_response(resp) == {}

    # Lines 142-144: non-JSON
    @pytest.mark.asyncio
    async def test_handle_response_non_json(self):
        c = self._make()
        resp = MockResponse(200, text="not json")
        with pytest.raises(VehicleApiError, match="Non-JSON"):
            await c._handle_response(resp)

    # Line 149: string code conversion
    @pytest.mark.asyncio
    async def test_handle_response_string_code(self):
        c = self._make()
        resp = MockResponse(200, json_data={"code": "ok", "data": {"val": 1}})
        result = await c._handle_response(resp)
        assert result == {"val": 1}

    # Line 153: auth error code
    @pytest.mark.asyncio
    async def test_handle_response_auth_code(self):
        c = self._make()
        resp = MockResponse(200, json_data={"code": 401, "message": "unauth"})
        with pytest.raises(AuthError, match="XPeng auth error"):
            await c._handle_response(resp)

    # Lines 184-185: authenticate general exception
    @pytest.mark.asyncio
    async def test_authenticate_general_exception(self):
        c = self._make()
        c._post = AsyncMock(side_effect=RuntimeError("boom"))
        with pytest.raises(AuthError, match="XPeng authentication failed"):
            await c.authenticate()

    # Lines 207-209: refresh_session fails
    @pytest.mark.asyncio
    async def test_refresh_session_fails(self):
        c = self._make()
        c._post = AsyncMock(side_effect=RuntimeError("fail"))
        result = await c.refresh_session()
        assert result is False

    # Lines 226-228: _ensure_token refresh succeeds
    @pytest.mark.asyncio
    async def test_ensure_token_refresh_succeeds(self):
        c = self._make()
        c._token_expiry = 0
        c.refresh_session = AsyncMock(return_value=True)
        await c._ensure_token()
        c.refresh_session.assert_awaited_once()

    # Lines 247-249: get_vehicle_status
    @pytest.mark.asyncio
    async def test_get_vehicle_status(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"status": "ok"})
        assert await c.get_vehicle_status("VIN1") == {"status": "ok"}

    # Lines 253-255: get_vehicle_location
    @pytest.mark.asyncio
    async def test_get_vehicle_location(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"lat": 1})
        assert await c.get_vehicle_location("VIN1") == {"lat": 1}

    # Lines 265-267: refresh_vehicle_data
    @pytest.mark.asyncio
    async def test_refresh_vehicle_data(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._post = AsyncMock(return_value={"ok": True})
        assert await c.refresh_vehicle_data("VIN1") == {"ok": True}

    # Line 302: start_climate with defrost
    @pytest.mark.asyncio
    async def test_start_climate_defrost(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._post = AsyncMock(return_value={"commandId": "c1"})
        result = await c.start_climate("VIN1", defrost=True)
        assert result == {"commandId": "c1"}

    # Lines 350-360: check_action_status
    @pytest.mark.asyncio
    async def test_check_action_status_completed(self):
        c = self._make()
        c.last_action_id = "a1"
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"status": "completed"})
        assert await c.check_action_status("VIN1") is True

    @pytest.mark.asyncio
    async def test_check_action_status_pending(self):
        c = self._make()
        c.last_action_id = "a1"
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"status": "pending"})
        assert await c.check_action_status("VIN1") is False

    @pytest.mark.asyncio
    async def test_check_action_status_error(self):
        c = self._make()
        c.last_action_id = "a1"
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        assert await c.check_action_status("VIN1") is True



# ── Adapter: Lifecycle & Discovery ──────────────────────────────

# Source: tests/test_providers_adapters.py
class TestXpengProvider:
    """Tests for the XPeng provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.xpeng.adapter.XpengClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.xpeng.adapter import XpengProvider

            p = XpengProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "xpeng"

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
                {"vin": "VIN123", "nickname": "My XPeng", "model": "P7", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "xpeng"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "soc": 90,
                "charging": {"status": "idle"},
                "doors": {"locked": True},
                "climate": {"active": False},
                "powerState": "off",
                "odometer": 5000,
            }
        )
        provider._client.get_battery_status = AsyncMock(
            return_value={"soc": 90, "range": 400}
        )
        provider._client.get_vehicle_location = AsyncMock(
            return_value={"latitude": 31.2, "longitude": 121.5}
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 90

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

    def test_get_auth_status(self, provider):
        status = provider.get_auth_status()
        assert "authenticated" in status
        assert "otp_pending" in status
        assert status["otp_pending"] is False


# Source: tests/test_adapter_status_custom.py
class TestXpengAdapter:
    def _make_provider(self):
        from providers.xpeng.adapter import XpengProvider
        p = XpengProvider.__new__(XpengProvider)
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.xpeng.adapter import XpengProvider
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
        }
        location = {"latitude": 37.77, "longitude": -122.42}
        result = XpengProvider._parse_status(status, battery, location)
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
        from providers.xpeng.adapter import XpengProvider
        result = XpengProvider._parse_status({}, {}, {})
        _assert_normalized(result)

    def test_parse_status_battery_from_status(self):
        """Test fallback to status when battery dict is empty."""
        from providers.xpeng.adapter import XpengProvider
        status = {
            "soc": 60,
            "range": 150,
            "charging": {"status": "dc_charging", "plugState": "locked"},
        }
        result = XpengProvider._parse_status(status, {}, {})
        assert result["battery_percent"] == 60
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True

    def test_parse_status_charge_data_not_dict(self):
        from providers.xpeng.adapter import XpengProvider
        status = {"chargeState": "something"}
        result = XpengProvider._parse_status(status, {}, {})
        _assert_normalized(result)

    def test_parse_status_location_not_dict(self):
        from providers.xpeng.adapter import XpengProvider
        status = {"location": "invalid"}
        result = XpengProvider._parse_status(status, {}, {})
        assert result["location"]["lat"] is None

    def test_parse_status_bad_odometer(self):
        from providers.xpeng.adapter import XpengProvider
        status = {"odometer": "invalid"}
        result = XpengProvider._parse_status(status, {}, {})
        assert result["odometer"] is None

    def test_parse_status_bad_climate_temp(self):
        from providers.xpeng.adapter import XpengProvider
        status = {"climate": {"active": True, "targetTemp": "invalid"}}
        result = XpengProvider._parse_status(status, {}, {})
        assert result["climate_temp"] is None

    def test_bool_to_int(self):
        from providers.xpeng.adapter import _bool_to_int
        assert _bool_to_int(None) == 0
        assert _bool_to_int(True) == 1
        assert _bool_to_int(False) == 0
        assert _bool_to_int("open") == 1
        assert _bool_to_int("closed") == 0
        assert _bool_to_int(1) == 1

    def test_safe_int(self):
        from providers.xpeng.adapter import _safe_int
        assert _safe_int(None) is None
        assert _safe_int(80) == 80
        assert _safe_int("bad") is None

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        p._client.lock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="XPeng lock failed"):
            await p.lock("VIN1")

        p._client.unlock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="XPeng unlock failed"):
            await p.unlock("VIN1")

        p._client.start_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="XPeng start climate failed"):
            await p.start_climate("VIN1")

        p._client.stop_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="XPeng stop climate failed"):
            await p.stop_climate("VIN1")

        p._client.start_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="XPeng start charge failed"):
            await p.start_charge("VIN1")

        p._client.stop_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="XPeng stop charge failed"):
            await p.stop_charge("VIN1")

        p._client.set_charge_limits.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="XPeng set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.refresh_vehicle_data.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="XPeng failed to refresh"):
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
class TestXpengProviderExtended:
    """Gap-fill tests for the XPeng provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.xpeng.adapter.XpengClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.xpeng.adapter import XpengProvider

            p = XpengProvider(username="user", password="pass")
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
        with pytest.raises(AuthError, match="XPeng authentication failed"):
            await provider._do_authenticate()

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

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider._login_error = "old"
        provider.invalidate()
        assert provider.authenticated is False
        assert provider.login_error is None

    @pytest.mark.asyncio
    async def test_get_vehicles_not_authenticated(self, provider):
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status_not_authenticated(self, provider):
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicle_status("VIN123")



# ── Adapter: Commands ───────────────────────────────────────────

# Source: tests/test_adapter_commands.py
class TestXpengProviderCommands:
    """Tests for XpengProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.xpeng.adapter import XpengProvider
        return _make_custom_provider(XpengProvider)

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
        provider._client.start_climate.assert_awaited_once_with(
            vehicle_id=VID, temp_f=72, defrost=True,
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
        provider._client.set_charge_limits.assert_awaited_once_with(
            vehicle_id=VID, ac_limit=80, dc_limit=90,
        )

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="XPeng lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {}
        provider._client.get_battery_status.return_value = {}
        provider._client.get_vehicle_location.return_value = {}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)



# ── Adapter: Status Parsing ─────────────────────────────────────

# Source: tests/test_adapter_deep_final.py
class TestXpengParseStatusDeep:
    def test_parse_and_helpers(self):
        from providers.xpeng.adapter import XpengProvider
        p = _make_custom(XpengProvider)
        assert hasattr(XpengProvider, '_parse_status')



# ── Adapter: Error Handling & Auth Guards ───────────────────────

# Source: tests/test_adapter_auth_guards.py
class TestXpengAuthGuardsAndPassthrough:

    @pytest.fixture
    def provider(self):
        from providers.xpeng.adapter import XpengProvider
        return _make(XpengProvider)

    # Lines 109-110: get_vehicles exception wrapping
    @pytest.mark.asyncio
    async def test_get_vehicles_exception(self, provider):
        provider._client.get_vehicles = AsyncMock(
            side_effect=RuntimeError("net err")
        )
        with pytest.raises(VehicleApiError, match="XPeng failed to fetch"):
            await provider.get_vehicles()

    # Lines 142-143, 146-147: inner try for battery + location
    @pytest.mark.asyncio
    async def test_get_vehicle_status_inner_failures(self, provider):
        provider._client.get_vehicle_status = AsyncMock(return_value={})
        provider._client.get_battery_status = AsyncMock(
            side_effect=RuntimeError("no bat")
        )
        provider._client.get_vehicle_location = AsyncMock(
            side_effect=RuntimeError("no loc")
        )
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)

    # Line 150: (AuthError, VehicleApiError) passthrough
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
    async def test_unlock_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.unlock(VID)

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

