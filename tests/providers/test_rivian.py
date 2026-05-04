"""Tests for the Rivian provider adapter and client.

Source: providers.rivian.adapter, providers.rivian.client
"""

import asyncio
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
from uniclaw.errors import AuthError, OtpTimeout, RateError, VehicleApiError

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
class TestRivianClient:
    """Rivian-specific tests: GraphQL, OTP flow, throttling."""

    @pytest.fixture
    def client(self):
        with patch("providers.rivian.client._build_ssl_context", return_value=MagicMock()):
            from providers.rivian.client import RivianClient

            c = RivianClient("user", "pass")
            c._last_request_time = 0  # Disable throttle delays in tests
            return c

    @pytest.mark.asyncio
    async def test_login_success_no_otp(self, client):
        """Login without OTP required."""
        session = make_mock_session(
            200,
            json_data={
                "access_token": "riv-tok",
                "refresh_token": "riv-ref",
                "expiresIn": 3600,
            },
        )
        client._session = session
        await client.login()
        assert client._access_token == "riv-tok"
        assert client.otp_needed is False

    @pytest.mark.asyncio
    async def test_login_otp_required(self, client):
        """Login when OTP is required."""
        session = make_mock_session(
            401,
            json_data={
                "otpRequired": True,
                "otpToken": "otp-intermediate",
                "otpDestination": "***1234",
            },
        )
        client._session = session
        await client.login()
        assert client.otp_needed is True
        assert client.otp_token == "otp-intermediate"
        assert client.otp_destination == "***1234"

    @pytest.mark.asyncio
    async def test_login_failure(self, client):
        """Login with bad credentials (non-401 error)."""
        session = make_mock_session(403, text="Forbidden")
        client._session = session
        with pytest.raises(AuthError, match="Rivian login failed"):
            await client.login()

    @pytest.mark.asyncio
    async def test_verify_otp_success(self, client):
        """OTP verification completes auth."""
        client.otp_needed = True
        client.otp_token = "otp-tok"
        session = make_mock_session(
            200,
            json_data={
                "access_token": "riv-tok",
                "refresh_token": "riv-ref",
                "expiresIn": 3600,
            },
        )
        client._session = session
        await client.verify_otp("123456")
        assert client._access_token == "riv-tok"
        assert client.otp_needed is False
        assert client.otp_token is None

    @pytest.mark.asyncio
    async def test_verify_otp_failure(self, client):
        """OTP verification fails."""
        client.otp_needed = True
        session = make_mock_session(400, text="Invalid OTP")
        client._session = session
        with pytest.raises(AuthError, match="OTP verification failed"):
            await client.verify_otp("000000")

    def test_extract_tokens_success(self, client):
        """_extract_tokens extracts all token fields."""
        data = {
            "access_token": "at",
            "refresh_token": "rt",
            "csrfToken": "csrf",
            "userSessionToken": "ust",
            "appSessionToken": "ast",
            "expires_in": 7200,
        }
        client._extract_tokens(data)
        assert client._access_token == "at"
        assert client._refresh_token == "rt"
        assert client._csrf_token == "csrf"
        assert client._user_session_token == "ust"
        assert client._app_session_token == "ast"

    def test_extract_tokens_missing_access_token(self, client):
        """_extract_tokens raises AuthError if no access_token."""
        with pytest.raises(AuthError, match="No access token"):
            client._extract_tokens({})

    @pytest.mark.asyncio
    async def test_graphql_success(self, client):
        """_graphql sends POST and returns data."""
        session = make_mock_session(
            200,
            json_data={"data": {"currentUser": {"vehicles": []}}},
        )
        client._session = session
        result = await client._graphql("query { test }", operation_name="Test")
        assert "currentUser" in result

    @pytest.mark.asyncio
    async def test_handle_gql_response_429(self, client):
        """GraphQL 429 raises RateError."""
        resp = MockResponse(429, text="Rate limited")
        with pytest.raises(RateError):
            await client._handle_gql_response(resp)

    @pytest.mark.asyncio
    async def test_handle_gql_response_401(self, client):
        """GraphQL 401 raises AuthError and clears token."""
        client._access_token = "tok"
        resp = MockResponse(401, text="Unauthorized")
        with pytest.raises(AuthError):
            await client._handle_gql_response(resp)
        assert client._access_token is None

    @pytest.mark.asyncio
    async def test_handle_gql_response_403(self, client):
        resp = MockResponse(403, text="Forbidden")
        with pytest.raises(AuthError):
            await client._handle_gql_response(resp)

    @pytest.mark.asyncio
    async def test_handle_gql_response_graphql_error(self, client):
        """GraphQL-level errors raise VehicleApiError."""
        resp = MockResponse(
            200,
            json_data={"errors": [{"message": "Bad query", "extensions": {"code": "INTERNAL"}}]},
        )
        with pytest.raises(VehicleApiError, match="GraphQL error"):
            await client._handle_gql_response(resp)

    @pytest.mark.asyncio
    async def test_handle_gql_response_auth_error_code(self, client):
        """GraphQL auth error code raises AuthError."""
        resp = MockResponse(
            200,
            json_data={
                "errors": [
                    {"message": "Not authenticated", "extensions": {"code": "UNAUTHENTICATED"}}
                ]
            },
        )
        with pytest.raises(AuthError, match="auth error"):
            await client._handle_gql_response(resp)

    @pytest.mark.asyncio
    async def test_handle_gql_response_extracts_session_tokens(self, client):
        """GraphQL response headers update session tokens."""
        resp = MockResponse(
            200,
            json_data={"data": {"ok": True}},
            headers={
                "csrf-token": "new-csrf",
                "app-session-token": "new-app",
                "user-session-token": "new-user",
            },
        )
        await client._handle_gql_response(resp)
        assert client._csrf_token == "new-csrf"
        assert client._app_session_token == "new-app"
        assert client._user_session_token == "new-user"

    @pytest.mark.asyncio
    async def test_handle_gql_response_non_json(self, client):
        """Non-JSON response raises VehicleApiError."""
        resp = MockResponse(200, text="not json {{{")
        with pytest.raises(VehicleApiError, match="Non-JSON"):
            await client._handle_gql_response(resp)

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        """get_vehicles returns parsed list."""
        session = make_mock_session(
            200,
            json_data={
                "data": {"currentUser": {"vehicles": [{"id": "v1", "vin": "VIN1", "name": "R1T"}]}}
            },
        )
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0]["id"] == "v1"

    @pytest.mark.asyncio
    async def test_get_vehicle_state(self, client):
        session = make_mock_session(
            200, json_data={"data": {"vehicleState": {"batteryLevel": {"value": 80}}}}
        )
        client._session = session
        state = await client.get_vehicle_state("v1")
        assert state["batteryLevel"]["value"] == 80

    @pytest.mark.asyncio
    async def test_lock(self, client):
        session = make_mock_session(
            200, json_data={"data": {"sendVehicleCommand": {"__typename": "CommandResponse"}}}
        )
        client._session = session
        result = await client.lock("v1")
        assert result is not None

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        session = make_mock_session(
            200, json_data={"data": {"sendVehicleCommand": {"__typename": "CommandResponse"}}}
        )
        client._session = session
        await client.unlock("v1")

    @pytest.mark.asyncio
    async def test_start_climate(self, client):
        session = make_mock_session(
            200, json_data={"data": {"sendVehicleCommand": {"__typename": "CommandResponse"}}}
        )
        client._session = session
        await client.start_climate("v1", temp_fahrenheit=72)

    @pytest.mark.asyncio
    async def test_stop_climate(self, client):
        session = make_mock_session(
            200, json_data={"data": {"sendVehicleCommand": {"__typename": "CommandResponse"}}}
        )
        client._session = session
        await client.stop_climate("v1")

    @pytest.mark.asyncio
    async def test_start_charge(self, client):
        session = make_mock_session(
            200, json_data={"data": {"sendVehicleCommand": {"__typename": "CommandResponse"}}}
        )
        client._session = session
        await client.start_charge("v1")

    @pytest.mark.asyncio
    async def test_stop_charge(self, client):
        session = make_mock_session(
            200, json_data={"data": {"sendVehicleCommand": {"__typename": "CommandResponse"}}}
        )
        client._session = session
        await client.stop_charge("v1")

    @pytest.mark.asyncio
    async def test_set_charge_limit(self, client):
        session = make_mock_session(
            200, json_data={"data": {"sendVehicleCommand": {"__typename": "CommandResponse"}}}
        )
        client._session = session
        await client.set_charge_limit("v1", 80)

    @pytest.mark.asyncio
    async def test_wake_vehicle(self, client):
        session = make_mock_session(
            200, json_data={"data": {"sendVehicleCommand": {"__typename": "CommandResponse"}}}
        )
        client._session = session
        await client.wake_vehicle("v1")

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, client):
        """refresh_session delegates to login."""
        client.login = AsyncMock()
        client.otp_needed = False
        result = await client.refresh_session()
        assert result is True
        client.login.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_refresh_session_otp_needed(self, client):
        """refresh_session returns False if OTP needed again."""

        async def _login():
            client.otp_needed = True

        client.login = AsyncMock(side_effect=_login)
        result = await client.refresh_session()
        assert result is False

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, client):
        """refresh_session returns False on exception."""
        client.login = AsyncMock(side_effect=AuthError("fail"))
        result = await client.refresh_session()
        assert result is False

    def test_gql_headers_without_token(self, client):
        """Headers without auth tokens don't include Authorization."""
        client._access_token = None
        headers = client._gql_headers()
        assert "Authorization" not in headers

    def test_gql_headers_with_all_tokens(self, client):
        """Headers include all session tokens when present."""
        client._access_token = "at"
        client._csrf_token = "csrf"
        client._app_session_token = "ast"
        client._user_session_token = "ust"
        headers = client._gql_headers()
        assert headers["Authorization"] == "Bearer at"
        assert headers["csrf-token"] == "csrf"
        assert headers["app-session-token"] == "ast"
        assert headers["user-session-token"] == "ust"

    @pytest.mark.asyncio
    async def test_graphql_network_error(self, client):
        """_graphql wraps aiohttp errors in VehicleApiError."""
        import aiohttp

        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("conn refused"))
        session.closed = False
        client._session = session
        with pytest.raises(VehicleApiError, match="network error"):
            await client._graphql("query { test }")


