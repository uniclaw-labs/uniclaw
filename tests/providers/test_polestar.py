"""Tests for the Polestar provider adapter and client.

Source: providers.polestar.adapter, providers.polestar.client
"""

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


import json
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


# Source: tests/test_adapter_auth_guards.py
class TestPolestarClientGaps:
    """Lines 158 and 236 of polestar/client.py:
    - GraphQL error with UNAUTHENTICATED code -> AuthError (line ~158 area)
    - ROPC authenticate fallback (line 236 area)
    """

    @pytest.mark.asyncio
    async def test_handle_response_graphql_auth_error(self):
        """GraphQL error with UNAUTHENTICATED code raises AuthError."""
        from providers.polestar.client import PolestarClient

        client = PolestarClient.__new__(PolestarClient)
        client._ssl = False

        # Create a mock response that returns GraphQL auth error
        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.text = AsyncMock(
            return_value=json.dumps(
                {
                    "errors": [
                        {
                            "message": "Unauthorized",
                            "extensions": {"code": "UNAUTHENTICATED"},
                        }
                    ]
                }
            )
        )
        mock_resp.headers = {}

        with pytest.raises(AuthError, match="Polestar GraphQL auth error"):
            await client._handle_response(mock_resp)

    @pytest.mark.asyncio
    async def test_handle_response_graphql_generic_error(self):
        """GraphQL error without auth code raises VehicleApiError."""
        from providers.polestar.client import PolestarClient

        client = PolestarClient.__new__(PolestarClient)
        client._ssl = False

        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.text = AsyncMock(
            return_value=json.dumps({"errors": [{"message": "Something broke", "extensions": {}}]})
        )
        mock_resp.headers = {}

        with pytest.raises(VehicleApiError, match="Polestar GraphQL error"):
            await client._handle_response(mock_resp)


