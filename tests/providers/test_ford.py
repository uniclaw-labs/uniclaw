"""Tests for the Ford provider adapter and client.

Source: providers.ford.adapter, providers.ford.client
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.helpers.aiohttp_mocks import (
    MockResponse,
    make_mock_session,
    make_multi_response_session,
)
from tests.providers.conftest import (
    EXPECTED_DOOR_KEYS,
    EXPECTED_STATUS_KEYS,
)
from uniclaw.errors import AuthError, VehicleApiError

# -- Shared helpers --------------------------------------------------------

EXPECTED_STATUS_KEYS_LOCAL = {
    "battery_percent",
    "is_charging",
    "is_plugged_in",
    "battery_preconditioning",
    "charge_remaining_minutes",
    "charge_limits",
    "ev_range_miles",
    "fuel_range_miles",
    "total_range_miles",
    "doors_locked",
    "doors",
    "engine_on",
    "climate_on",
    "climate_temp",
    "defrost_on",
    "location",
    "odometer",
    "battery_12v_percent",
    "tire_pressure_warning",
    "low_fuel_light",
    "last_synced",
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
    assert set(status.keys()) >= EXPECTED_STATUS_KEYS, (
        f"Missing keys: {EXPECTED_STATUS_KEYS - set(status.keys())}"
    )
    assert isinstance(status["doors"], dict)
    assert set(status["doors"].keys()) >= EXPECTED_DOOR_KEYS, (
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
class TestFordPassClient:
    """Ford-specific tests: multi-step auth, Autonomic token, commands."""

    @pytest.fixture
    def client(self):
        with patch("providers.ford.client._build_ssl_context", return_value=MagicMock()):
            from providers.ford.client import FordPassClient

            return FordPassClient("user", "pass")

    @pytest.mark.asyncio
    async def test_authenticate_success(self, client):
        """Ford auth: SSO token + Autonomic exchange."""
        session = make_multi_response_session(
            [
                MockResponse(
                    200,
                    json_data={
                        "access_token": "ford-tok",
                        "refresh_token": "ford-ref",
                        "expires_in": 3600,
                    },
                ),
                MockResponse(200, json_data={"access_token": "auto-tok"}),
            ]
        )
        client._session = session
        result = await client.authenticate()
        assert result is True
        assert client._access_token == "ford-tok"
        assert client._autonomic_token == "auto-tok"

    @pytest.mark.asyncio
    async def test_authenticate_sso_failure(self, client):
        """Ford SSO login failure raises AuthError."""
        session = make_mock_session(401, text="Invalid credentials")
        client._session = session
        with pytest.raises(AuthError, match="Ford SSO"):
            await client.authenticate()

    @pytest.mark.asyncio
    async def test_authenticate_no_access_token(self, client):
        """Ford SSO returns empty access_token."""
        session = make_multi_response_session(
            [
                MockResponse(200, json_data={"refresh_token": "ref"}),
            ]
        )
        client._session = session
        with pytest.raises(AuthError, match="did not return an access token"):
            await client.authenticate()

    @pytest.mark.asyncio
    async def test_autonomic_token_failure(self, client):
        """Autonomic token exchange failure raises AuthError."""
        session = make_multi_response_session(
            [
                MockResponse(200, json_data={"access_token": "ford-tok", "expires_in": 3600}),
                MockResponse(400, text="bad exchange"),
            ]
        )
        client._session = session
        with pytest.raises(AuthError, match="Autonomic"):
            await client.authenticate()

    @pytest.mark.asyncio
    async def test_refresh_auth_success(self, client):
        """Refresh token path."""
        client._refresh_token = "ref-tok"
        session = make_multi_response_session(
            [
                MockResponse(
                    200,
                    json_data={
                        "access_token": "new-ford",
                        "refresh_token": "new-ref",
                        "expires_in": 3600,
                    },
                ),
                MockResponse(200, json_data={"access_token": "new-auto"}),
            ]
        )
        client._session = session
        result = await client.refresh_auth()
        assert result is True
        assert client._access_token == "new-ford"

    @pytest.mark.asyncio
    async def test_refresh_auth_no_refresh_token(self, client):
        """Refresh with no refresh_token returns False."""
        client._refresh_token = None
        result = await client.refresh_auth()
        assert result is False

    @pytest.mark.asyncio
    async def test_refresh_auth_failure(self, client):
        """Refresh token HTTP error returns False."""
        client._refresh_token = "ref-tok"
        session = make_mock_session(401, text="expired")
        client._session = session
        result = await client.refresh_auth()
        assert result is False

    def test_is_token_valid(self, client):
        """Token validity check."""
        assert client.is_token_valid is False
        client._autonomic_token = "tok"
        client._token_expiry = time.time() + 3600
        assert client.is_token_valid is True
        client._token_expiry = time.time() - 10
        assert client.is_token_valid is False

    @pytest.mark.asyncio
    async def test_ensure_auth_calls_authenticate(self, client):
        """_ensure_auth calls authenticate when token is invalid."""
        client._autonomic_token = None
        client._refresh_token = None
        client.authenticate = AsyncMock()
        await client._ensure_auth()
        client.authenticate.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_ensure_auth_calls_refresh(self, client):
        """_ensure_auth tries refresh first when token expired."""
        client._autonomic_token = "tok"
        client._token_expiry = time.time() - 10
        client._refresh_token = "ref"
        client.refresh_auth = AsyncMock(return_value=True)
        await client._ensure_auth()
        client.refresh_auth.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        """get_vehicles parses the response."""
        client._ensure_auth = AsyncMock()
        session = make_mock_session(
            200, json_data={"vehicles": [{"vin": "VIN1", "nickName": "My Ford"}]}
        )
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0]["vin"] == "VIN1"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, client):
        """get_vehicle_status calls correct URL."""
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"vehiclestatus": {"battery": {}}})
        client._session = session
        result = await client.get_vehicle_status("VIN1")
        assert "vehiclestatus" in result

    @pytest.mark.asyncio
    async def test_lock(self, client):
        """lock sends PUT and stores commandId."""
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-1"})
        client._session = session
        await client.lock("VIN1")
        assert client.last_command_id == "cmd-1"

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        """unlock sends DELETE."""
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-2"})
        client._session = session
        await client.unlock("VIN1")
        assert client.last_command_id == "cmd-2"

    @pytest.mark.asyncio
    async def test_start_climate(self, client):
        """start_climate sends PUT with climate body."""
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-3"})
        client._session = session
        await client.start_climate("VIN1", temp_f=72)
        assert client.last_command_id == "cmd-3"

    @pytest.mark.asyncio
    async def test_stop_climate(self, client):
        """stop_climate delegates to stop_engine."""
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
        assert client.last_command_id == "cmd-5"

    @pytest.mark.asyncio
    async def test_stop_charge(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-6"})
        client._session = session
        await client.stop_charge("VIN1")

    @pytest.mark.asyncio
    async def test_check_command_status_no_command(self, client):
        """check_command_status returns True when no command pending."""
        client.last_command_id = None
        result = await client.check_command_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_command_status_completed(self, client):
        """check_command_status returns True when COMPLETED."""
        client.last_command_id = "cmd-1"
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"status": "COMPLETED"})
        client._session = session
        result = await client.check_command_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_set_charge_limits(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={})
        client._session = session
        await client.set_charge_limits("VIN1", ac_limit=80, dc_limit=90)

    @pytest.mark.asyncio
    async def test_request_refresh(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={})
        client._session = session
        await client.request_refresh("VIN1")

    def test_auth_headers_include_autonomic_token(self, client):
        client._autonomic_token = "auto-tok"
        headers = client._auth_headers()
        assert headers["auth-token"] == "auto-tok"

    @pytest.mark.asyncio
    async def test_handle_response_403_raises_auth_error(self, client):
        resp = MockResponse(403, text="Forbidden")
        with pytest.raises(AuthError, match="forbidden"):
            await client._handle_response(resp)


# Source: tests/test_client_deep_2.py
class TestFordClient:
    def _make(self):
        from providers.ford.client import FordPassClient

        c = _make_client(FordPassClient)
        c.username = "user"
        c.password = "pass"
        c._autonomic_token = "auto_tok"
        c.vehicles = []
        c.last_command_id = None
        return c

    # Lines 37-38: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.ford.client import _build_ssl_context

        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # Line 102: _handle_response non-JSON + status < 400 returns {}
    @pytest.mark.asyncio
    async def test_handle_response_non_json_success(self):
        c = self._make()
        resp = MockResponse(200, text="not json")
        result = await c._handle_response(resp)
        assert result == {}

    # Line 148: authenticate ClientError
    @pytest.mark.asyncio
    async def test_authenticate_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Ford SSO connection error"):
            await c.authenticate()

    # Line 195: _get_autonomic_token ClientError
    @pytest.mark.asyncio
    async def test_get_autonomic_token_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Autonomic connection error"):
            await c._get_autonomic_token()

    # Line 199: _get_autonomic_token no access_token
    @pytest.mark.asyncio
    async def test_get_autonomic_token_no_token(self):
        c = self._make()
        session = make_mock_session(200, {"no_token": True})
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Autonomic did not return"):
            await c._get_autonomic_token()

    # Lines 233-235: refresh_auth ClientError
    @pytest.mark.asyncio
    async def test_refresh_auth_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # Line 243: refresh_auth no access_token
    @pytest.mark.asyncio
    async def test_refresh_auth_no_access_token(self):
        c = self._make()
        session = make_mock_session(200, {"refresh_token": "rt"})
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # Lines 280-286: _post
    @pytest.mark.asyncio
    async def test_post(self):
        c = self._make()
        c._ensure_auth = AsyncMock()
        session = make_mock_session(200, {"ok": True})
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c._post("http://test", body={"key": "val"})
        assert result == {"ok": True}

    # Line 305: get_vehicles dict vehicle
    @pytest.mark.asyncio
    async def test_get_vehicles_dict(self):
        c = self._make()
        c._get = AsyncMock(return_value={"vehicles": {"vin": "V1"}})
        result = await c.get_vehicles()
        assert result == [{"vin": "V1"}]

    # Lines 348-353: start_engine / stop_engine
    @pytest.mark.asyncio
    async def test_start_engine(self):
        c = self._make()
        c._put = AsyncMock(return_value={"commandId": "cmd1"})
        await c.start_engine("VIN1")
        assert c.last_command_id == "cmd1"

    @pytest.mark.asyncio
    async def test_stop_engine(self):
        c = self._make()
        c._delete = AsyncMock(return_value={"commandId": "cmd2"})
        await c.stop_engine("VIN1")
        assert c.last_command_id == "cmd2"

    # Lines 444-445: check_command_status error
    @pytest.mark.asyncio
    async def test_check_command_status_error(self):
        c = self._make()
        c.last_command_id = "cmd1"
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        assert await c.check_command_status("V1") is True


# ── Adapter: Lifecycle & Discovery ──────────────────────────────


# Source: tests/test_providers_adapters.py
class TestFordProvider:
    """Tests for the Ford (FordPass) provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.ford.adapter.FordPassClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.ford.adapter import FordProvider

            p = FordProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "ford"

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
    async def test_authenticate_failure(self, provider):
        from uniclaw.errors import AuthError

        provider._client.authenticate = AsyncMock(side_effect=AuthError("bad creds"))
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error is not None

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {
                    "vin": "VIN123",
                    "nickName": "My Ford",
                    "modelName": "Mustang Mach-E",
                    "modelYear": "2024",
                }
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "ford"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "vehiclestatus": {
                    "battery": {},
                    "doorStatus": {},
                    "gps": {},
                }
            }
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_commands(self, provider):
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
class TestFordAdapter:
    """Tests for providers.ford.adapter.FordProvider."""

    def _make_provider(self):
        from providers.ford.adapter import FordProvider

        p = FordProvider.__new__(FordProvider)
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        return p

    # -- _parse_status: full data ---
    def test_parse_status_full(self):
        from providers.ford.adapter import FordProvider

        raw = {
            "vehiclestatus": {
                "battery": {
                    "batteryHealth": {"value": "95"},
                    "batteryStatusActual": {"value": "12.5"},
                },
                "elVehDTE": {
                    "value": "200",
                    "chargeLevel": {"value": "90"},
                    "chargeTarget": {"value": "80"},
                },
                "chargingStatus": {"value": "ChargingAC"},
                "plugStatus": {"value": "Connected"},
                "fuel": {"distanceToEmpty": "150", "fuelLevel": "5"},
                "doorStatus": {
                    "driverDoor": {"value": "OPEN"},
                    "passengerDoor": {"value": "Closed"},
                    "leftRearDoor": {"value": "Closed"},
                    "rightRearDoor": {"value": "AJAR"},
                    "tailgate": {"value": "Closed"},
                    "hood": {"value": "Closed"},
                },
                "lockStatus": {"value": "LOCKED"},
                "ignitionStatus": {"value": "Run"},
                "remoteStartStatus": {
                    "value": 1,
                    "remoteStartTemperature": {"value": "72"},
                },
                "gps": {"latitude": "37.7749", "longitude": "-122.4194"},
                "odometer": {"value": "15000"},
                "tirePressure": {
                    "frontLeft": {"value": "Alert"},
                    "frontRight": {"value": "Normal"},
                },
                "chargeEndTime": {"value": "120"},
                "lastRefresh": "2025-01-01T00:00:00Z",
            }
        }
        result = FordProvider._parse_status(raw)
        _assert_normalized(result)
        assert result["battery_percent"] == 95
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["doors_locked"] is True
        assert result["doors"]["front_left"] == 1
        assert result["doors"]["front_right"] == 0
        assert result["doors"]["back_right"] == 1
        assert result["engine_on"] is True
        assert result["climate_on"] is True
        assert result["climate_temp"] == "72"
        assert result["tire_pressure_warning"] is True
        assert result["low_fuel_light"] is True  # fuelLevel=5 < 10
        assert result["ev_range_miles"] == 200.0
        assert result["fuel_range_miles"] == 150.0
        assert result["total_range_miles"] == 350.0
        assert result["odometer"] == 15000.0
        assert result["charge_remaining_minutes"] == 120
        assert result["charge_limits"]["ac"] == 80
        assert result["battery_12v_percent"] == 12
        assert result["last_synced"] == "2025-01-01T00:00:00Z"

    # -- _parse_status: empty dict (default fallbacks) ---
    def test_parse_status_empty(self):
        from providers.ford.adapter import FordProvider

        result = FordProvider._parse_status({})
        _assert_normalized(result)
        assert result["battery_percent"] is None
        assert result["is_charging"] is False
        assert result["is_plugged_in"] is False
        assert result["doors_locked"] is None
        assert result["engine_on"] is False
        assert result["climate_on"] is False
        assert result["tire_pressure_warning"] is False
        assert result["ev_range_miles"] is None
        assert result["fuel_range_miles"] is None
        assert result["total_range_miles"] is None

    # -- _parse_status: battery from alternate keys ---
    def test_parse_status_alt_keys(self):
        from providers.ford.adapter import FordProvider

        raw = {
            "vehicleStatus": {
                "batteryFillLevel": {"value": "88"},
                "ignitionStatus": {"value": "On"},
                "elVehDTE": {"value": "100"},
                "serverTime": "2025-06-01",
            }
        }
        result = FordProvider._parse_status(raw)
        assert result["battery_percent"] == 88
        assert result["engine_on"] is True
        assert result["ev_range_miles"] == 100.0
        assert result["total_range_miles"] == 100.0
        assert result["last_synced"] == "2025-06-01"

    # -- _parse_status: battery_percent invalid ---
    def test_parse_status_bad_battery(self):
        from providers.ford.adapter import FordProvider

        raw = {"vehiclestatus": {"battery": {"batteryHealth": {"value": "invalid"}}}}
        result = FordProvider._parse_status(raw)
        assert result["battery_percent"] is None

    # -- _parse_status: only fuel range (no ev) ---
    def test_parse_status_fuel_only(self):
        from providers.ford.adapter import FordProvider

        raw = {"vehiclestatus": {"fuel": {"distanceToEmpty": "200"}}}
        result = FordProvider._parse_status(raw)
        assert result["fuel_range_miles"] == 200.0
        assert result["total_range_miles"] == 200.0
        assert result["ev_range_miles"] is None

    # -- _safe_get helper with non-dict ---
    def test_safe_get_non_dict(self):
        from providers.ford.adapter import _safe_get

        assert _safe_get("not_a_dict", "key") is None
        assert _safe_get({"a": None}, "a", "b") is None

    # -- _safe_float helper ---
    def test_safe_float_invalid(self):
        from providers.ford.adapter import _safe_float

        assert _safe_float(None) is None
        assert _safe_float("bad") is None

    # -- _door_open helper ---
    def test_door_open_helper(self):
        from providers.ford.adapter import _door_open

        assert _door_open(None) == 0
        assert _door_open("OPEN") == 1
        assert _door_open("AJAR") == 1
        assert _door_open("Closed") == 0

    # -- get_vehicles parsing ---
    @pytest.mark.asyncio
    async def test_get_vehicles(self):
        p = self._make_provider()
        p._client.get_vehicles.return_value = [
            {"vin": "FORD123", "nickName": "My Ford", "modelName": "F-150", "modelYear": 2024}
        ]
        vehicles = await p.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "FORD123"
        assert vehicles[0].name == "My Ford"

    # -- get_vehicles error wrapping ---
    @pytest.mark.asyncio
    async def test_get_vehicles_error(self):
        p = self._make_provider()
        p._client.get_vehicles.side_effect = RuntimeError("net")
        with pytest.raises(VehicleApiError, match="Ford failed to fetch vehicles"):
            await p.get_vehicles()

    # -- get_vehicle_status flow ---
    @pytest.mark.asyncio
    async def test_get_vehicle_status(self):
        p = self._make_provider()
        p._client.get_vehicle_status.return_value = {"vehiclestatus": {}}
        result = await p.get_vehicle_status("VIN1")
        _assert_normalized(result)

    # -- get_vehicle_status error wrapping ---
    @pytest.mark.asyncio
    async def test_get_vehicle_status_error(self):
        p = self._make_provider()
        p._client.get_vehicle_status.side_effect = RuntimeError("fail")
        with pytest.raises(VehicleApiError, match="Ford failed to get status"):
            await p.get_vehicle_status("VIN1")

    # -- get_vehicle_status VehicleApiError passthrough ---
    @pytest.mark.asyncio
    async def test_get_vehicle_status_api_error_passthrough(self):
        p = self._make_provider()
        p._client.get_vehicle_status.side_effect = VehicleApiError("direct")
        with pytest.raises(VehicleApiError, match="direct"):
            await p.get_vehicle_status("VIN1")

    # -- command error wrapping ---
    @pytest.mark.asyncio
    async def test_lock_error(self):
        p = self._make_provider()
        p._client.lock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Ford lock failed"):
            await p.lock("VIN1")

    @pytest.mark.asyncio
    async def test_unlock_error(self):
        p = self._make_provider()
        p._client.unlock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Ford unlock failed"):
            await p.unlock("VIN1")

    @pytest.mark.asyncio
    async def test_start_climate_error(self):
        p = self._make_provider()
        p._client.start_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Ford start climate failed"):
            await p.start_climate("VIN1")

    @pytest.mark.asyncio
    async def test_stop_climate_error(self):
        p = self._make_provider()
        p._client.stop_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Ford stop climate failed"):
            await p.stop_climate("VIN1")

    @pytest.mark.asyncio
    async def test_start_charge_error(self):
        p = self._make_provider()
        p._client.start_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Ford start charge failed"):
            await p.start_charge("VIN1")

    @pytest.mark.asyncio
    async def test_stop_charge_error(self):
        p = self._make_provider()
        p._client.stop_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Ford stop charge failed"):
            await p.stop_charge("VIN1")

    @pytest.mark.asyncio
    async def test_set_charge_limits_error(self):
        p = self._make_provider()
        p._client.set_charge_limits.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Ford set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.request_refresh.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Ford refresh failed"):
            await p.refresh_vehicle_data("VIN1")

    @pytest.mark.asyncio
    async def test_check_action_status_error(self):
        p = self._make_provider()
        p._client.check_command_status.side_effect = RuntimeError("err")
        result = await p.check_action_status("VIN1")
        assert result is True  # defaults to True on error

    # -- properties & lifecycle ---
    def test_properties(self):
        p = self._make_provider()
        assert p.otp_destination is None
        assert p.provider_type == "ford"

    def test_submit_otp(self):
        p = self._make_provider()
        p.submit_otp("123456")  # no-op for Ford

    @pytest.mark.asyncio
    async def test_close(self):
        p = self._make_provider()
        await p.close()
        p._client.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_keepalive_loop(self):
        p = self._make_provider()
        p._client.refresh_auth = AsyncMock(return_value=True)
        call_count = 0
        original_sleep = asyncio.sleep

        async def mock_sleep(seconds):
            nonlocal call_count
            call_count += 1
            if call_count >= 2:
                raise asyncio.CancelledError()
            await original_sleep(0)

        with patch("asyncio.sleep", side_effect=mock_sleep):
            with pytest.raises(asyncio.CancelledError):
                await p._keepalive_loop()

    @pytest.mark.asyncio
    async def test_keepalive_loop_failure(self):
        p = self._make_provider()
        p._client.refresh_auth = AsyncMock(return_value=False)
        p._client.authenticate = AsyncMock(return_value=False)

        call_count = 0

        async def mock_sleep(seconds):
            nonlocal call_count
            call_count += 1
            if call_count >= 2:
                raise asyncio.CancelledError()

        with patch("asyncio.sleep", side_effect=mock_sleep):
            with pytest.raises(asyncio.CancelledError):
                await p._keepalive_loop()

    @pytest.mark.asyncio
    async def test_keepalive_loop_exception(self):
        p = self._make_provider()

        call_count = 0

        async def mock_sleep(seconds):
            nonlocal call_count
            call_count += 1
            if call_count >= 2:
                raise asyncio.CancelledError()

        with patch.object(p, "refresh_session", side_effect=RuntimeError("boom")):
            with patch("asyncio.sleep", side_effect=mock_sleep):
                with pytest.raises(asyncio.CancelledError):
                    await p._keepalive_loop()


