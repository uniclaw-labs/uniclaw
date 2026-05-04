"""Tests for the Onstar provider adapter and client.

Source: providers.onstar.adapter, providers.onstar.client
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.helpers.aiohttp_mocks import (
    MockResponse,
    make_mock_session,
)
from tests.providers.conftest import (
    EXPECTED_DOOR_KEYS,
    EXPECTED_STATUS_KEYS,
)
from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.provider import VehicleInfo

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
class TestOnStarClient:
    """OnStar-specific tests including PIN headers."""

    @pytest.fixture
    def client(self):
        with patch("providers.onstar.client._build_ssl_context", return_value=MagicMock()):
            from providers.onstar.client import OnStarClient

            return OnStarClient("user", "pass", pin="1234")

    def test_pin_stored(self, client):
        assert client.pin == "1234"

    @pytest.mark.asyncio
    async def test_authenticate_success(self, client):
        session = make_mock_session(
            200, json_data={"access_token": "os-tok", "refresh_token": "os-ref", "expires_in": 3600}
        )
        client._session = session
        result = await client.authenticate()
        assert result is True
        assert client._access_token == "os-tok"

    @pytest.mark.asyncio
    async def test_authenticate_failure(self, client):
        session = make_mock_session(401, text="bad creds")
        client._session = session
        with pytest.raises(AuthError):
            await client.authenticate()


# Source: tests/test_custom_clients.py
class TestOnStarClientExtended:
    """Extended OnStar tests for refresh, helpers, commands."""

    @pytest.fixture
    def client(self):
        with patch("providers.onstar.client._build_ssl_context", return_value=MagicMock()):
            from providers.onstar.client import OnStarClient

            return OnStarClient("user", "pass", pin="1234")

    @pytest.mark.asyncio
    async def test_refresh_auth_success(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(
            200,
            json_data={"access_token": "new-tok", "refresh_token": "new-ref", "expires_in": 3600},
        )
        client._session = session
        result = await client.refresh_auth()
        assert result is True
        assert client._access_token == "new-tok"

    @pytest.mark.asyncio
    async def test_refresh_auth_no_token(self, client):
        client._refresh_token = None
        result = await client.refresh_auth()
        assert result is False

    @pytest.mark.asyncio
    async def test_refresh_auth_http_failure(self, client):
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
    async def test_ensure_auth_calls_authenticate(self, client):
        client._access_token = None
        client._refresh_token = None
        client.authenticate = AsyncMock(return_value=True)
        client.refresh_auth = AsyncMock(return_value=False)
        await client._ensure_auth()
        client.authenticate.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_ensure_auth_calls_refresh(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() - 10
        client._refresh_token = "ref"
        client.refresh_auth = AsyncMock(return_value=True)
        await client._ensure_auth()
        client.refresh_auth.assert_awaited_once()

    def test_command_headers_include_pin(self, client):
        headers = client._command_headers()
        assert headers["onstarpin"] == "1234"

    def test_command_headers_no_pin(self, client):
        client.pin = ""
        headers = client._command_headers()
        assert "onstarpin" not in headers

    @pytest.mark.asyncio
    async def test_get_helper(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"vehicles": [{"vin": "GM1"}]})
        client._session = session
        result = await client._get("account/vehicles")
        assert "vehicles" in result

    @pytest.mark.asyncio
    async def test_post_helper_with_pin(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandResponse": {"requestId": "r1"}})
        client._session = session
        result = await client._post(
            "account/vehicles/VIN1/requests", body={"lockDoorRequest": {}}, use_pin=True
        )
        assert "commandResponse" in result

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"vehicles": [{"vin": "GM1"}]})
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"status": "ok"})
        client._session = session
        result = await client.get_vehicle_status("VIN1")
        assert "status" in result

    @pytest.mark.asyncio
    async def test_get_diagnostics(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"diagnostics": {}})
        client._session = session
        result = await client.get_diagnostics("VIN1")
        assert isinstance(result, dict)

    @pytest.mark.asyncio
    async def test_lock(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandResponse": {"requestId": "r1"}})
        client._session = session
        await client.lock("VIN1")
        assert client.last_command_id == "r1"

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandResponse": {"requestId": "r2"}})
        client._session = session
        await client.unlock("VIN1")
        assert client.last_command_id == "r2"

    @pytest.mark.asyncio
    async def test_start_vehicle(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandResponse": {"requestId": "r3"}})
        client._session = session
        await client.start_vehicle("VIN1")
        assert client.last_command_id == "r3"

    @pytest.mark.asyncio
    async def test_cancel_start(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandResponse": {"requestId": "r4"}})
        client._session = session
        await client.cancel_start("VIN1")

    @pytest.mark.asyncio
    async def test_start_climate(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandResponse": {"requestId": "r5"}})
        client._session = session
        await client.start_climate("VIN1", temp_f=72, defrost=True)

    @pytest.mark.asyncio
    async def test_stop_climate(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandResponse": {"requestId": "r6"}})
        client._session = session
        await client.stop_climate("VIN1")

    @pytest.mark.asyncio
    async def test_start_charge(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandResponse": {"requestId": "r7"}})
        client._session = session
        await client.start_charge("VIN1")

    @pytest.mark.asyncio
    async def test_stop_charge(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandResponse": {"requestId": "r8"}})
        client._session = session
        await client.stop_charge("VIN1")

    @pytest.mark.asyncio
    async def test_set_charge_mode(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={})
        client._session = session
        await client.set_charge_mode("VIN1", charge_mode="IMMEDIATE")

    @pytest.mark.asyncio
    async def test_check_command_status_no_command(self, client):
        client.last_command_id = None
        result = await client.check_command_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_command_status_completed(self, client):
        client.last_command_id = "r1"
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandResponse": {"status": "SUCCESS"}})
        client._session = session
        result = await client.check_command_status("VIN1")
        assert result is True


# Source: tests/test_client_deep_2.py
class TestOnStarClient_ClientDeep2:
    def _make(self):
        from providers.onstar.client import OnStarClient

        c = _make_client(OnStarClient)
        c.username = "user"
        c.password = "pass"
        c.pin = "1234"
        c.vehicles = []
        c.last_command_id = None
        return c

    # Lines 34-35: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.onstar.client import _build_ssl_context

        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # Line 104: _handle_response non-JSON + status < 400 returns {}
    @pytest.mark.asyncio
    async def test_handle_response_non_json_success(self):
        c = self._make()
        resp = MockResponse(200, text="not json")
        result = await c._handle_response(resp)
        assert result == {}

    # Line 146: authenticate ClientError
    @pytest.mark.asyncio
    async def test_authenticate_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="GM OAuth connection error"):
            await c.authenticate()

    # Line 154: authenticate no access_token
    @pytest.mark.asyncio
    async def test_authenticate_no_token(self):
        c = self._make()
        session = make_mock_session(200, {"refresh_token": "rt"})
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="GM OAuth did not return"):
            await c.authenticate()

    # Lines 190-192: refresh_auth ClientError
    @pytest.mark.asyncio
    async def test_refresh_auth_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # Line 200: refresh_auth no access_token
    @pytest.mark.asyncio
    async def test_refresh_auth_no_access_token(self):
        c = self._make()
        session = make_mock_session(200, {"refresh_token": "rt"})
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # Line 247: get_vehicles dict vehicle
    @pytest.mark.asyncio
    async def test_get_vehicles_dict(self):
        c = self._make()
        c._get = AsyncMock(return_value={"vehicles": {"vin": "V1"}})
        result = await c.get_vehicles()
        assert result == [{"vin": "V1"}]

    # Lines 287-303: request_diagnostics
    @pytest.mark.asyncio
    async def test_request_diagnostics(self):
        c = self._make()
        c._post = AsyncMock(return_value={"diagnostics": "ok"})
        result = await c.request_diagnostics("VIN1")
        assert result == {"diagnostics": "ok"}

    # Lines 438-439: check_command_status error
    @pytest.mark.asyncio
    async def test_check_command_status_error(self):
        c = self._make()
        c.last_command_id = "cmd1"
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        assert await c.check_command_status("V1") is True


# ── Adapter: Lifecycle & Discovery ──────────────────────────────


# Source: tests/test_providers_adapters.py
class TestOnStarProvider:
    """Tests for the OnStar (Chevrolet/GM) provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.onstar.adapter.OnStarClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.onstar.adapter import OnStarProvider

            p = OnStarProvider(username="user", password="pass", pin="1234")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "onstar"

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
class TestOnStarAdapter:
    def _make_provider(self):
        from providers.onstar.adapter import OnStarProvider

        p = OnStarProvider.__new__(OnStarProvider)
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.onstar.adapter import OnStarProvider

        raw = {
            "diagnosticResponse": [
                {
                    "diagnosticElement": [
                        {"name": "EV BATTERY LEVEL", "value": "80", "unit": "%"},
                        {"name": "EV CHARGE STATE", "value": "CHARGING", "unit": ""},
                        {"name": "EV PLUG STATE", "value": "PLUGGED", "unit": ""},
                        {"name": "EV RANGE", "value": "150.0", "unit": "mi"},
                        {"name": "FUEL RANGE", "value": "200.0", "unit": "mi"},
                        {"name": "ODOMETER", "value": "30000", "unit": "mi"},
                        {"name": "TIRE PRESSURE LF", "value": "25", "unit": "psi"},
                        {"name": "TIRE PRESSURE RF", "value": "32", "unit": "psi"},
                        {"name": "TIRE PRESSURE LR", "value": "32", "unit": "psi"},
                        {"name": "TIRE PRESSURE RR", "value": "32", "unit": "psi"},
                        {"name": "FUEL LEVEL", "value": "5", "unit": "%"},
                        {"name": "OIL LIFE", "value": "70", "unit": "%"},
                        {
                            "name": "EV ESTIMATED CHARGE END",
                            "value": "2025-01-01T12:00:00",
                            "unit": "",
                        },
                    ]
                }
            ],
            "vehicleStatus": {
                "lockStatus": "LOCKED",
                "location": {"latitude": "37.77", "longitude": "-122.42"},
                "lastUpdatedDate": "2025-01-01T00:00:00Z",
            },
        }
        result = OnStarProvider._parse_status(raw)
        _assert_normalized(result)
        assert result["battery_percent"] == 80
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["doors_locked"] is True
        assert result["ev_range_miles"] == 150.0
        assert result["fuel_range_miles"] == 200.0
        assert result["total_range_miles"] == 350.0
        assert result["odometer"] == 30000.0
        assert result["tire_pressure_warning"] is True  # 25 < 28
        assert result["low_fuel_light"] is True  # 5 < 10

    def test_parse_status_diag_non_list_element(self):
        """Test the branch where diagnosticElement is not a list."""
        from providers.onstar.adapter import OnStarProvider

        raw = {
            "diagnosticResponse": [{"name": "FUEL RANGE", "value": "100"}],
            "vehicleStatus": {},
        }
        result = OnStarProvider._parse_status(raw)
        _assert_normalized(result)

    def test_parse_status_empty(self):
        from providers.onstar.adapter import OnStarProvider

        result = OnStarProvider._parse_status({})
        _assert_normalized(result)
        assert result["battery_percent"] is None
        assert result["is_charging"] is False
        assert result["doors_locked"] is None

    def test_parse_status_fuel_tank_info(self):
        """Test FUEL TANK INFO fallback when FUEL RANGE is None."""
        from providers.onstar.adapter import OnStarProvider

        raw = {
            "diagnostics": [
                {
                    "diagnosticElement": [
                        {"name": "FUEL TANK INFO", "value": "250.0", "unit": "mi"},
                    ]
                }
            ],
            "vehicleStatus": {},
        }
        result = OnStarProvider._parse_status(raw)
        # The FUEL TANK INFO key gets placed by name in diag dict
        _assert_normalized(result)

    def test_parse_status_ev_only_range(self):
        from providers.onstar.adapter import OnStarProvider

        raw = {
            "diagnosticResponse": [
                {
                    "diagnosticElement": [
                        {"name": "EV RANGE", "value": "100.0", "unit": "mi"},
                    ]
                }
            ],
            "vehicleStatus": {},
        }
        result = OnStarProvider._parse_status(raw)
        assert result["ev_range_miles"] == 100.0
        assert result["total_range_miles"] == 100.0

    def test_parse_status_fuel_only_range(self):
        from providers.onstar.adapter import OnStarProvider

        raw = {
            "diagnosticResponse": [
                {
                    "diagnosticElement": [
                        {"name": "FUEL RANGE", "value": "300.0", "unit": "mi"},
                    ]
                }
            ],
            "vehicleStatus": {},
        }
        result = OnStarProvider._parse_status(raw)
        assert result["fuel_range_miles"] == 300.0
        assert result["total_range_miles"] == 300.0

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        for method, msg in [
            ("lock", "OnStar lock failed"),
            ("unlock", "OnStar unlock failed"),
            ("start_charge", "OnStar start charge failed"),
            ("stop_charge", "OnStar stop charge failed"),
        ]:
            getattr(p._client, method).side_effect = RuntimeError("err")
            with pytest.raises(VehicleApiError, match=msg):
                await getattr(p, method)("VIN1")

    @pytest.mark.asyncio
    async def test_start_climate_error(self):
        p = self._make_provider()
        p._client.start_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="OnStar start climate failed"):
            await p.start_climate("VIN1")

    @pytest.mark.asyncio
    async def test_stop_climate_error(self):
        p = self._make_provider()
        p._client.stop_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="OnStar stop climate failed"):
            await p.stop_climate("VIN1")

    @pytest.mark.asyncio
    async def test_set_charge_limits_error(self):
        p = self._make_provider()
        p._client.set_charge_mode.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="OnStar set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.request_diagnostics.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="OnStar refresh failed"):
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
class TestOnStarProviderExtended:
    """Gap-fill tests for the OnStar (Chevrolet/GM) provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.onstar.adapter.OnStarClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.onstar.adapter import OnStarProvider

            p = OnStarProvider(username="user", password="pass", pin="1234")
            p._client = mock_client
            yield p

    @pytest.mark.asyncio
    async def test_authenticate_auth_error_returns_false(self, provider):
        provider._client.authenticate = AsyncMock(side_effect=AuthError("bad creds"))
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error == "bad creds"

    @pytest.mark.asyncio
    async def test_authenticate_generic_exception_returns_false(self, provider):
        provider._client.authenticate = AsyncMock(side_effect=Exception("network error"))
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error is not None

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {
                    "vin": "1G1YY22G965104321",
                    "nickname": "My Bolt",
                    "make": "Chevrolet",
                    "model": "Bolt",
                    "year": "2024",
                }
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "1G1YY22G965104321"
        assert vehicles[0].provider_type == "onstar"
        assert isinstance(vehicles[0], VehicleInfo)

    @pytest.mark.asyncio
    async def test_get_vehicles_exception_raises_vehicle_api_error(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(side_effect=Exception("API failure"))
        with pytest.raises(VehicleApiError, match="OnStar failed to fetch vehicles"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "vehicleStatus": {
                    "lockStatus": "LOCKED",
                    "location": {"latitude": 41.8, "longitude": -87.6},
                },
                "diagnosticResponse": [
                    {
                        "diagnosticElement": [
                            {"name": "EV BATTERY LEVEL", "value": "75", "unit": "%"},
                            {"name": "ODOMETER", "value": "25000", "unit": "mi"},
                            {"name": "EV RANGE", "value": "200", "unit": "mi"},
                        ]
                    }
                ],
            }
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 75
        assert status["doors_locked"] is True

    @pytest.mark.asyncio
    async def test_get_vehicle_status_exception(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(side_effect=Exception("API down"))
        with pytest.raises(VehicleApiError, match="OnStar failed to get status"):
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
        provider._client.refresh_auth = AsyncMock(side_effect=Exception("network error"))
        result = await provider.refresh_session()
        assert result is False
        assert provider.authenticated is False

    def test_get_auth_status(self, provider):
        status = provider.get_auth_status()
        assert status["authenticated"] is False
        assert status["otp_pending"] is False
        assert status["otp_destination"] is None
        assert status["login_error"] is None

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider._login_error = "old error"
        provider.invalidate()
        assert provider.authenticated is False
        assert provider.login_error is None


# ── Adapter: Commands ───────────────────────────────────────────


# Source: tests/test_adapter_commands.py
class TestOnStarProviderCommands:
    """Tests for OnStarProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.onstar.adapter import OnStarProvider

        return _make_custom_provider(OnStarProvider)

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
        await provider.start_climate(
            VID, temp=72, defrost=True, heating=True, steering_wheel_heat=1
        )
        provider._client.start_climate.assert_awaited_once_with(
            vin=VID,
            temp_f=72,
            defrost=True,
            heated_steering=True,
            heated_rear_window=True,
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
        provider._client.set_charge_mode.assert_awaited_once_with(VID, "IMMEDIATE")

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="OnStar lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {"diagnosticResponse": []}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)


# ── Adapter: Status Parsing ─────────────────────────────────────


# Source: tests/test_adapter_deep_final.py
class TestOnStarParseStatusDeep:
    def test_full(self):
        from providers.onstar.adapter import OnStarProvider

        raw = {
            "diagnosticResponse": [
                {
                    "diagnosticElement": [
                        {"name": "EV BATTERY LEVEL", "value": "80", "unit": "%"},
                        {"name": "EV CHARGE STATE", "value": "CHARGING"},
                        {"name": "EV PLUG STATE", "value": "PLUGGED"},
                        {"name": "EV RANGE", "value": "200"},
                        {"name": "FUEL RANGE", "value": "300"},
                        {"name": "ODOMETER", "value": "50000"},
                        {"name": "TIRE PRESSURE LF", "value": "25"},
                        {"name": "TIRE PRESSURE RF", "value": "32"},
                        {"name": "TIRE PRESSURE LR", "value": "32"},
                        {"name": "TIRE PRESSURE RR", "value": "32"},
                        {"name": "FUEL LEVEL", "value": "5"},
                        {"name": "OIL LIFE", "value": "80"},
                    ]
                },
            ],
            "vehicleStatus": {
                "lockStatus": "LOCKED",
                "location": {"latitude": "37.5", "longitude": "-122.3"},
                "lastUpdatedDate": "2025-01-01",
            },
        }
        result = OnStarProvider._parse_status(raw)
        assert result["battery_percent"] == 80
        assert result["is_charging"] is True
        assert result["tire_pressure_warning"] is True
        assert result["low_fuel_light"] is True

    def test_non_list_diag_element(self):
        from providers.onstar.adapter import OnStarProvider

        raw = {
            "diagnosticResponse": [
                {"name": "something", "value": "val"},
            ],
            "vehicleStatus": {},
        }
        result = OnStarProvider._parse_status(raw)
        assert "battery_percent" in result

    def test_fuel_tank_info_fallback(self):
        from providers.onstar.adapter import OnStarProvider

        raw = {"diagnostics": [], "vehicleStatus": {}}
        result = OnStarProvider._parse_status(raw)
        assert result["fuel_range_miles"] is None


# Source: tests/test_adapter_auth_guards.py
class TestOnStarStatusParseDiagFallback:
    """Lines 275-277: diagnosticElement is NOT a list (fallback branch)."""

    def test_diag_element_not_list(self):
        from providers.onstar.adapter import OnStarProvider

        raw = {
            "diagnosticResponse": [
                {
                    "diagnosticElement": "not_a_list",
                    "name": "SOME_KEY",
                    "value": "42",
                }
            ]
        }
        result = OnStarProvider._parse_status(raw)
        assert isinstance(result, dict)


# ── Adapter: Error Handling & Auth Guards ───────────────────────


# Source: tests/test_adapter_auth_guards.py
class TestOnStarVehicleApiErrorPassthrough:
    @pytest.fixture
    def provider(self):
        from providers.onstar.adapter import OnStarProvider

        return _make(OnStarProvider)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_passthrough(self, provider):
        provider._client.get_vehicle_status = AsyncMock(side_effect=VehicleApiError("status err"))
        with pytest.raises(VehicleApiError, match="status err"):
            await provider.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_passthrough(self, provider):
        provider._client.request_diagnostics = AsyncMock(side_effect=VehicleApiError("diag err"))
        with pytest.raises(VehicleApiError, match="diag err"):
            await provider.refresh_vehicle_data(VID)

    @pytest.mark.asyncio
    async def test_lock_passthrough(self, provider):
        provider._client.lock = AsyncMock(side_effect=VehicleApiError("lock"))
        with pytest.raises(VehicleApiError, match="lock"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_unlock_passthrough(self, provider):
        provider._client.unlock = AsyncMock(side_effect=VehicleApiError("unlock"))
        with pytest.raises(VehicleApiError, match="unlock"):
            await provider.unlock(VID)

    @pytest.mark.asyncio
    async def test_start_climate_passthrough(self, provider):
        provider._client.start_climate = AsyncMock(side_effect=VehicleApiError("clim"))
        with pytest.raises(VehicleApiError, match="clim"):
            await provider.start_climate(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_passthrough(self, provider):
        provider._client.stop_climate = AsyncMock(side_effect=VehicleApiError("stop clim"))
        with pytest.raises(VehicleApiError, match="stop clim"):
            await provider.stop_climate(VID)

    @pytest.mark.asyncio
    async def test_start_charge_passthrough(self, provider):
        provider._client.start_charge = AsyncMock(side_effect=VehicleApiError("charge"))
        with pytest.raises(VehicleApiError, match="charge"):
            await provider.start_charge(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_passthrough(self, provider):
        provider._client.stop_charge = AsyncMock(side_effect=VehicleApiError("stop charge"))
        with pytest.raises(VehicleApiError, match="stop charge"):
            await provider.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_passthrough(self, provider):
        provider._client.set_charge_mode = AsyncMock(side_effect=VehicleApiError("mode err"))
        with pytest.raises(VehicleApiError, match="mode err"):
            await provider.set_charge_limits(VID, 80, 90)

    @pytest.mark.asyncio
    async def test_start_keepalive(self, provider):
        with patch("asyncio.create_task") as mock_ct:
            await provider.start_keepalive()
            mock_ct.assert_called_once()


# Source: tests/test_adapter_auth_guards.py
class TestOnStarSafeFloatError:
    """Lines 380-381: _safe_float returns None for non-numeric."""

    def test_safe_float_bad_value(self):
        from providers.onstar.adapter import _safe_float

        assert _safe_float("not_a_number") is None
        assert _safe_float(None) is None