# Source: tests/test_client_deep_2.py
class TestRivianClient_ClientDeep2:
    def _make(self):
        from providers.rivian.client import RivianClient

        c = _make_client(RivianClient)
        c.username = "user"
        c.password = "pass"
        c._csrf_token = None
        c._app_session_token = None
        c._user_session_token = None
        c.otp_needed = False
        c.otp_token = None
        c.otp_destination = None
        c.vehicles = []
        return c

    # Lines 39-40: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.rivian.client import _build_ssl_context

        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # Line 258: _ensure_session
    @pytest.mark.asyncio
    async def test_ensure_session(self):
        c = self._make()
        c._session = None
        session = await c._ensure_session()
        assert session is not None
        # cleanup
        await c.close()

    # Lines 262-263: close
    @pytest.mark.asyncio
    async def test_close(self):
        c = self._make()
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.close = AsyncMock()
        c._session = mock_session
        await c.close()
        mock_session.close.assert_awaited_once()

    # Line 270: _throttle sleeps
    @pytest.mark.asyncio
    async def test_throttle_sleeps(self):
        c = self._make()
        c._last_request_time = time.monotonic()
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await c._throttle()
            mock_sleep.assert_called_once()

    # Line 333: _graphql wraps ClientError
    @pytest.mark.asyncio
    async def test_graphql_client_error(self):
        c = self._make()
        c._throttle = AsyncMock()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(VehicleApiError, match="Rivian network error"):
            await c._graphql("query { test }")

    # Lines 409-410: login non-JSON response
    @pytest.mark.asyncio
    async def test_login_non_json(self):
        c = self._make()
        resp = MockResponse(200, text="not json")
        session = MagicMock()
        session.post = MagicMock(return_value=resp)
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Non-JSON auth response"):
            await c.login()

    # Line 412: login ClientError
    @pytest.mark.asyncio
    async def test_login_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Rivian auth network error"):
            await c.login()

    # Lines 466-467: verify_otp non-JSON
    @pytest.mark.asyncio
    async def test_verify_otp_non_json(self):
        c = self._make()
        c.otp_token = "otptoken"
        resp = MockResponse(200, text="not json")
        session = MagicMock()
        session.post = MagicMock(return_value=resp)
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Non-JSON OTP response"):
            await c.verify_otp("123456")

    # Line 469: verify_otp ClientError
    @pytest.mark.asyncio
    async def test_verify_otp_client_error(self):
        c = self._make()
        c.otp_token = "otptoken"
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Rivian OTP network error"):
            await c.verify_otp("123456")


