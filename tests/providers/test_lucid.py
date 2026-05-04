"""Tests for the Lucid provider adapter and client.

Source: providers.lucid.adapter, providers.lucid.client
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
class TestLucidClient:
    """Lucid-specific tests: auth, refresh, commands, vehicle state."""

    @pytest.fixture
    def client(self):
        with patch("providers.lucid.client._build_ssl_context", return_value=MagicMock()):
            from providers.lucid.client import LucidClient

            return LucidClient("user", "pass")

    @pytest.mark.asyncio
    async def test_authenticate_success(self, client):
        session = make_mock_session(
            200,
            json_data={
                "session": {
                    "access_token": "luc-tok",
                    "refresh_token": "luc-ref",
                    "user_id": "uid",
                    "expires_in": 3600,
                }
            },
        )
        client._session = session
        result = await client.authenticate()
        assert result is True
        assert client._access_token == "luc-tok"

    @pytest.mark.asyncio
    async def test_authenticate_failure(self, client):
        session = make_mock_session(401, text="Unauthorized")
        client._session = session
        with pytest.raises(AuthError):
            await client.authenticate()

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(
            200, json_data={"session": {"access_token": "new-tok", "expires_in": 3600}}
        )
        client._session = session
        result = await client.refresh_session()
        assert result is True

    @pytest.mark.asyncio
    async def test_refresh_session_no_token(self, client):
        client._refresh_token = None
        result = await client.refresh_session()
        assert result is False

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(401, text="bad")
        client._session = session
        result = await client.refresh_session()
        assert result is False

    def test_extract_tokens_nested_session(self, client):
        client._extract_tokens(
            {
                "session": {
                    "access_token": "at",
                    "refresh_token": "rt",
                    "user_id": "uid",
                    "expires_in": 3600,
                }
            }
        )
        assert client._access_token == "at"

    def test_extract_tokens_flat(self, client):
        client._extract_tokens({"access_token": "at", "refresh_token": "rt", "expires_in": 3600})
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
        session = make_mock_session(200, json_data={"vehicles": [{"vin": "LUC1"}]})
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_get_vehicle_state(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"batteryLevel": 90, "range": 350})
        client._session = session
        result = await client.get_vehicle_state("VID1")
        assert result["batteryLevel"] == 90

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"status": "waking"})
        client._session = session
        result = await client.refresh_vehicle_data("VID1")
        assert result["status"] == "waking"

    @pytest.mark.asyncio
    async def test_lock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"request_id": "r1"})
        client._session = session
        await client.lock("VID1")
        assert client.last_action_id == "r1"

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"request_id": "r2"})
        client._session = session
        await client.unlock("VID1")

    @pytest.mark.asyncio
    async def test_start_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"request_id": "r3"})
        client._session = session
        await client.start_climate("VID1", temp_f=72)

    @pytest.mark.asyncio
    async def test_stop_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"request_id": "r4"})
        client._session = session
        await client.stop_climate("VID1")

    @pytest.mark.asyncio
    async def test_start_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"request_id": "r5"})
        client._session = session
        await client.start_charge("VID1")

    @pytest.mark.asyncio
    async def test_stop_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"request_id": "r6"})
        client._session = session
        await client.stop_charge("VID1")

    @pytest.mark.asyncio
    async def test_set_charge_limits(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={})
        client._session = session
        await client.set_charge_limits("VID1", ac_limit=80, dc_limit=90)

    @pytest.mark.asyncio
    async def test_check_action_status_no_pending(self, client):
        client.last_action_id = None
        result = await client.check_action_status("VID1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_action_status_completed(self, client):
        client.last_action_id = "r1"
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"status": "completed"})
        client._session = session
        result = await client.check_action_status("VID1")
        assert result is True

    @pytest.mark.asyncio
    async def test_handle_response_204(self, client):
        resp = MockResponse(204, text="")
        result = await client._handle_response(resp)
        assert result == {}


# Source: tests/test_client_deep_2.py
class TestLucidClient_ClientDeep2:
    def _make(self):
        from providers.lucid.client import LucidClient

        c = _make_client(LucidClient)
        c.username = "user"
        c.password = "pass"
        c._user_id = None
        c.vehicles = []
        c.last_action_id = None
        return c

    # Lines 30-31: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.lucid.client import _build_ssl_context

        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # Lines 125-127: _handle_response non-JSON
    @pytest.mark.asyncio
    async def test_handle_response_non_json(self):
        c = self._make()
        resp = MockResponse(200, text="not json")
        with pytest.raises(VehicleApiError, match="Non-JSON"):
            await c._handle_response(resp)

    # Lines 147-148: authenticate general exception
    @pytest.mark.asyncio
    async def test_authenticate_general_exception(self):
        c = self._make()
        c._post = AsyncMock(side_effect=RuntimeError("boom"))
        with pytest.raises(AuthError, match="Lucid authentication failed"):
            await c.authenticate()

    # Lines 186-188: _ensure_token refresh succeeds
    @pytest.mark.asyncio
    async def test_ensure_token_refresh_succeeds(self):
        c = self._make()
        c._token_expiry = 0
        c.refresh_session = AsyncMock(return_value=True)
        await c._ensure_token()
        c.refresh_session.assert_awaited_once()

    # Line 200: get_vehicles dict
    @pytest.mark.asyncio
    async def test_get_vehicles_dict(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"vehicles": {"vin": "V1"}})
        result = await c.get_vehicles()
        assert result == [{"vin": "V1"}]

    # Lines 208-210: get_vehicle_status
    @pytest.mark.asyncio
    async def test_get_vehicle_status(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"status": "ok"})
        result = await c.get_vehicle_status("V1")
        assert result == {"status": "ok"}

    # Line 256: start_climate with defrost
    @pytest.mark.asyncio
    async def test_start_climate_defrost(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._post = AsyncMock(return_value={"request_id": "r1"})
        result = await c.start_climate("V1", defrost=True)
        assert result == {"request_id": "r1"}

    # Lines 310-311: check_action_status error
    @pytest.mark.asyncio
    async def test_check_action_status_error(self):
        c = self._make()
        c.last_action_id = "a1"
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        assert await c.check_action_status("V1") is True


# ── Adapter: Lifecycle & Discovery ──────────────────────────────


# Source: tests/test_providers_adapters.py
class TestLucidProvider:
    """Tests for the Lucid Motors provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.lucid.adapter.LucidClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.lucid.adapter import LucidProvider

            p = LucidProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "lucid"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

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
class TestLucidAdapter:
    def _make_provider(self):
        from providers.lucid.adapter import LucidProvider

        p = LucidProvider.__new__(LucidProvider)
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.lucid.adapter import LucidProvider

        status = {
            "battery": {"percent": 85, "range_miles": 300},
            "charging": {
                "state": "charging",
                "plug_state": "connected",
                "minutes_remaining": 90,
                "charge_limit": 80,
                "dc_charge_limit": 90,
            },
            "doors": {
                "locked": True,
                "front_left_open": True,
                "front_right_open": False,
                "rear_left_open": False,
                "rear_right_open": False,
                "trunk_open": False,
                "frunk_open": True,
            },
            "climate": {
                "is_on": True,
                "target_temp_celsius": 22,
                "defrost": True,
            },
            "location": {"latitude": 37.77, "longitude": -122.42},
            "odometer_miles": 10000,
            "power_state": "drive",
            "battery_12v_percent": 95,
            "tire_pressure_warning": True,
            "last_updated": "2025-01-01T00:00:00Z",
            "battery_preconditioning": True,
        }
        result = LucidProvider._parse_status(status, {})
        _assert_normalized(result)
        assert result["battery_percent"] == 85
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["doors_locked"] is True
        assert result["doors"]["front_left"] == 1
        assert result["doors"]["hood"] == 1  # frunk
        assert result["climate_on"] is True
        assert result["defrost_on"] is True
        assert result["engine_on"] is True
        assert result["battery_preconditioning"] is True

    def test_parse_status_empty(self):
        from providers.lucid.adapter import LucidProvider

        result = LucidProvider._parse_status({}, {})
        _assert_normalized(result)

    def test_parse_status_battery_from_state(self):
        from providers.lucid.adapter import LucidProvider

        state = {
            "battery_state": {"soc": 70, "range": 200},
            "charge_state": {"status": "active", "plug": "plugged_in"},
        }
        result = LucidProvider._parse_status({}, state)
        assert result["battery_percent"] == 70
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True

    def test_parse_status_battery_level_fallback(self):
        """Test fallback to merged.get('battery_level') when battery is not a dict."""
        from providers.lucid.adapter import LucidProvider

        # Set battery to a non-dict value so the else branch triggers
        result = LucidProvider._parse_status({"battery": "invalid", "battery_level": 60}, {})
        assert result["battery_percent"] == 60

    def test_bool_to_int(self):
        from providers.lucid.adapter import _bool_to_int

        assert _bool_to_int(None) == 0
        assert _bool_to_int(True) == 1
        assert _bool_to_int(False) == 0
        assert _bool_to_int("open") == 1
        assert _bool_to_int("closed") == 0
        assert _bool_to_int(1) == 1

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        p._client.lock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Lucid lock failed"):
            await p.lock("VIN1")

        p._client.unlock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Lucid unlock failed"):
            await p.unlock("VIN1")

        p._client.start_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Lucid start climate failed"):
            await p.start_climate("VIN1")

        p._client.stop_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Lucid stop climate failed"):
            await p.stop_climate("VIN1")

        p._client.start_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Lucid start charge failed"):
            await p.start_charge("VIN1")

        p._client.stop_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Lucid stop charge failed"):
            await p.stop_charge("VIN1")

        p._client.set_charge_limits.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Lucid set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.refresh_vehicle_data.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Lucid failed to refresh"):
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
class TestLucidProviderExtended:
    """Gap-fill tests for the Lucid Motors provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.lucid.adapter.LucidClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.lucid.adapter import LucidProvider

            p = LucidProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    @pytest.mark.asyncio
    async def test_authenticate_auth_error_re_raised(self, provider):
        provider._client.authenticate = AsyncMock(side_effect=AuthError("bad creds"))
        with pytest.raises(AuthError, match="bad creds"):
            await provider._do_authenticate()

    @pytest.mark.asyncio
    async def test_authenticate_generic_exception_wrapped(self, provider):
        provider._client.authenticate = AsyncMock(side_effect=Exception("network error"))
        with pytest.raises(AuthError, match="Lucid authentication failed"):
            await provider._do_authenticate()

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {
                    "vehicle_id": "VID123",
                    "nickname": "My Lucid Air",
                    "model": "Air",
                    "model_year": "2024",
                }
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "VID123"
        assert vehicles[0].provider_type == "lucid"

    @pytest.mark.asyncio
    async def test_get_vehicles_not_authenticated(self, provider):
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicles_exception(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(side_effect=Exception("API failure"))
        with pytest.raises(VehicleApiError, match="Lucid failed to fetch vehicles"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "battery": {"percent": 90, "range_miles": 400},
                "charging": {"state": "idle", "plug_state": "disconnected"},
                "doors": {"locked": True},
                "location": {"latitude": 37.4, "longitude": -122.1},
                "odometer_miles": 5000,
                "last_updated": "2024-01-01",
            }
        )
        provider._client.get_vehicle_state = AsyncMock(return_value={})
        status = await provider.get_vehicle_status("VID123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 90

    @pytest.mark.asyncio
    async def test_get_vehicle_status_not_authenticated(self, provider):
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicle_status("VID123")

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
        provider._client.refresh_session = AsyncMock(side_effect=Exception("error"))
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
class TestLucidProviderCommands:
    """Tests for LucidProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.lucid.adapter import LucidProvider

        return _make_custom_provider(LucidProvider)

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
            vehicle_id=VID,
            temp_f=72,
            defrost=True,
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
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="Lucid lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {}
        provider._client.get_vehicle_state.return_value = {}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)