# Source: tests/test_custom_clients.py
class TestPolestarClient:
    """Polestar-specific tests: OAuth2 auth flow, GraphQL, commands."""

    @pytest.fixture
    def client(self):
        with patch("providers.polestar.client._build_ssl_context", return_value=MagicMock()):
            from providers.polestar.client import PolestarClient

            return PolestarClient("user", "pass")

    # ── Auth: ROPC fallback ────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_ropc_authenticate_success(self, client):
        """ROPC fallback auth returns True and stores tokens."""
        session = make_mock_session(
            200, json_data={"access_token": "ps-tok", "refresh_token": "ps-ref", "expires_in": 3600}
        )
        client._session = session
        result = await client._ropc_authenticate()
        assert result is True
        assert client._access_token == "ps-tok"

    @pytest.mark.asyncio
    async def test_ropc_authenticate_failure(self, client):
        """ROPC auth failure raises AuthError."""
        session = make_mock_session(401, text="Unauthorized")
        client._session = session
        with pytest.raises(AuthError, match="Polestar ROPC auth failed"):
            await client._ropc_authenticate()

    # ── Auth: code exchange ────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_exchange_code_success(self, client):
        """Code exchange stores tokens."""
        session = make_mock_session(
            200,
            json_data={"access_token": "code-tok", "refresh_token": "code-ref", "expires_in": 1800},
        )
        client._session = session
        result = await client._exchange_code("AUTH_CODE_123")
        assert result is True
        assert client._access_token == "code-tok"

    @pytest.mark.asyncio
    async def test_exchange_code_failure(self, client):
        """Code exchange HTTP error raises AuthError."""
        session = make_mock_session(400, text="bad code")
        client._session = session
        with pytest.raises(AuthError, match="code exchange failed"):
            await client._exchange_code("BAD_CODE")

    # ── Auth: authenticate redirect flow ──────────────────────────

    @pytest.mark.asyncio
    async def test_authenticate_redirect_with_code(self, client):
        """Authenticate follows redirect containing auth code."""
        redirect_resp = MockResponse(
            302,
            text="",
            headers={"Location": "https://www.polestar.com/sign-in-callback?code=MY_CODE"},
        )
        exchange_resp = MockResponse(
            200, json_data={"access_token": "redir-tok", "expires_in": 3600}
        )
        session = make_multi_response_session([redirect_resp, exchange_resp])
        client._session = session
        result = await client.authenticate()
        assert result is True
        assert client._access_token == "redir-tok"

    @pytest.mark.asyncio
    async def test_authenticate_redirect_no_code_raises(self, client):
        """Authenticate raises when redirect has no code."""
        redirect_resp = MockResponse(
            302, text="", headers={"Location": "https://example.com/no-code"}
        )
        session = make_multi_response_session([redirect_resp])
        client._session = session
        with pytest.raises(AuthError, match="redirect without code"):
            await client.authenticate()

    # ── store_tokens ──────────────────────────────────────────────

    def test_store_tokens_no_access_token_raises(self, client):
        """_store_tokens raises AuthError when no access_token."""
        with pytest.raises(AuthError, match="did not return an access token"):
            client._store_tokens({"refresh_token": "rt"})

    def test_store_tokens_success(self, client):
        """_store_tokens stores all token fields."""
        client._store_tokens({"access_token": "at", "refresh_token": "rt", "expires_in": 7200})
        assert client._access_token == "at"
        assert client._refresh_token == "rt"

    # ── Refresh auth ──────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_refresh_auth_success(self, client):
        """Refresh returns True and updates tokens."""
        client._refresh_token = "old-ref"
        session = make_mock_session(
            200,
            json_data={"access_token": "new-tok", "refresh_token": "new-ref", "expires_in": 3600},
        )
        client._session = session
        result = await client.refresh_auth()
        assert result is True
        assert client._access_token == "new-tok"

    @pytest.mark.asyncio
    async def test_refresh_auth_no_refresh_token(self, client):
        """Refresh returns False when no refresh token."""
        client._refresh_token = None
        result = await client.refresh_auth()
        assert result is False

    @pytest.mark.asyncio
    async def test_refresh_auth_http_failure(self, client):
        """Refresh returns False on HTTP error."""
        client._refresh_token = "ref"
        session = make_mock_session(401, text="bad")
        client._session = session
        result = await client.refresh_auth()
        assert result is False

    # ── is_token_valid ────────────────────────────────────────────

    def test_is_token_valid(self, client):
        assert client.is_token_valid is False
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        assert client.is_token_valid is True
        client._token_expiry = time.time() - 10
        assert client.is_token_valid is False

    # ── _ensure_auth ──────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_ensure_auth_calls_authenticate(self, client):
        """_ensure_auth calls authenticate when refresh fails."""
        client._access_token = None
        client._refresh_token = None
        client.authenticate = AsyncMock(return_value=True)
        client.refresh_auth = AsyncMock(return_value=False)
        await client._ensure_auth()
        client.authenticate.assert_awaited_once()

    # ── GraphQL ───────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_graphql_returns_data(self, client):
        """_graphql sends POST and extracts data key."""
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"data": {"getConsumerCarsV2": [{"vin": "V1"}]}})
        client._session = session
        result = await client._graphql("query getCars { ... }")
        assert "getConsumerCarsV2" in result

    @pytest.mark.asyncio
    async def test_graphql_error_raises(self, client):
        """_graphql propagates GraphQL errors."""
        client._ensure_auth = AsyncMock()
        session = make_mock_session(
            200,
            json_data={"errors": [{"message": "Bad query", "extensions": {"code": "INTERNAL"}}]},
        )
        client._session = session
        with pytest.raises(VehicleApiError, match="GraphQL error"):
            await client._graphql("query bad { }")

    @pytest.mark.asyncio
    async def test_graphql_auth_error_code(self, client):
        """GraphQL UNAUTHENTICATED error raises AuthError."""
        client._ensure_auth = AsyncMock()
        session = make_mock_session(
            200,
            json_data={
                "errors": [{"message": "Not auth", "extensions": {"code": "UNAUTHENTICATED"}}]
            },
        )
        client._session = session
        with pytest.raises(AuthError, match="auth error"):
            await client._graphql("query { }")

    # ── Vehicles / Status ─────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        """get_vehicles parses GraphQL response."""
        client._ensure_auth = AsyncMock()
        session = make_mock_session(
            200, json_data={"data": {"getConsumerCarsV2": [{"vin": "PS1", "modelYear": 2024}]}}
        )
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0]["vin"] == "PS1"

    @pytest.mark.asyncio
    async def test_get_battery_data(self, client):
        """get_battery_data parses response."""
        client._ensure_auth = AsyncMock()
        session = make_mock_session(
            200, json_data={"data": {"getBatteryData": {"batteryChargeLevelPercentage": 80}}}
        )
        client._session = session
        result = await client.get_battery_data("VIN1")
        assert result["batteryChargeLevelPercentage"] == 80

    @pytest.mark.asyncio
    async def test_get_odometer_data(self, client):
        """get_odometer_data parses response."""
        client._ensure_auth = AsyncMock()
        session = make_mock_session(
            200, json_data={"data": {"getOdometerData": {"odometerMeters": 50000}}}
        )
        client._session = session
        result = await client.get_odometer_data("VIN1")
        assert result["odometerMeters"] == 50000

    @pytest.mark.asyncio
    async def test_get_vehicle_status_combined(self, client):
        """get_vehicle_status returns combined battery + odometer."""
        client._ensure_auth = AsyncMock()
        session = make_multi_response_session(
            [
                MockResponse(200, json_data={"data": {"getBatteryData": {"soc": 90}}}),
                MockResponse(200, json_data={"data": {"getOdometerData": {"km": 100}}}),
            ]
        )
        client._session = session
        result = await client.get_vehicle_status("VIN1")
        assert "battery" in result
        assert "odometer" in result

    # ── Commands ──────────────────────────────────────────────────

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
        assert client.last_command_id == "cmd-2"

    @pytest.mark.asyncio
    async def test_start_climatization(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-3"})
        client._session = session
        await client.start_climatization("VIN1")
        assert client.last_command_id == "cmd-3"

    @pytest.mark.asyncio
    async def test_stop_climatization(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-4"})
        client._session = session
        await client.stop_climatization("VIN1")

    @pytest.mark.asyncio
    async def test_start_charging(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-5"})
        client._session = session
        await client.start_charging("VIN1")

    @pytest.mark.asyncio
    async def test_stop_charging(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"commandId": "cmd-6"})
        client._session = session
        await client.stop_charging("VIN1")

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

    @pytest.mark.asyncio
    async def test_handle_response_403_raises_auth_error(self, client):
        resp = MockResponse(403, text="Forbidden")
        with pytest.raises(AuthError, match="forbidden"):
            await client._handle_response(resp)


# Source: tests/test_client_deep_2.py
class TestPolestarClient_ClientDeep2:
    def _make(self):
        from providers.polestar.client import PolestarClient

        c = _make_client(PolestarClient)
        c.username = "user"
        c.password = "pass"
        c.vehicles = []
        c.last_command_id = None
        return c

    # Lines 32-33: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.polestar.client import _build_ssl_context

        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # Line 158: _handle_response non-JSON + status >= 400
    @pytest.mark.asyncio
    async def test_handle_response_non_json_error(self):
        c = self._make()
        resp = MockResponse(500, text="Server Error")
        with pytest.raises(VehicleApiError, match="Polestar API error"):
            await c._handle_response(resp)

    # Lines 225-233: authenticate status 200 with code in text
    @pytest.mark.asyncio
    async def test_authenticate_code_in_body(self):
        c = self._make()
        # Step 1: initial login returns 200 with code in body
        resp_login = MockResponse(200, text="found code=TESTCODE12345&state=xyz")
        # Step 2: code exchange returns tokens
        resp_exchange = MockResponse(
            200,
            json_data={
                "access_token": "atok",
                "refresh_token": "rtok",
                "expires_in": 3600,
            },
        )
        session = make_multi_response_session([resp_login, resp_exchange])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.authenticate()
        assert result is True

    # Line 236: authenticate falls back to ROPC
    @pytest.mark.asyncio
    async def test_authenticate_ropc_fallback(self):
        c = self._make()
        # Login returns 200 without code -> falls back to ROPC
        resp_login = MockResponse(200, text="no code here")
        resp_ropc = MockResponse(
            200,
            json_data={
                "access_token": "atok",
                "refresh_token": "rtok",
                "expires_in": 3600,
            },
        )
        session = make_multi_response_session([resp_login, resp_ropc])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.authenticate()
        assert result is True

    # Line 267: _ropc_authenticate ClientError
    @pytest.mark.asyncio
    async def test_ropc_authenticate_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Polestar ROPC connection error"):
            await c._ropc_authenticate()

    # Line 300: _exchange_code ClientError
    @pytest.mark.asyncio
    async def test_exchange_code_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Polestar code exchange connection error"):
            await c._exchange_code("code123")

    # Lines 346-348: refresh_auth ClientError
    @pytest.mark.asyncio
    async def test_refresh_auth_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # Line 356: refresh_auth no access_token
    @pytest.mark.asyncio
    async def test_refresh_auth_no_access_token(self):
        c = self._make()
        session = make_mock_session(200, {"refresh_token": "rt"})
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # Line 402: get_vehicles dict conversion
    @pytest.mark.asyncio
    async def test_get_vehicles_dict(self):
        c = self._make()
        c._graphql = AsyncMock(return_value={"getConsumerCarsV2": {"vin": "V1"}})
        result = await c.get_vehicles()
        assert result == [{"vin": "V1"}]

    # Lines 429-430: get_vehicle_status battery error
    @pytest.mark.asyncio
    async def test_get_vehicle_status_battery_error(self):
        c = self._make()
        c.get_battery_data = AsyncMock(side_effect=VehicleApiError("fail"))
        c.get_odometer_data = AsyncMock(return_value={"odo": 100})
        result = await c.get_vehicle_status("V1")
        assert result["battery"] == {}
        assert result["odometer"] == {"odo": 100}

    # Lines 434-435: get_vehicle_status odometer error
    @pytest.mark.asyncio
    async def test_get_vehicle_status_odometer_error(self):
        c = self._make()
        c.get_battery_data = AsyncMock(return_value={"bat": 80})
        c.get_odometer_data = AsyncMock(side_effect=VehicleApiError("fail"))
        result = await c.get_vehicle_status("V1")
        assert result["battery"] == {"bat": 80}
        assert result["odometer"] == {}

    # Lines 521-522: check_command_status error
    @pytest.mark.asyncio
    async def test_check_command_status_error(self):
        c = self._make()
        c.last_command_id = "cmd1"
        c._ensure_auth = AsyncMock()
        session = make_mock_session(500, text="error")
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        # Mock to raise VehicleApiError
        c._ensure_auth = AsyncMock()
        mock_session = MagicMock()
        resp = MockResponse(500, text="error")
        mock_session.get = MagicMock(return_value=resp)
        c._session = mock_session
        c._ensure_session = AsyncMock(return_value=mock_session)
        # The _handle_response will raise VehicleApiError for status >= 400
        result = await c.check_command_status("V1")
        assert result is True


# ── Adapter: Lifecycle & Discovery ──────────────────────────────


# Source: tests/test_providers_adapters.py
class TestPolestarProvider:
    """Tests for the Polestar provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.polestar.adapter.PolestarClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.polestar.adapter import PolestarProvider

            p = PolestarProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "polestar"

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
                {
                    "vin": "VIN123",
                    "content": {"model": {"name": "Polestar 2"}},
                    "modelYear": "2024",
                }
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "polestar"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "battery": {
                    "batteryChargeLevelPercentage": 85,
                    "chargingStatus": "IDLE",
                    "chargerConnectionStatus": "DISCONNECTED",
                },
                "odometer": {"odometerMeters": 20000},
            }
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 85

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        provider._client.start_climatization = AsyncMock()
        provider._client.stop_climatization = AsyncMock()
        provider._client.start_charging = AsyncMock()
        provider._client.stop_charging = AsyncMock()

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
class TestPolestarAdapter:
    def _make_provider(self):
        from providers.polestar.adapter import PolestarProvider

        p = PolestarProvider.__new__(PolestarProvider)
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.polestar.adapter import PolestarProvider

        raw = {
            "battery": {
                "batteryChargeLevelPercentage": 80,
                "chargingStatus": "CHARGING",
                "chargerConnectionStatus": "CONNECTED",
                "estimatedDistanceToEmptyMiles": 200.0,
                "estimatedChargingTimeToFullMinutes": 120,
                "eventUpdatedTimestamp": {"iso": "2025-01-01T00:00:00Z"},
            },
            "odometer": {"odometerMeters": 50000000},
        }
        result = PolestarProvider._parse_status(raw)
        _assert_normalized(result)
        assert result["battery_percent"] == 80
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["ev_range_miles"] == 200.0
        assert result["charge_remaining_minutes"] == 120
        assert result["last_synced"] == "2025-01-01T00:00:00Z"

    def test_parse_status_km_range(self):
        from providers.polestar.adapter import PolestarProvider

        raw = {
            "battery": {"estimatedDistanceToEmptyKm": 300},
        }
        result = PolestarProvider._parse_status(raw)
        assert result["ev_range_miles"] is not None
        assert result["ev_range_miles"] == round(300 * 0.621371, 1)

    def test_parse_status_timestamp_string(self):
        from providers.polestar.adapter import PolestarProvider

        raw = {
            "battery": {"eventUpdatedTimestamp": "2025-06-01"},
        }
        result = PolestarProvider._parse_status(raw)
        assert result["last_synced"] == "2025-06-01"

    def test_parse_status_empty(self):
        from providers.polestar.adapter import PolestarProvider

        result = PolestarProvider._parse_status({})
        _assert_normalized(result)
        assert result["battery_percent"] is None

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        for method, client_method, msg in [
            ("lock", "lock", "Polestar lock failed"),
            ("unlock", "unlock", "Polestar unlock failed"),
            ("start_charge", "start_charging", "Polestar start charge failed"),
            ("stop_charge", "stop_charging", "Polestar stop charge failed"),
            ("start_climate", "start_climatization", "Polestar start climate failed"),
            ("stop_climate", "stop_climatization", "Polestar stop climate failed"),
        ]:
            getattr(p._client, client_method).side_effect = RuntimeError("err")
            with pytest.raises(VehicleApiError, match=msg):
                await getattr(p, method)("VIN1")

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.get_vehicle_status.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Polestar refresh failed"):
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
class TestPolestarProviderExtended:
    """Gap-fill tests for the Polestar provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.polestar.adapter.PolestarClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.polestar.adapter import PolestarProvider

            p = PolestarProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    @pytest.mark.asyncio
    async def test_authenticate_auth_error(self, provider):
        provider._client.authenticate = AsyncMock(side_effect=AuthError("bad creds"))
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error == "bad creds"

    @pytest.mark.asyncio
    async def test_authenticate_generic_exception(self, provider):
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
    async def test_refresh_session_falls_back_to_authenticate(self, provider):
        provider._client.refresh_auth = AsyncMock(return_value=False)
        provider._client.authenticate = AsyncMock()
        result = await provider.refresh_session()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, provider):
        provider._client.refresh_auth = AsyncMock(side_effect=Exception("error"))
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
class TestPolestarProviderCommands:
    """Tests for PolestarProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.polestar.adapter import PolestarProvider

        return _make_custom_provider(PolestarProvider)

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
    async def test_set_charge_limits_noop(self, provider):
        # Polestar set_charge_limits is a no-op (just logs)
        await provider.set_charge_limits(VID, ac=80, dc=90)
        # No client call expected

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="Polestar lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {"battery": {}, "odometer": {}}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)


# ── Adapter: Status Parsing ─────────────────────────────────────


# Source: tests/test_adapter_deep_final.py
class TestPolestarParseStatusDeep:
    def test_parse_and_helpers(self):
        from providers.polestar.adapter import PolestarProvider

        _make_custom(PolestarProvider)
        assert hasattr(PolestarProvider, "_parse_status")


# ── Adapter: Error Handling & Auth Guards ───────────────────────


# Source: tests/test_adapter_auth_guards.py
class TestPolestarVehicleApiErrorPassthrough:
    @pytest.fixture
    def provider(self):
        from providers.polestar.adapter import PolestarProvider

        return _make(PolestarProvider)

    @pytest.mark.asyncio
    async def test_get_vehicles_exception(self, provider):
        """Lines 105-106: get_vehicles wraps exceptions."""
        provider._client.get_vehicles = AsyncMock(side_effect=RuntimeError("net err"))
        with pytest.raises(VehicleApiError, match="Polestar failed to fetch"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status_passthrough(self, provider):
        provider._client.get_vehicle_status = AsyncMock(side_effect=VehicleApiError("status"))
        with pytest.raises(VehicleApiError, match="status"):
            await provider.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_passthrough(self, provider):
        provider._client.get_vehicle_status = AsyncMock(side_effect=VehicleApiError("refresh"))
        with pytest.raises(VehicleApiError, match="refresh"):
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
        provider._client.start_climatization = AsyncMock(side_effect=VehicleApiError("climate"))
        with pytest.raises(VehicleApiError, match="climate"):
            await provider.start_climate(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_passthrough(self, provider):
        provider._client.stop_climatization = AsyncMock(side_effect=VehicleApiError("stop"))
        with pytest.raises(VehicleApiError, match="stop"):
            await provider.stop_climate(VID)

    @pytest.mark.asyncio
    async def test_start_charge_passthrough(self, provider):
        provider._client.start_charging = AsyncMock(side_effect=VehicleApiError("charge"))
        with pytest.raises(VehicleApiError, match="charge"):
            await provider.start_charge(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_passthrough(self, provider):
        provider._client.stop_charging = AsyncMock(side_effect=VehicleApiError("stop charge"))
        with pytest.raises(VehicleApiError, match="stop charge"):
            await provider.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_start_keepalive(self, provider):
        with patch("asyncio.create_task") as mock_ct:
            await provider.start_keepalive()
            mock_ct.assert_called_once()


# Source: tests/test_adapter_auth_guards.py
class TestPolestarHelperEdgeCases:
    """Lines 331-332, 340-341: _safe_float, _safe_int exceptions."""

    def test_safe_float_invalid(self):
        from providers.polestar.adapter import _safe_float

        assert _safe_float("bad") is None

    def test_safe_int_invalid(self):
        from providers.polestar.adapter import _safe_int

        assert _safe_int("bad") is None