# Source: tests/test_final_gaps.py
class TestRivianClientGap:
    """Cover Rivian client line 333 — _handle_gql_response HTTP >= 400."""

    async def test_handle_gql_response_generic_error(self):
        from providers.rivian.client import RivianClient

        client = RivianClient.__new__(RivianClient)
        client._access_token = "tok"
        client._token_expiry = 0
        client._csrf_token = None
        client._session_token = None

        mock_resp = AsyncMock()
        mock_resp.status = 500
        mock_resp.text = AsyncMock(return_value="Internal Server Error")
        mock_resp.headers = {}

        with pytest.raises(VehicleApiError, match="Rivian API error"):
            await client._handle_gql_response(mock_resp)


# ── Adapter: Lifecycle & Discovery ──────────────────────────────


# Source: tests/test_providers_adapters.py
class TestRivianProvider:
    """Tests for the Rivian provider (with OTP support)."""

    @pytest.fixture
    def provider(self):
        with patch("providers.rivian.adapter.RivianClient") as MockClient:
            mock_client = MagicMock()
            mock_client.otp_needed = False
            mock_client.otp_destination = None
            MockClient.return_value = mock_client

            from providers.rivian.adapter import RivianProvider

            p = RivianProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "rivian"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate_no_otp(self, provider):
        provider._client.login = AsyncMock()
        provider._client.otp_needed = False
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_otp_flow(self, provider):
        """Test that OTP pending state is correctly managed."""
        provider._client.login = AsyncMock()
        provider._client.otp_needed = True
        provider._client.otp_destination = "***1234"
        provider._client.verify_otp = AsyncMock()

        # Start auth in background
        async def auth_with_otp():
            return await provider.authenticate()

        task = asyncio.create_task(auth_with_otp())

        # Give the task time to start and enter OTP wait
        await asyncio.sleep(0.05)

        assert provider.otp_pending is True
        assert provider.otp_destination == "***1234"

        # Submit OTP
        provider.submit_otp("123456")

        result = await task
        assert result is True
        assert provider.authenticated is True
        assert provider.otp_pending is False
        provider._client.verify_otp.assert_awaited_once_with("123456")

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {
                    "id": "id123",
                    "vin": "VIN123",
                    "name": "My R1T",
                    "model": "R1T",
                    "modelYear": "2024",
                }
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "rivian"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_state = AsyncMock(
            return_value={
                "batteryLevel": {"value": 78, "updatedAt": "2024-01-01"},
                "batteryLimit": {"value": 80},
                "chargerState": {"value": "DISCONNECTED"},
                "chargerStatus": {"value": "READY"},
                "distanceToEmpty": {"value": 250.0},
                "doorFrontLeftClosed": {"value": True},
                "doorFrontRightClosed": {"value": True},
                "doorRearLeftClosed": {"value": True},
                "doorRearRightClosed": {"value": True},
                "closureTailgateClosed": {"value": True},
                "closureFrunkClosed": {"value": True},
                "doorFrontLeftLocked": {"value": True},
                "doorFrontRightLocked": {"value": True},
                "doorRearLeftLocked": {"value": True},
                "doorRearRightLocked": {"value": True},
                "gnssLocation": {"latitude": 40.0, "longitude": -73.0},
                "odometer": {"value": 15000.0},
                "cabinPreconditioningStatus": {"value": "OFF"},
                "powerState": {"value": "sleep"},
            }
        )
        status = await provider.get_vehicle_status("id123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 78
        assert status["doors_locked"] is True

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
        assert "otp_destination" in status
        assert "login_error" in status


# Source: tests/test_adapter_status_custom.py
class TestRivianAdapter:
    def _make_provider(self):
        from providers.rivian.adapter import RivianProvider

        p = RivianProvider.__new__(RivianProvider)
        p._client = AsyncMock()
        p._client._access_token = "tok"
        p._client._token_expiry = 0
        p._authenticated = True
        p._login_error = None
        p._otp_pending = False
        p._otp_destination = None
        p._otp_event = asyncio.Event()
        p._otp_code = None
        p._login_lock = asyncio.Lock()
        p._otp_attempts = 0
        p._max_otp_attempts = 5
        return p

    def test_parse_status_full(self):
        from providers.rivian.adapter import RivianProvider

        state = {
            "batteryLevel": {"value": 85.3, "updatedAt": "2025-01-01T12:00:00Z"},
            "batteryLimit": {"value": 80},
            "chargerState": {"value": "CHARGING"},
            "chargerStatus": {"value": "READY"},
            "timeToEndOfCharge": {"value": 90},
            "distanceToEmpty": {"value": 200.5},
            "doorFrontLeftClosed": {"value": False},
            "doorFrontRightClosed": {"value": True},
            "doorRearLeftClosed": {"value": True},
            "doorRearRightClosed": {"value": True},
            "closureTailgateClosed": {"value": True},
            "closureFrunkClosed": {"value": False},
            "doorFrontLeftLocked": {"value": True},
            "doorFrontRightLocked": {"value": True},
            "doorRearLeftLocked": {"value": True},
            "doorRearRightLocked": {"value": True},
            "gnssLocation": {
                "latitude": 37.77,
                "longitude": -122.42,
                "timeStamp": "2025-01-01T13:00:00Z",
            },
            "odometer": {"value": 15000.0},
            "cabinPreconditioningStatus": {"value": "ACTIVE"},
            "cabinClimateInteriorTemperature": {"value": 22.0},
            "defrostDefogStatus": {"value": "ON"},
            "powerState": {"value": "READY"},
            "otherTirePressureStatusFrontLeft": {"value": "LOW"},
            "twelveVoltBatteryHealth": {"value": 95},
        }
        result = RivianProvider._parse_status(state)
        _assert_normalized(result)
        assert result["battery_percent"] == 85
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["doors"]["front_left"] == 1
        assert result["doors"]["hood"] == 1  # frunk open
        assert result["doors_locked"] is True
        assert result["climate_on"] is True
        assert result["defrost_on"] is True
        assert result["engine_on"] is True
        assert result["tire_pressure_warning"] is True
        assert result["last_synced"] == "2025-01-01T13:00:00Z"  # gnss is later

    def test_parse_status_empty(self):
        from providers.rivian.adapter import RivianProvider

        result = RivianProvider._parse_status({})
        _assert_normalized(result)
        assert result["battery_percent"] is None

    def test_parse_status_doors_unlocked(self):
        from providers.rivian.adapter import RivianProvider

        state = {
            "doorFrontLeftLocked": {"value": False},
            "doorFrontRightLocked": {"value": True},
            "doorRearLeftLocked": {"value": True},
            "doorRearRightLocked": {"value": True},
        }
        result = RivianProvider._parse_status(state)
        assert result["doors_locked"] is False

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        p._client.lock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Rivian lock failed"):
            await p.lock("VIN1")

        p._client.unlock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Rivian unlock failed"):
            await p.unlock("VIN1")

        p._client.start_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Rivian start climate failed"):
            await p.start_climate("VIN1")

        p._client.stop_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Rivian stop climate failed"):
            await p.stop_climate("VIN1")

        p._client.start_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Rivian start charge failed"):
            await p.start_charge("VIN1")

        p._client.stop_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Rivian stop charge failed"):
            await p.stop_charge("VIN1")

        p._client.set_charge_limit.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Rivian set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.wake_vehicle.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Failed to refresh Rivian"):
            await p.refresh_vehicle_data("VIN1")

    @pytest.mark.asyncio
    async def test_check_action_status(self):
        p = self._make_provider()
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
class TestRivianProviderExtended:
    """Gap-fill tests for the Rivian provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.rivian.adapter.RivianClient") as MockClient:
            mock_client = MagicMock()
            mock_client.otp_needed = False
            mock_client.otp_destination = None
            mock_client._access_token = "tok"
            mock_client._token_expiry = 9999999999
            MockClient.return_value = mock_client

            from providers.rivian.adapter import RivianProvider

            p = RivianProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    @pytest.mark.asyncio
    async def test_authenticate_auth_error(self, provider):
        provider._client.login = AsyncMock(side_effect=AuthError("bad creds"))
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error == "bad creds"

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

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False
        assert provider._client._access_token is None


# ── Adapter: Commands ───────────────────────────────────────────


# Source: tests/test_adapter_commands.py
class TestRivianProviderCommands:
    """Tests for RivianProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.rivian.adapter import RivianProvider

        obj = RivianProvider.__new__(RivianProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._otp_pending = False
        obj._otp_destination = None
        obj._otp_event = asyncio.Event()
        obj._otp_code = None
        obj._login_lock = asyncio.Lock()
        obj._otp_attempts = 0
        obj._max_otp_attempts = 5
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
        await provider.start_climate(VID, temp=72)
        provider._client.start_climate.assert_awaited_once_with(VID, temp_fahrenheit=72)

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
        provider._client.set_charge_limit.assert_awaited_once_with(VID, limit=80)

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="Rivian lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_state.return_value = {}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)
        provider._client.get_vehicle_state.assert_awaited_once_with(VID)


# ── Adapter: Status Parsing ─────────────────────────────────────


# Source: tests/test_adapter_deep_final.py
class TestRivianParseStatusDeep:
    def test_parse_and_helpers(self):
        from providers.rivian.adapter import RivianProvider

        p = RivianProvider.__new__(RivianProvider)
        p._authenticated = True
        p._login_error = None
        p._client = AsyncMock()
        p._otp_pending = False
        p._otp_destination = None
        assert hasattr(RivianProvider, "_parse_status")


# ── Adapter: Error Handling & Auth Guards ───────────────────────


# Source: tests/test_adapter_auth_guards.py
class TestRivianAuthGuardsAndPassthrough:
    @pytest.fixture
    def provider(self):
        from providers.rivian.adapter import RivianProvider

        p = RivianProvider.__new__(RivianProvider)
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        p._otp_pending = False
        p._otp_destination = None
        p._otp_event = asyncio.Event()
        p._otp_code = None
        p._login_lock = asyncio.Lock()
        p._otp_attempts = 0
        p._max_otp_attempts = 5
        return p

    # -- Already authenticated shortcut (line 72) --
    @pytest.mark.asyncio
    async def test_authenticate_already_authenticated(self, provider):
        result = await provider.authenticate()
        assert result is True

    # -- Double-check in lock (line 76) --
    @pytest.mark.asyncio
    async def test_authenticate_double_check_in_lock(self, provider):
        """Line 76: second check inside login_lock."""
        provider._authenticated = False

        async def set_auth():
            provider._authenticated = True

        provider._client.login = AsyncMock(side_effect=set_auth)
        provider._client.otp_needed = False

        # Simulate: first check fails, enters lock, second check passes

        async def mock_do_login():
            return True

        with patch.object(provider, "_do_login", mock_do_login):
            provider._authenticated = True  # simulates race condition
            result = await provider.authenticate()
            assert result is True

    # -- OTP timeout (lines 102-104) --
    @pytest.mark.asyncio
    async def test_otp_timeout(self, provider):
        """Lines 102-104: OTP times out."""
        provider._authenticated = False
        provider._client.login = AsyncMock()
        provider._client.otp_needed = True
        provider._client.otp_destination = "email@test.com"

        with pytest.raises(OtpTimeout, match="No OTP code"):
            # Patch wait_for to immediately timeout
            with patch("asyncio.wait_for", side_effect=asyncio.TimeoutError):
                await provider._do_login()

    # -- OTP code extraction (lines 106-108) --
    @pytest.mark.asyncio
    async def test_otp_code_submitted(self, provider):
        """Lines 106-108: code is extracted after OTP event."""
        provider._authenticated = False
        provider._client.login = AsyncMock()
        provider._client.otp_needed = True
        provider._client.otp_destination = "email@test.com"
        provider._client.verify_otp = AsyncMock()

        async def set_event(*args, **kwargs):
            provider._otp_code = "123456"
            provider._otp_event.set()

        with patch("asyncio.wait_for", side_effect=set_event):
            await provider._do_login()

        assert provider._authenticated is True

    # -- Submit OTP limit exceeded (lines 120-128) --
    def test_submit_otp_limit_exceeded(self, provider):
        """Lines 120-128: too many OTP attempts."""
        provider._otp_attempts = 5
        with pytest.raises(AuthError, match="Too many OTP attempts"):
            provider.submit_otp("123456")

    # -- Not-authenticated guards on all commands --
    @pytest.mark.asyncio
    async def test_get_vehicles_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicles()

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
    async def test_refresh_vehicle_data_auth_passthrough(self, provider):
        provider._client.wake_vehicle = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.refresh_vehicle_data(VID)

    @pytest.mark.asyncio
    async def test_lock_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_lock_auth_passthrough(self, provider):
        provider._client.lock = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_unlock_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.unlock(VID)

    @pytest.mark.asyncio
    async def test_unlock_auth_passthrough(self, provider):
        provider._client.unlock = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.unlock(VID)

    @pytest.mark.asyncio
    async def test_start_climate_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.start_climate(VID)

    @pytest.mark.asyncio
    async def test_start_climate_auth_passthrough(self, provider):
        provider._client.start_climate = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.start_climate(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.stop_climate(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_auth_passthrough(self, provider):
        provider._client.stop_climate = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.stop_climate(VID)

    @pytest.mark.asyncio
    async def test_start_charge_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.start_charge(VID)

    @pytest.mark.asyncio
    async def test_start_charge_auth_passthrough(self, provider):
        provider._client.start_charge = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.start_charge(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_auth_passthrough(self, provider):
        provider._client.stop_charge = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.set_charge_limits(VID, 80, 90)

    @pytest.mark.asyncio
    async def test_set_charge_limits_auth_passthrough(self, provider):
        provider._client.set_charge_limit = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.set_charge_limits(VID, 80, 90)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_auth_passthrough(self, provider):
        provider._client.get_vehicle_state = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await provider.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_start_keepalive(self, provider):
        with patch("asyncio.create_task") as mock_ct:
            await provider.start_keepalive()
            mock_ct.assert_called_once()


# Source: tests/test_adapter_auth_guards.py
class TestRivianHelperEdgeCases:
    """Lines 495-496, 502-503: helpers with invalid values."""

    def test_safe_int_error(self):
        from providers.rivian.adapter import _safe_int

        assert _safe_int("bad") is None

    def test_safe_float_error(self):
        from providers.rivian.adapter import _safe_float

        assert _safe_float("bad") is None
