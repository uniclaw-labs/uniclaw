"""Tests for the Nissan provider adapter and client.

Source: providers.nissan.adapter, providers.nissan.client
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
class TestNissanClient:
    """Nissan-specific tests: login, session refresh, polling, commands."""

    @pytest.fixture
    def client(self):
        with patch("providers.nissan.client._build_ssl_context", return_value=MagicMock()):
            from providers.nissan.client import NissanClient
            c = NissanClient("user", "pass", region="US")
            c._last_request_time = 0
            return c

    @pytest.mark.asyncio
    async def test_login_success(self, client):
        session = make_mock_session(200, json_data={
            "VehicleInfoList": {"vehicleInfo": [{"vin": "NIS1", "DCMID": "dcm-1"}]},
            "custom_sessionid": "sess-1",
        })
        client._session = session
        result = await client.login()
        assert client.vin == "NIS1"
        assert client.custom_sessionid == "sess-1"
        assert len(client.vehicles) == 1

    @pytest.mark.asyncio
    async def test_login_no_vehicles_raises(self, client):
        session = make_mock_session(200, json_data={"VehicleInfoList": {}})
        client._session = session
        with pytest.raises(AuthError, match="No vehicles found"):
            await client.login()

    @pytest.mark.asyncio
    async def test_login_failure_401(self, client):
        session = make_mock_session(401, text="Unauthorized")
        client._session = session
        with pytest.raises(AuthError):
            await client.login()

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, client):
        client.login = AsyncMock(return_value={"vin": "NIS1"})
        result = await client.refresh_session()
        assert result is True

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, client):
        client.login = AsyncMock(side_effect=AuthError("fail"))
        result = await client.refresh_session()
        assert result is False

    @pytest.mark.asyncio
    async def test_get_vehicles_calls_login_if_empty(self, client):
        client.vehicles = []
        client.login = AsyncMock(return_value={})
        client.vehicles = [{"vin": "NIS1"}]  # login would populate
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_get_battery_status(self, client):
        client._last_request_time = 0
        session = make_mock_session(200, json_data={
            "BatteryStatusRecords": {"BatteryStatus": {"SOC": {"Value": "80"}}}
        })
        client._session = session
        result = await client.get_battery_status()
        assert "BatteryStatus" in result

    @pytest.mark.asyncio
    async def test_request_battery_status_update(self, client):
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"resultKey": "rk-1"})
        client._session = session
        result = await client.request_battery_status_update()
        assert client.last_result_key == "rk-1"

    @pytest.mark.asyncio
    async def test_get_battery_status_check_result(self, client):
        client._last_request_time = 0
        client.last_result_key = "rk-1"
        session = make_mock_session(200, json_data={"responseFlag": "1"})
        client._session = session
        result = await client.get_battery_status_check_result()
        assert result["responseFlag"] == "1"

    @pytest.mark.asyncio
    async def test_get_battery_status_check_result_no_key(self, client):
        client.last_result_key = None
        with pytest.raises(VehicleApiError, match="No result key"):
            await client.get_battery_status_check_result()

    @pytest.mark.asyncio
    async def test_start_climate(self, client):
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"resultKey": "rk-2"})
        client._session = session
        await client.start_climate()

    @pytest.mark.asyncio
    async def test_stop_climate(self, client):
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"resultKey": "rk-3"})
        client._session = session
        await client.stop_climate()

    @pytest.mark.asyncio
    async def test_lock(self, client):
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"resultKey": "rk-4"})
        client._session = session
        await client.lock()

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"resultKey": "rk-5"})
        client._session = session
        await client.unlock()

    @pytest.mark.asyncio
    async def test_start_charge(self, client):
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"resultKey": "rk-6"})
        client._session = session
        await client.start_charge()

    @pytest.mark.asyncio
    async def test_stop_charge_unsupported(self, client):
        result = await client.stop_charge()
        assert result["status"] == "unsupported"

    @pytest.mark.asyncio
    async def test_check_action_status_no_key(self, client):
        client.last_result_key = None
        result = await client.check_action_status()
        assert result is True

    @pytest.mark.asyncio
    async def test_check_action_status_completed(self, client):
        client.last_result_key = "rk-1"
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"responseFlag": "1"})
        client._session = session
        result = await client.check_action_status("rk-1")
        assert result is True

    def test_base_params(self, client):
        client.vin = "NIS1"
        client.dcm_id = "dcm-1"
        client.custom_sessionid = "sess-1"
        params = client._base_params()
        assert params["VIN"] == "NIS1"
        assert params["DCMID"] == "dcm-1"
        assert params["custom_sessionid"] == "sess-1"


# Source: tests/test_client_deep_2.py
class TestNissanClient_ClientDeep2:
    def _make(self):
        from providers.nissan.client import NissanClient
        c = _make_client(NissanClient)
        c.username = "user"
        c.password = "pass"
        c.region = "US"
        c.base_url = "https://gdcportalgw.its-mo.com/api_v230317_NE/gdc"
        c.custom_sessionid = "sess1"
        c.vin = "VIN123"
        c.dcm_id = "dcm1"
        c.user_vehicle_bound_time = ""
        c.vehicles = []
        c.last_result_key = None
        return c

    # Lines 45-46: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.nissan.client import _build_ssl_context
        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # Line 102: _throttle sleeps
    @pytest.mark.asyncio
    async def test_throttle_sleeps(self):
        c = self._make()
        c._last_request_time = time.monotonic()  # just now
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await c._throttle()
            mock_sleep.assert_called_once()

    # Line 146: _post wraps ClientError
    @pytest.mark.asyncio
    async def test_post_network_error(self):
        c = self._make()
        c._throttle = AsyncMock()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("conn fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(VehicleApiError, match="Network error"):
            await c._post("TestEndpoint.php")

    # Lines 162-163: _handle_response non-JSON
    @pytest.mark.asyncio
    async def test_handle_response_non_json(self):
        c = self._make()
        resp = MockResponse(200, text="not json")
        with pytest.raises(VehicleApiError, match="Non-JSON"):
            await c._handle_response(resp)

    # Lines 167-170: _handle_response status >= 400 in body + auth error
    @pytest.mark.asyncio
    async def test_handle_response_body_auth_error(self):
        c = self._make()
        resp = MockResponse(200, json_data={"status": 401, "message": "auth required"})
        with pytest.raises(AuthError, match="Nissan auth error"):
            await c._handle_response(resp)

    @pytest.mark.asyncio
    async def test_handle_response_body_api_error(self):
        c = self._make()
        resp = MockResponse(200, json_data={"status": 500, "message": "server error"})
        with pytest.raises(VehicleApiError, match="Nissan API error"):
            await c._handle_response(resp)

    # Line 199: login vehicleInfo is a dict (single vehicle)
    @pytest.mark.asyncio
    async def test_login_single_vehicle_dict(self):
        c = self._make()
        c._post = AsyncMock(return_value={
            "VehicleInfoList": {
                "vehicleInfo": {
                    "vin": "TESTVIN123",
                    "DCMID": "dcm",
                    "UserVehicleBoundTime": "2024",
                    "custom_sessionid": "sess",
                }
            },
            "custom_sessionid": "sess",
        })
        result = await c.login()
        assert c.vin == "TESTVIN123"
        assert len(c.vehicles) == 1

    # Line 215: login fallback custom_sessionid from primary
    @pytest.mark.asyncio
    async def test_login_custom_sessionid_from_primary(self):
        c = self._make()
        c._post = AsyncMock(return_value={
            "VehicleInfoList": {
                "vehicleInfo": [
                    {"vin": "VIN1", "DCMID": "d", "custom_sessionid": "sess_from_primary"}
                ]
            },
        })
        result = await c.login()
        assert c.custom_sessionid == "sess_from_primary"

    # Line 242: get_vehicles triggers login
    @pytest.mark.asyncio
    async def test_get_vehicles_triggers_login(self):
        c = self._make()
        c.vehicles = []
        c.login = AsyncMock(return_value={
            "VehicleInfoList": {"vehicleInfo": [{"vin": "V1"}]}
        })
        # After login, vehicles should be set
        async def fake_login():
            c.vehicles = [{"vin": "V1"}]
        c.login = AsyncMock(side_effect=fake_login)
        result = await c.get_vehicles()
        assert len(result) == 1

    # Lines 298-303: get_climate_result
    @pytest.mark.asyncio
    async def test_get_climate_result(self):
        c = self._make()
        c.last_result_key = "key1"
        c._post = AsyncMock(return_value={"status": "done"})
        result = await c.get_climate_result()
        assert result == {"status": "done"}

    @pytest.mark.asyncio
    async def test_get_climate_result_no_key(self):
        c = self._make()
        c.last_result_key = None
        with pytest.raises(VehicleApiError, match="No result key"):
            await c.get_climate_result()

    # Lines 342-345: get_location
    @pytest.mark.asyncio
    async def test_get_location(self):
        c = self._make()
        c._post = AsyncMock(return_value={"resultKey": "loc1"})
        result = await c.get_location()
        assert c.last_result_key == "loc1"

    # Lines 349-354: get_location_result
    @pytest.mark.asyncio
    async def test_get_location_result(self):
        c = self._make()
        c.last_result_key = "loc1"
        c._post = AsyncMock(return_value={"lat": 40.0})
        result = await c.get_location_result()
        assert result == {"lat": 40.0}

    @pytest.mark.asyncio
    async def test_get_location_result_no_key(self):
        c = self._make()
        c.last_result_key = None
        with pytest.raises(VehicleApiError, match="No result key"):
            await c.get_location_result()

    # Lines 372-373: check_action_status returns False on error
    @pytest.mark.asyncio
    async def test_check_action_status_error(self):
        c = self._make()
        c.last_result_key = "key1"
        c.get_battery_status_check_result = AsyncMock(
            side_effect=VehicleApiError("fail")
        )
        assert await c.check_action_status() is False



# ── Adapter: Lifecycle & Discovery ──────────────────────────────

# Source: tests/test_providers_adapters.py
class TestNissanProvider:
    """Tests for the Nissan Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.nissan.adapter.NissanClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.nissan.adapter import NissanProvider

            p = NissanProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "nissan"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.login = AsyncMock()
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

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider._client.custom_sessionid = "sess123"
        provider.invalidate()
        assert provider.authenticated is False