# ── Adapter: Status Parsing ─────────────────────────────────────


# Source: tests/test_adapter_deep_final.py
class TestLucidParseStatusDeep:
    def test_parse_and_helpers(self):
        from providers.lucid.adapter import LucidProvider

        _make_custom(LucidProvider)
        assert hasattr(LucidProvider, "_parse_status")


# ── Adapter: Error Handling & Auth Guards ───────────────────────


# Source: tests/test_adapter_auth_guards.py
class TestLucidAuthGuardsAndPassthrough:
    @pytest.fixture
    def provider(self):
        from providers.lucid.adapter import LucidProvider

        return _make(LucidProvider)

    # Lines 141-142: inner try for vehicle state
    @pytest.mark.asyncio
    async def test_get_vehicle_status_state_fails(self, provider):
        provider._client.get_vehicle_status = AsyncMock(return_value={})
        provider._client.get_vehicle_state = AsyncMock(side_effect=RuntimeError("no state"))
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)

    # Line 145: (AuthError, VehicleApiError) passthrough
    @pytest.mark.asyncio
    async def test_get_vehicle_status_auth_passthrough(self, provider):
        provider._client.get_vehicle_status = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_vapi_passthrough(self, provider):
        provider._client.get_vehicle_status = AsyncMock(side_effect=VehicleApiError("api err"))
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