# Source: tests/test_provider_adapters_extended.py
class TestFordProviderExtended:
    """Gap-fill tests for the Ford (FordPass) provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.ford.adapter.FordPassClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.ford.adapter import FordProvider

            p = FordProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    @pytest.mark.asyncio
    async def test_authenticate_generic_exception_returns_false(self, provider):
        provider._client.authenticate = AsyncMock(side_effect=Exception("network error"))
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
    async def test_refresh_session_failure_falls_back_to_auth(self, provider):
        provider._client.refresh_auth = AsyncMock(return_value=False)
        # Fall back to authenticate which also fails
        provider._client.authenticate = AsyncMock(side_effect=AuthError("bad creds"))
        result = await provider.refresh_session()
        assert result is False

    @pytest.mark.asyncio
    async def test_refresh_session_exception(self, provider):
        provider._client.refresh_auth = AsyncMock(side_effect=Exception("network error"))
        result = await provider.refresh_session()
        assert result is False
        assert provider.authenticated is False

    def test_get_auth_status(self, provider):
        status = provider.get_auth_status()
        assert "authenticated" in status
        assert "otp_pending" in status
        assert "otp_destination" in status
        assert "login_error" in status
        assert status["otp_pending"] is False

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider._login_error = "error"
        provider.invalidate()
        assert provider.authenticated is False
        assert provider.login_error is None


# ── Adapter: Commands ───────────────────────────────────────────


# Source: tests/test_adapter_commands.py
class TestFordProviderCommands:
    """Tests for FordProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.ford.adapter import FordProvider

        return _make_custom_provider(FordProvider)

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
        await provider.start_climate(VID, temp=75, defrost=True, steering_wheel_heat=1)
        provider._client.start_climate.assert_awaited_once_with(
            vin=VID,
            temp_f=75,
            defrost=True,
            heated_steering=True,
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
        provider._client.set_charge_limits.assert_awaited_once_with(VID, ac_limit=80, dc_limit=90)

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="Ford lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_lock_passes_through_vehicle_api_error(self, provider):
        provider._client.lock.side_effect = VehicleApiError("already raised")
        with pytest.raises(VehicleApiError, match="already raised"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)


# Source: tests/test_provider_adapters_extended.py
class TestFordAdapterCommands:
    """Tests for Ford adapter command methods and status parsing."""

    @pytest.fixture
    def adapter(self):
        with patch("providers.ford.adapter.FordPassClient") as MockClient:
            mock_client = AsyncMock()
            MockClient.return_value = mock_client

            from providers.ford.adapter import FordProvider

            a = FordProvider.__new__(FordProvider)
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
        with pytest.raises(VehicleApiError, match="Ford lock failed"):
            await adapter.lock("VIN1")

    async def test_unlock_success(self, adapter):
        adapter._client.unlock = AsyncMock()
        await adapter.unlock("VIN1")
        adapter._client.unlock.assert_called_once_with("VIN1")

    async def test_unlock_generic_error_wraps(self, adapter):
        adapter._client.unlock = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Ford unlock failed"):
            await adapter.unlock("VIN1")

    async def test_start_climate_success(self, adapter):
        adapter._client.start_climate = AsyncMock()
        await adapter.start_climate("VIN1", temp=72)
        adapter._client.start_climate.assert_called_once()

    async def test_start_climate_error_wraps(self, adapter):
        adapter._client.start_climate = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Ford start climate failed"):
            await adapter.start_climate("VIN1")

    async def test_stop_climate_success(self, adapter):
        adapter._client.stop_climate = AsyncMock()
        await adapter.stop_climate("VIN1")
        adapter._client.stop_climate.assert_called_once_with("VIN1")

    async def test_stop_climate_error_wraps(self, adapter):
        adapter._client.stop_climate = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Ford stop climate failed"):
            await adapter.stop_climate("VIN1")

    async def test_start_charge_success(self, adapter):
        adapter._client.start_charge = AsyncMock()
        await adapter.start_charge("VIN1")
        adapter._client.start_charge.assert_called_once_with("VIN1")

    async def test_start_charge_error_wraps(self, adapter):
        adapter._client.start_charge = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Ford start charge failed"):
            await adapter.start_charge("VIN1")

    async def test_stop_charge_success(self, adapter):
        adapter._client.stop_charge = AsyncMock()
        await adapter.stop_charge("VIN1")
        adapter._client.stop_charge.assert_called_once_with("VIN1")

    async def test_stop_charge_error_wraps(self, adapter):
        adapter._client.stop_charge = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Ford stop charge failed"):
            await adapter.stop_charge("VIN1")

    async def test_set_charge_limits_success(self, adapter):
        adapter._client.set_charge_limits = AsyncMock()
        await adapter.set_charge_limits("VIN1", ac=80, dc=90)
        adapter._client.set_charge_limits.assert_called_once_with("VIN1", ac_limit=80, dc_limit=90)

    async def test_set_charge_limits_error_wraps(self, adapter):
        adapter._client.set_charge_limits = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Ford set charge limits failed"):
            await adapter.set_charge_limits("VIN1", ac=80, dc=90)

    def test_parse_status_full(self):
        """_parse_status with Ford vehicle status data."""
        from providers.ford.adapter import FordProvider

        raw = {
            "vehiclestatus": {
                "battery": {
                    "batteryHealth": {"value": "75"},
                },
                "elVehDTE": {"value": "200"},
                "fuel": {"distanceToEmpty": "300", "fuelLevel": "50"},
                "chargingStatus": {"value": "ChargingAC"},
                "plugStatus": {"value": "Connected"},
                "lockStatus": {"value": "LOCKED"},
                "doorStatus": {
                    "driverDoor": {"value": "CLOSED"},
                    "passengerDoor": {"value": "CLOSED"},
                    "leftRearDoor": {"value": "CLOSED"},
                    "rightRearDoor": {"value": "CLOSED"},
                    "tailgate": {"value": "CLOSED"},
                    "hood": {"value": "CLOSED"},
                },
                "ignitionStatus": {"value": "Off"},
                "remoteStartStatus": {"value": 0},
                "gps": {"latitude": "37.5", "longitude": "-122.2"},
                "odometer": {"value": "25000"},
                "lastRefresh": "2026-02-20T12:00:00Z",
            }
        }
        status = FordProvider._parse_status(raw)
        _assert_normalized_status(status)
        assert status["battery_percent"] == 75
        assert status["is_charging"] is True
        assert status["is_plugged_in"] is True
        assert status["doors_locked"] is True

    def test_parse_status_empty(self):
        from providers.ford.adapter import FordProvider

        status = FordProvider._parse_status({})
        _assert_normalized_status(status)


# ── Adapter: Status Parsing ─────────────────────────────────────


# Source: tests/test_adapter_deep_final.py
class TestFordParseStatusDeep:
    def test_full(self):
        from providers.ford.adapter import FordProvider, _door_open, _safe_float, _safe_get

        raw = {
            "vehiclestatus": {
                "battery": {
                    "batteryHealth": {"value": "95"},
                    "batteryStatusActual": {"value": "12.5"},
                },
                "elVehDTE": {
                    "value": "200",
                    "chargeLevel": {"value": "90"},
                    "chargeTarget": {"value": "80"},
                },
                "chargingStatus": {"value": "ChargingAC"},
                "plugStatus": {"value": "Connected"},
                "fuel": {"distanceToEmpty": "150", "fuelLevel": "5"},
                "doorStatus": {
                    "driverDoor": {"value": "OPEN"},
                    "passengerDoor": {"value": "Closed"},
                    "leftRearDoor": {"value": "AJAR"},
                    "rightRearDoor": {"value": "Closed"},
                    "tailgate": {"value": "Closed"},
                    "hood": {"value": "Closed"},
                },
                "lockStatus": {"value": "LOCKED"},
                "ignitionStatus": {"value": "Run"},
                "remoteStartStatus": {"value": 1, "remoteStartTemperature": {"value": "72"}},
                "gps": {"latitude": "37.5", "longitude": "-122.3"},
                "odometer": {"value": "50000"},
                "tirePressure": {"FL": {"value": "Alert"}},
                "chargeEndTime": {"value": "60"},
                "lastRefresh": "2025-01-01T00:00:00Z",
            }
        }
        result = FordProvider._parse_status(raw)
        assert result["is_charging"] is True
        assert result["doors"]["front_left"] == 1
        assert result["tire_pressure_warning"] is True
        assert result["low_fuel_light"] is True

        # Helpers
        assert _safe_get({"a": {"b": 1}}, "a", "b") == 1
        assert _safe_get(42, "a") is None
        assert _safe_float("bad") is None
        assert _door_open("OPEN") == 1
        assert _door_open(None) == 0

    def test_vehicleStatus_alt_key(self):
        from providers.ford.adapter import FordProvider

        raw = {"vehicleStatus": {"fuel": {}}}
        result = FordProvider._parse_status(raw)
        assert "battery_percent" in result


# ── Adapter: Error Handling & Auth Guards ───────────────────────


# Source: tests/test_adapter_auth_guards.py
class TestFordVehicleApiErrorPassthrough:
    @pytest.fixture
    def provider(self):
        from providers.ford.adapter import FordProvider

        return _make(FordProvider)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_passthrough(self, provider):
        provider._client.request_refresh = AsyncMock(side_effect=VehicleApiError("refresh err"))
        with pytest.raises(VehicleApiError, match="refresh err"):
            await provider.refresh_vehicle_data(VID)

    @pytest.mark.asyncio
    async def test_unlock_passthrough(self, provider):
        provider._client.unlock = AsyncMock(side_effect=VehicleApiError("unlock err"))
        with pytest.raises(VehicleApiError, match="unlock err"):
            await provider.unlock(VID)

    @pytest.mark.asyncio
    async def test_start_climate_passthrough(self, provider):
        provider._client.start_climate = AsyncMock(side_effect=VehicleApiError("climate err"))
        with pytest.raises(VehicleApiError, match="climate err"):
            await provider.start_climate(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_passthrough(self, provider):
        provider._client.stop_climate = AsyncMock(side_effect=VehicleApiError("stop climate"))
        with pytest.raises(VehicleApiError, match="stop climate"):
            await provider.stop_climate(VID)

    @pytest.mark.asyncio
    async def test_start_charge_passthrough(self, provider):
        provider._client.start_charge = AsyncMock(side_effect=VehicleApiError("charge err"))
        with pytest.raises(VehicleApiError, match="charge err"):
            await provider.start_charge(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_passthrough(self, provider):
        provider._client.stop_charge = AsyncMock(side_effect=VehicleApiError("stop charge"))
        with pytest.raises(VehicleApiError, match="stop charge"):
            await provider.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_passthrough(self, provider):
        provider._client.set_charge_limits = AsyncMock(side_effect=VehicleApiError("limit err"))
        with pytest.raises(VehicleApiError, match="limit err"):
            await provider.set_charge_limits(VID, 80, 90)

    @pytest.mark.asyncio
    async def test_start_keepalive(self, provider):
        """Line 229: asyncio.create_task(self._keepalive_loop())."""
        with patch("asyncio.create_task") as mock_ct:
            await provider.start_keepalive()
            mock_ct.assert_called_once()