# Source: tests/test_adapter_status_custom.py
class TestNissanAdapter:
    def _make_provider(self):
        from providers.nissan.adapter import NissanProvider
        p = NissanProvider.__new__(NissanProvider)
        p._client = AsyncMock()
        p._client.region = "US"
        p._client.vin = "NISSAN123"
        p._client.custom_sessionid = "sid"
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.nissan.adapter import NissanProvider
        raw = {
            "BatteryStatus": {
                "SOC": {"Value": 80},
                "BatteryChargingStatus": "NORMAL_CHARGING",
            },
            "PluginState": "CONNECTED",
            "TimeRequiredToFull": {
                "HourRequiredToFull": 2,
                "MinutesRequiredToFull": 30,
            },
            "CruisingRangeAcOn": "100000",
            "CruisingRangeAcOff": "120000",
            "OperationDateAndTime": "2025-01-01T00:00:00Z",
        }
        result = NissanProvider._parse_status(raw)
        _assert_normalized(result)
        assert result["battery_percent"] == 80
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["charge_remaining_minutes"] == 150

    def test_parse_status_empty(self):
        from providers.nissan.adapter import NissanProvider
        result = NissanProvider._parse_status({})
        _assert_normalized(result)
        assert result["battery_percent"] is None

    def test_parse_status_no_charge_time(self):
        from providers.nissan.adapter import NissanProvider
        raw = {"TimeRequiredToFull": {}}
        result = NissanProvider._parse_status(raw)
        assert result["charge_remaining_minutes"] is None

    def test_parse_status_battery_no_soc(self):
        """Test when BatteryStatus is a dict but has no SOC."""
        from providers.nissan.adapter import NissanProvider
        raw = {"BatteryStatus": {"BatteryChargingStatus": "NOT_CHARGING"}}
        result = NissanProvider._parse_status(raw)
        assert result["battery_percent"] is None
        assert result["is_charging"] is False

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        p._client.lock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Nissan lock failed"):
            await p.lock("VIN1")

        p._client.unlock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Nissan unlock failed"):
            await p.unlock("VIN1")

        p._client.start_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Nissan start climate failed"):
            await p.start_climate("VIN1")

        p._client.stop_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Nissan stop climate failed"):
            await p.stop_climate("VIN1")

        p._client.start_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Nissan start charge failed"):
            await p.start_charge("VIN1")

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.request_battery_status_update.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Failed to refresh Nissan"):
            await p.refresh_vehicle_data("VIN1")

    @pytest.mark.asyncio
    async def test_check_action_status_error(self):
        p = self._make_provider()
        p._client.check_action_status.side_effect = RuntimeError("err")
        result = await p.check_action_status("VIN1")
        assert result is False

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
class TestNissanProviderExtended:
    """Gap-fill tests for the Nissan Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.nissan.adapter.NissanClient") as MockClient:
            mock_client = MagicMock()
            mock_client.region = "US"
            mock_client.vin = None
            mock_client.custom_sessionid = None
            MockClient.return_value = mock_client

            from providers.nissan.adapter import NissanProvider

            p = NissanProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    @pytest.mark.asyncio
    async def test_authenticate_auth_error_re_raised(self, provider):
        provider._client.login = AsyncMock(
            side_effect=AuthError("bad creds")
        )
        with pytest.raises(AuthError):
            await provider._do_authenticate()

    @pytest.mark.asyncio
    async def test_authenticate_generic_exception_wrapped(self, provider):
        provider._client.login = AsyncMock(
            side_effect=Exception("network error")
        )
        with pytest.raises(AuthError, match="Nissan authentication failed"):
            await provider._do_authenticate()

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "VIN123", "nickname": "My Leaf", "modelname": "Leaf", "modelyear": "2023"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "VIN123"
        assert vehicles[0].provider_type == "nissan"
        assert isinstance(vehicles[0], VehicleInfo)

    @pytest.mark.asyncio
    async def test_get_vehicles_not_authenticated(self, provider):
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_battery_status = AsyncMock(
            return_value={
                "BatteryStatus": {
                    "SOC": {"Value": "80"},
                    "BatteryChargingStatus": "NOT_CHARGING",
                },
                "PluginState": "CONNECTED",
                "CruisingRangeAcOff": "160000",
                "OperationDateAndTime": "2024-01-01T12:00:00",
            }
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 80
        assert status["is_plugged_in"] is True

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
        assert "region" in status
        assert status["otp_pending"] is False


# Source: tests/test_provider_adapters_extended.py
class TestNissanProviderDeepCoverage:
    """Deep coverage tests for the Nissan Connect adapter."""

    @pytest.fixture
    def provider(self):
        with patch("providers.nissan.adapter.NissanClient") as MockClient:
            mock_client = MagicMock()
            mock_client.region = "US"
            mock_client.vin = None
            mock_client.custom_sessionid = None
            MockClient.return_value = mock_client

            from providers.nissan.adapter import NissanProvider

            p = NissanProvider(username="user", password="pass")
            p._client = mock_client
            p._authenticated = True
            yield p

    @pytest.mark.asyncio
    async def test_lock_success(self, provider):
        """lock() calls client.lock()."""
        provider._client.lock = AsyncMock()
        await provider.lock("VIN1")
        provider._client.lock.assert_called_once_with("VIN1")

    @pytest.mark.asyncio
    async def test_lock_not_authenticated(self, provider):
        """lock() raises AuthError when not authenticated."""
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.lock("VIN1")

    @pytest.mark.asyncio
    async def test_unlock_success(self, provider):
        """unlock() calls client.unlock()."""
        provider._client.unlock = AsyncMock()
        await provider.unlock("VIN1")
        provider._client.unlock.assert_called_once_with("VIN1")

    @pytest.mark.asyncio
    async def test_start_climate_success(self, provider):
        """start_climate() calls client.start_climate()."""
        provider._client.start_climate = AsyncMock()
        await provider.start_climate("VIN1", temp=72)
        provider._client.start_climate.assert_called_once_with("VIN1", temp=72)

    @pytest.mark.asyncio
    async def test_stop_climate_success(self, provider):
        """stop_climate() calls client.stop_climate()."""
        provider._client.stop_climate = AsyncMock()
        await provider.stop_climate("VIN1")
        provider._client.stop_climate.assert_called_once_with("VIN1")

    @pytest.mark.asyncio
    async def test_start_charge_success(self, provider):
        """start_charge() calls client.start_charge()."""
        provider._client.start_charge = AsyncMock()
        await provider.start_charge("VIN1")
        provider._client.start_charge.assert_called_once_with("VIN1")

    @pytest.mark.asyncio
    async def test_lock_exception_wraps(self, provider):
        """lock() wraps generic Exception in VehicleApiError."""
        provider._client.lock = AsyncMock(side_effect=Exception("timeout"))
        with pytest.raises(VehicleApiError, match="Nissan lock failed"):
            await provider.lock("VIN1")

    @pytest.mark.asyncio
    async def test_get_vehicle_status_exception(self, provider):
        """get_vehicle_status() wraps Exception in VehicleApiError."""
        provider._client.get_battery_status = AsyncMock(
            side_effect=Exception("API down")
        )
        with pytest.raises(VehicleApiError, match="Failed to get Nissan vehicle status"):
            await provider.get_vehicle_status("VIN1")

    def test_invalidate_resets_session(self, provider):
        """invalidate() clears session ID."""
        provider._authenticated = True
        provider._client.custom_sessionid = "abc123"
        provider.invalidate()
        assert provider.authenticated is False
        assert provider._client.custom_sessionid is None



# ── Adapter: Commands ───────────────────────────────────────────

# Source: tests/test_adapter_commands.py
class TestNissanProviderCommands:
    """Tests for NissanProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.nissan.adapter import NissanProvider
        obj = NissanProvider.__new__(NissanProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._client = AsyncMock()
        return obj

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
        await provider.start_climate(VID, temp=70)
        provider._client.start_climate.assert_awaited_once_with(VID, temp=70)

    @pytest.mark.asyncio
    async def test_stop_climate_success(self, provider):
        await provider.stop_climate(VID)
        provider._client.stop_climate.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_start_charge_success(self, provider):
        await provider.start_charge(VID)
        provider._client.start_charge.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_noop(self, provider):
        # Nissan stop_charge is a no-op (just logs warning)
        await provider.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_noop(self, provider):
        # Nissan set_charge_limits is a no-op (just logs)
        await provider.set_charge_limits(VID, ac=80, dc=90)

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="Nissan lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_battery_status.return_value = {"BatteryStatus": {}, "PluginState": ""}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)
        provider._client.get_battery_status.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_not_authenticated(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicle_status(VID)



# ── Adapter: Status Parsing ─────────────────────────────────────

# Source: tests/test_adapter_deep_final.py
class TestNissanParseStatusDeep:
    def test_parse_and_helpers(self):
        from providers.nissan.adapter import NissanProvider
        p = _make_custom(NissanProvider)
        # Verify it has _parse_status
        assert hasattr(NissanProvider, '_parse_status')



# ── Adapter: Error Handling & Auth Guards ───────────────────────

# Source: tests/test_adapter_auth_guards.py
class TestNissanAuthGuardsAndPassthrough:

    @pytest.fixture
    def provider(self):
        from providers.nissan.adapter import NissanProvider
        p = _make(NissanProvider)
        p._client.region = "US"
        p._client.vin = "TEST"
        p._client.custom_sessionid = None
        return p

    # -- AuthError passthrough tests --

    @pytest.mark.asyncio
    async def test_get_vehicle_status_auth_passthrough(self, provider):
        provider._client.get_battery_status = AsyncMock(
            side_effect=AuthError("expired")
        )
        with pytest.raises(AuthError, match="expired"):
            await provider.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_auth_passthrough(self, provider):
        provider._client.request_battery_status_update = AsyncMock(
            side_effect=AuthError("expired")
        )
        with pytest.raises(AuthError, match="expired"):
            await provider.refresh_vehicle_data(VID)

    @pytest.mark.asyncio
    async def test_lock_auth_passthrough(self, provider):
        provider._client.lock = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_unlock_auth_passthrough(self, provider):
        provider._client.unlock = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.unlock(VID)

    @pytest.mark.asyncio
    async def test_start_climate_auth_passthrough(self, provider):
        provider._client.start_climate = AsyncMock(
            side_effect=AuthError("expired")
        )
        with pytest.raises(AuthError, match="expired"):
            await provider.start_climate(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_auth_passthrough(self, provider):
        provider._client.stop_climate = AsyncMock(
            side_effect=AuthError("expired")
        )
        with pytest.raises(AuthError, match="expired"):
            await provider.stop_climate(VID)

    @pytest.mark.asyncio
    async def test_start_charge_auth_passthrough(self, provider):
        provider._client.start_charge = AsyncMock(
            side_effect=AuthError("expired")
        )
        with pytest.raises(AuthError, match="expired"):
            await provider.start_charge(VID)

    # -- Not-authenticated guard tests --

    @pytest.mark.asyncio
    async def test_get_vehicle_status_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicle_status(VID)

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
    async def test_check_action_status_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.check_action_status(VID)


# Source: tests/test_adapter_auth_guards.py
class TestNissanHelperEdgeCases:
    """Lines 369-370: _safe_float exception branch."""

    def test_safe_float_error(self):
        from providers.nissan.adapter import _safe_float
        assert _safe_float("bad") is None

    def test_safe_int_error(self):
        from providers.nissan.adapter import _safe_int
        assert _safe_int("bad") is None

