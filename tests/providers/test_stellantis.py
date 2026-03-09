"""Tests for the Stellantis provider adapter and client.

Source: providers.stellantis.adapter, providers.stellantis.client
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
class TestStellantisClient:
    """Stellantis-specific tests: brand config, login, refresh, commands."""

    @pytest.fixture
    def client(self):
        with patch("providers.stellantis.client._build_ssl_context", return_value=MagicMock()):
            from providers.stellantis.client import StellantisClient
            c = StellantisClient("user", "pass", brand="peugeot")
            c._last_request_time = 0
            return c

    def test_brand_config_peugeot(self, client):
        assert "peugeot" in client.auth_url

    def test_invalid_brand_raises(self):
        with patch("providers.stellantis.client._build_ssl_context", return_value=MagicMock()):
            from providers.stellantis.client import StellantisClient
            with pytest.raises(ValueError, match="Unsupported Stellantis brand"):
                StellantisClient("u", "p", brand="tesla")

    @pytest.mark.asyncio
    async def test_login_success(self, client):
        session = make_mock_session(200, json_data={
            "access_token": "stel-tok", "refresh_token": "stel-ref", "expires_in": 3600
        })
        client._session = session
        result = await client.login()
        assert client._access_token == "stel-tok"

    @pytest.mark.asyncio
    async def test_login_failure_401(self, client):
        session = make_mock_session(401, text="bad creds")
        client._session = session
        with pytest.raises(AuthError, match="Stellantis login failed"):
            await client.login()

    @pytest.mark.asyncio
    async def test_login_no_access_token(self, client):
        session = make_mock_session(200, json_data={"refresh_token": "rt"})
        client._session = session
        with pytest.raises(AuthError, match="No access token"):
            await client.login()

    @pytest.mark.asyncio
    async def test_refresh_access_token_success(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(200, json_data={
            "access_token": "new-tok", "expires_in": 3600
        })
        client._session = session
        await client._refresh_access_token()
        assert client._access_token == "new-tok"

    @pytest.mark.asyncio
    async def test_refresh_access_token_no_token(self, client):
        client._refresh_token = None
        with pytest.raises(AuthError, match="No refresh token"):
            await client._refresh_access_token()

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, client):
        client._refresh_token = "ref"
        client._refresh_access_token = AsyncMock()
        result = await client.refresh_session()
        assert result is True

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, client):
        client._refresh_token = None
        client.login = AsyncMock(side_effect=AuthError("fail"))
        result = await client.refresh_session()
        assert result is False

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={
            "_embedded": {"vehicles": [{"vin": "STEL1"}]}
        })
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_lock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"actionId": "a1"})
        client._session = session
        await client.lock("VIN1")
        assert client.last_action_id == "a1"

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"actionId": "a2"})
        client._session = session
        await client.unlock("VIN1")

    @pytest.mark.asyncio
    async def test_start_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"actionId": "a3"})
        client._session = session
        await client.start_climate("VIN1", temp=72)

    @pytest.mark.asyncio
    async def test_stop_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"actionId": "a4"})
        client._session = session
        await client.stop_climate("VIN1")

    @pytest.mark.asyncio
    async def test_start_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"actionId": "a5"})
        client._session = session
        await client.start_charge("VIN1")

    @pytest.mark.asyncio
    async def test_stop_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"actionId": "a6"})
        client._session = session
        await client.stop_charge("VIN1")

    @pytest.mark.asyncio
    async def test_check_action_status_no_pending(self, client):
        client.last_action_id = None
        result = await client.check_action_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_handle_response_204(self, client):
        resp = MockResponse(204, text="")
        result = await client._handle_response(resp)
        assert result == {}

    def test_auth_headers_include_realm(self, client):
        client._access_token = "tok"
        headers = client._auth_headers()
        assert "x-introspect-realm" in headers


# Source: tests/test_client_deep_1.py
class TestStellantisClient_ClientDeep1:
    """Tests for providers.stellantis.client.StellantisClient."""

    def _make(self):
        from providers.stellantis.client import StellantisClient
        c = _make_client(StellantisClient)
        c.username = "user"
        c.password = "pass"
        c.brand = "peugeot"
        c.client_id = "1eebc2d5-5df3-459b-a624-20abfcf82530"
        c.realm = "clientsB2CPeugeot"
        c.auth_domain = "peugeot"
        c.site_code = "AP_FR_ESP"
        c.auth_url = "https://idpcvs.peugeot.com/am/oauth2/access_token"
        c.vehicles = []
        c.last_action_id = None
        return c

    # -- Lines 97-98: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.stellantis.client import _build_ssl_context
        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # -- Line 157: _throttle sleeps
    @pytest.mark.asyncio
    async def test_throttle_sleeps(self):
        c = self._make()
        c._last_request_time = time.monotonic()
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await c._throttle()
            mock_sleep.assert_called_once()

    # -- Lines 177-184: _ensure_token refresh path and fallback
    @pytest.mark.asyncio
    async def test_ensure_token_refresh_success(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_access_token = AsyncMock()
        await c._ensure_token()
        c._refresh_access_token.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_ensure_token_refresh_fails_login(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_access_token = AsyncMock(side_effect=AuthError("fail"))
        c.login = AsyncMock(return_value={})
        await c._ensure_token()
        c.login.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_ensure_token_no_refresh_login(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        c.login = AsyncMock(return_value={})
        await c._ensure_token()
        c.login.assert_awaited_once()

    # -- Lines 216-217: _request network error
    @pytest.mark.asyncio
    async def test_request_network_error(self):
        import aiohttp
        c = self._make()
        c._ensure_token = AsyncMock()
        c._throttle = AsyncMock()
        mock_session = MagicMock()
        mock_session.request = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = mock_session
        c._ensure_session = AsyncMock(return_value=mock_session)
        with pytest.raises(VehicleApiError, match="Stellantis network error"):
            await c._request("GET", "/test")

    # -- Line 226: _put method
    @pytest.mark.asyncio
    async def test_put_method(self):
        c = self._make()
        c._request = AsyncMock(return_value={"ok": True})
        result = await c._put("/path", {"key": "val"})
        assert result == {"ok": True}

    # -- Line 239: _handle_response 403
    @pytest.mark.asyncio
    async def test_handle_response_403(self):
        c = self._make()
        resp = MockResponse(403, text="Forbidden")
        with pytest.raises(AuthError, match="Stellantis access denied"):
            await c._handle_response(resp)

    # -- Lines 252-253: _handle_response non-JSON
    @pytest.mark.asyncio
    async def test_handle_response_non_json(self):
        c = self._make()
        resp = MockResponse(200, text="<not json>")
        with pytest.raises(VehicleApiError, match="Non-JSON response from Stellantis"):
            await c._handle_response(resp)

    # -- Line 297: login HTTP 500
    @pytest.mark.asyncio
    async def test_login_http_500(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        session = make_mock_session(500, text="Server Error")
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(VehicleApiError, match="Stellantis auth error"):
            await c.login()

    # -- Lines 303-304: login non-JSON
    @pytest.mark.asyncio
    async def test_login_non_json(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        session = make_mock_session(200, text="<not json>")
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Non-JSON auth response"):
            await c.login()

    # -- Line 306: login network error
    @pytest.mark.asyncio
    async def test_login_network_error(self):
        import aiohttp
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        session = MagicMock()
        for m in ("get", "post", "put", "request"):
            getattr(session, m).side_effect = aiohttp.ClientError("fail")
        session.close = AsyncMock()
        session.closed = False
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Stellantis auth network error"):
            await c.login()

    # -- Line 352: refresh HTTP failure
    @pytest.mark.asyncio
    async def test_refresh_http_failure(self):
        c = self._make()
        session = make_mock_session(400, text="Bad Request")
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Stellantis token refresh failed"):
            await c._refresh_access_token()

    # -- Lines 356-357: refresh network error
    @pytest.mark.asyncio
    async def test_refresh_network_error(self):
        import aiohttp
        c = self._make()
        session = MagicMock()
        for m in ("get", "post", "put", "request"):
            getattr(session, m).side_effect = aiohttp.ClientError("fail")
        session.close = AsyncMock()
        session.closed = False
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Stellantis token refresh network error"):
            await c._refresh_access_token()

    # -- Line 362: refresh updates refresh_token
    @pytest.mark.asyncio
    async def test_refresh_updates_refresh_token(self):
        c = self._make()
        token_data = {"access_token": "at2", "refresh_token": "rt2", "expires_in": 3600}
        session = make_mock_session(200, text=json.dumps(token_data))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        await c._refresh_access_token()
        assert c._refresh_token == "rt2"

    # -- Line 367: refresh no access_token
    @pytest.mark.asyncio
    async def test_refresh_no_access_token(self):
        c = self._make()
        token_data = {"expires_in": 3600}
        session = make_mock_session(200, text=json.dumps(token_data))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="No access token in Stellantis refresh"):
            await c._refresh_access_token()

    # -- Line 396: get_vehicles embedded path
    @pytest.mark.asyncio
    async def test_get_vehicles_embedded(self):
        c = self._make()
        c._get = AsyncMock(return_value={"_embedded": {"vehicles": [{"vin": "V1"}]}})
        result = await c.get_vehicles()
        assert result == [{"vin": "V1"}]

    @pytest.mark.asyncio
    async def test_get_vehicles_empty_embedded(self):
        """When _embedded has no vehicles and data is not a list, returns []."""
        c = self._make()
        c._get = AsyncMock(return_value={"other_key": "val"})
        result = await c.get_vehicles()
        assert result == []

    # -- Lines 407-408: get_vehicle_status
    @pytest.mark.asyncio
    async def test_get_vehicle_status(self):
        c = self._make()
        c._get = AsyncMock(return_value={"battery": 80})
        result = await c.get_vehicle_status("VIN1")
        assert result == {"battery": 80}

    # -- Lines 415-416: get_vehicle_navigation
    @pytest.mark.asyncio
    async def test_get_vehicle_navigation(self):
        c = self._make()
        c._get = AsyncMock(return_value={"lat": 1.0})
        result = await c.get_vehicle_navigation("VIN1")
        assert result == {"lat": 1.0}

    # -- Lines 423-424: request_vehicle_data_sync
    @pytest.mark.asyncio
    async def test_request_vehicle_data_sync(self):
        c = self._make()
        c._post = AsyncMock(return_value={"status": "ok"})
        result = await c.request_vehicle_data_sync("VIN1")
        assert result == {"status": "ok"}

    # -- Line 463: start_climate with defrost
    @pytest.mark.asyncio
    async def test_start_climate_defrost(self):
        c = self._make()
        c._post = AsyncMock(return_value={"actionId": "A1"})
        await c.start_climate("VIN1", temp=72, defrost=True)
        call_body = c._post.call_args[0][1]
        assert call_body["defrost"] is True
        assert c.last_action_id == "A1"

    # -- Lines 508-513: set_charge_limits
    @pytest.mark.asyncio
    async def test_set_charge_limits(self):
        c = self._make()
        c._put = AsyncMock(return_value={})
        await c.set_charge_limits("VIN1", ac_limit=80, dc_limit=85)
        call_body = c._put.call_args[0][1]
        assert call_body["targetSoc"] == 80

    # -- Lines 525-532: check_action_status
    @pytest.mark.asyncio
    async def test_check_action_status_completed(self):
        c = self._make()
        c.last_action_id = "A1"
        c._get = AsyncMock(return_value={"status": "COMPLETED"})
        result = await c.check_action_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_action_status_pending(self):
        c = self._make()
        c.last_action_id = "A1"
        c._get = AsyncMock(return_value={"status": "PENDING"})
        result = await c.check_action_status("VIN1")
        assert result is False

    @pytest.mark.asyncio
    async def test_check_action_status_error(self):
        c = self._make()
        c.last_action_id = "A1"
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        result = await c.check_action_status("VIN1")
        assert result is False

    # -- Login success
    @pytest.mark.asyncio
    async def test_login_success(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        token_data = {"access_token": "at", "refresh_token": "rt", "expires_in": 3600}
        session = make_mock_session(200, text=json.dumps(token_data))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.login()
        assert c._access_token == "at"

    # -- Login no access_token
    @pytest.mark.asyncio
    async def test_login_no_access_token(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        token_data = {"refresh_token": "rt", "expires_in": 3600}
        session = make_mock_session(200, text=json.dumps(token_data))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="No access token"):
            await c.login()

    # -- Login 400/401
    @pytest.mark.asyncio
    async def test_login_401(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        session = make_mock_session(401, text="Unauthorized")
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="Stellantis login failed"):
            await c.login()


# Source: tests/test_final_gaps.py
class TestStellantisClientGap:
    """Cover Stellantis client line 396 — get_vehicles fallback when _embedded is empty."""

    async def test_get_vehicles_no_embedded(self):
        """Line 396 — when _embedded has no vehicles, and data is not a list,
        self.vehicles remains empty."""
        from providers.stellantis.client import StellantisClient
        client = StellantisClient.__new__(StellantisClient)
        client.vehicles = []
        # Return a dict without _embedded.vehicles
        client._get = AsyncMock(return_value={"_embedded": {}})
        result = await client.get_vehicles()
        assert result == []

    async def test_get_vehicles_embedded_vehicles(self):
        """Line 394 — normal HAL format with _embedded.vehicles."""
        from providers.stellantis.client import StellantisClient
        client = StellantisClient.__new__(StellantisClient)
        client.vehicles = []
        client._get = AsyncMock(return_value={
            "_embedded": {"vehicles": [{"vin": "STEL1"}]}
        })
        result = await client.get_vehicles()
        assert len(result) == 1



# ── Adapter: Lifecycle & Discovery ──────────────────────────────

# Source: tests/test_providers_adapters.py
class TestStellantisProvider:
    """Tests for the Stellantis Connected Vehicle provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.stellantis.adapter.StellantisClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.stellantis.adapter import StellantisProvider

            p = StellantisProvider(
                username="user", password="pass", brand="peugeot"
            )
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "stellantis"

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


# Source: tests/test_adapter_status_custom.py
class TestStellantisAdapter:
    def _make_provider(self):
        from providers.stellantis.adapter import StellantisProvider
        p = StellantisProvider.__new__(StellantisProvider)
        p._client = AsyncMock()
        p._client._access_token = "tok"
        p._client._token_expiry = 0
        p._brand = "peugeot"
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.stellantis.adapter import StellantisProvider
        status = {
            "energy": [
                {
                    "type": "Electric",
                    "level": 80,
                    "autonomy": 200,
                    "charging": {
                        "chargingMode": "SLOW",
                        "plugged": True,
                        "remainingTime": 60,
                        "targetSoc": 80,
                        "dcTargetSoc": 90,
                    },
                },
                {
                    "type": "Fuel",
                    "level": 5,
                    "autonomy": 300,
                },
            ],
            "lockState": "LOCKED",
            "doors": {
                "frontLeftDoor": "OPEN",
                "frontRightDoor": "Closed",
                "rearLeftDoor": "Closed",
                "rearRightDoor": "Closed",
                "trunk": "Closed",
                "hood": "Closed",
            },
            "mileage": 50000,
            "preconditionning": {"status": "ENABLED"},
            "ignition": {"status": "RUNNING"},
            "tirePressure": {"warning": True},
            "battery": {"voltage": 95},
            "updatedAt": "2025-01-01T00:00:00Z",
        }
        nav = {
            "lastPosition": {
                "geometry": {"coordinates": [-122.42, 37.77]},
            },
        }
        result = StellantisProvider._parse_status(status, nav)
        _assert_normalized(result)
        assert result["battery_percent"] == 80
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["doors_locked"] is True
        assert result["doors"]["front_left"] == 1
        assert result["engine_on"] is True
        assert result["climate_on"] is True
        assert result["low_fuel_light"] is True
        assert result["location"]["lon"] == -122.42
        assert result["location"]["lat"] == 37.77

    def test_parse_status_empty(self):
        from providers.stellantis.adapter import StellantisProvider
        result = StellantisProvider._parse_status({}, {})
        _assert_normalized(result)

    def test_parse_status_doors_list(self):
        from providers.stellantis.adapter import StellantisProvider
        status = {
            "doors": [
                {"name": "frontLeft", "state": "OPEN"},
                {"name": "trunk", "state": "Closed"},
            ],
        }
        result = StellantisProvider._parse_status(status, {})
        assert result["doors"]["front_left"] == 1
        assert result["doors"]["trunk"] == 0

    def test_parse_status_doors_not_dict_or_list(self):
        from providers.stellantis.adapter import StellantisProvider
        status = {"doors": "unknown"}
        result = StellantisProvider._parse_status(status, {})
        assert result["doors"]["front_left"] == 0

    def test_parse_status_lock_state_bool(self):
        from providers.stellantis.adapter import StellantisProvider
        status = {"lockedState": True}
        result = StellantisProvider._parse_status(status, {})
        assert result["doors_locked"] is True

    def test_parse_status_nav_fallback_lat_lon(self):
        from providers.stellantis.adapter import StellantisProvider
        nav = {"latitude": 48.0, "longitude": 2.0}
        result = StellantisProvider._parse_status({}, nav)
        assert result["location"]["lat"] == 48.0
        assert result["location"]["lon"] == 2.0

    def test_parse_status_ev_only_range(self):
        from providers.stellantis.adapter import StellantisProvider
        status = {"energy": [{"type": "Electric", "autonomy": 200}]}
        result = StellantisProvider._parse_status(status, {})
        assert result["ev_range_miles"] is not None
        assert result["total_range_miles"] == result["ev_range_miles"]

    def test_parse_status_fuel_only_range(self):
        from providers.stellantis.adapter import StellantisProvider
        status = {"energy": [{"type": "Fuel", "autonomy": 300}]}
        result = StellantisProvider._parse_status(status, {})
        assert result["fuel_range_miles"] is not None
        assert result["total_range_miles"] == result["fuel_range_miles"]

    def test_parse_status_charging_status_in_progress(self):
        from providers.stellantis.adapter import StellantisProvider
        status = {
            "energy": [
                {
                    "type": "EV",
                    "charging": {"status": "IN_PROGRESS", "plugged": False},
                },
            ],
        }
        result = StellantisProvider._parse_status(status, {})
        assert result["is_charging"] is True

    def test_parse_status_plug_status_connected(self):
        from providers.stellantis.adapter import StellantisProvider
        status = {
            "energy": [
                {
                    "type": "ELECTRIC",
                    "plugStatus": "CONNECTED",
                    "charging": {},
                },
            ],
        }
        result = StellantisProvider._parse_status(status, {})
        assert result["is_plugged_in"] is True

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        p._client.lock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Stellantis lock failed"):
            await p.lock("VIN1")

        p._client.unlock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Stellantis unlock failed"):
            await p.unlock("VIN1")

        p._client.start_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Stellantis start climate failed"):
            await p.start_climate("VIN1")

        p._client.stop_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Stellantis stop climate failed"):
            await p.stop_climate("VIN1")

        p._client.start_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Stellantis start charge failed"):
            await p.start_charge("VIN1")

        p._client.stop_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Stellantis stop charge failed"):
            await p.stop_charge("VIN1")

        p._client.set_charge_limits.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Stellantis set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.request_vehicle_data_sync.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Failed to refresh Stellantis"):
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
class TestStellantisProviderExtended:
    """Gap-fill tests for the Stellantis Connected Vehicle provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.stellantis.adapter.StellantisClient") as MockClient:
            mock_client = MagicMock()
            mock_client._access_token = "tok"
            mock_client._token_expiry = 9999999999
            MockClient.return_value = mock_client

            from providers.stellantis.adapter import StellantisProvider

            p = StellantisProvider(
                username="user", password="pass", brand="peugeot"
            )
            p._client = mock_client
            yield p

    @pytest.mark.asyncio
    async def test_authenticate_auth_error_re_raised(self, provider):
        provider._client.login = AsyncMock(
            side_effect=AuthError("bad creds")
        )
        with pytest.raises(AuthError, match="bad creds"):
            await provider._do_authenticate()

    @pytest.mark.asyncio
    async def test_authenticate_generic_exception_wrapped(self, provider):
        provider._client.login = AsyncMock(
            side_effect=Exception("network error")
        )
        with pytest.raises(AuthError, match="Stellantis"):
            await provider._do_authenticate()

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "VIN123", "label": "e-208", "brand": "peugeot", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "VIN123"
        assert vehicles[0].provider_type == "stellantis"

    @pytest.mark.asyncio
    async def test_get_vehicles_not_authenticated(self, provider):
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "energy": [
                    {
                        "type": "Electric",
                        "level": 70,
                        "charging": {"status": "IN_PROGRESS", "plugged": True, "remainingTime": 60},
                        "autonomy": 200,
                    }
                ],
                "lockState": "LOCKED",
                "doors": {},
                "mileage": 10000,
                "updatedAt": "2024-01-01",
            }
        )
        provider._client.get_vehicle_navigation = AsyncMock(
            return_value={
                "lastPosition": {
                    "geometry": {"coordinates": [2.35, 48.85]},
                }
            }
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 70
        assert status["is_charging"] is True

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
        assert "brand" in status
        assert status["brand"] == "peugeot"

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False
        assert provider._client._access_token is None


# Source: tests/test_provider_adapters_extended.py
class TestStellantisProviderDeepCoverage:
    """Deep coverage tests for the Stellantis Connected Vehicle adapter."""

    @pytest.fixture
    def provider(self):
        with patch("providers.stellantis.adapter.StellantisClient") as MockClient:
            mock_client = MagicMock()
            mock_client._access_token = "tok"
            mock_client._token_expiry = 9999999999
            MockClient.return_value = mock_client

            from providers.stellantis.adapter import StellantisProvider

            p = StellantisProvider(username="user", password="pass", brand="peugeot")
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
    async def test_unlock_success(self, provider):
        """unlock() calls client.unlock()."""
        provider._client.unlock = AsyncMock()
        await provider.unlock("VIN1")
        provider._client.unlock.assert_called_once_with("VIN1")

    @pytest.mark.asyncio
    async def test_start_climate_success(self, provider):
        """start_climate() calls client.start_climate()."""
        provider._client.start_climate = AsyncMock()
        await provider.start_climate("VIN1", temp=72, defrost=True)
        provider._client.start_climate.assert_called_once_with(
            "VIN1", temp=72, defrost=True
        )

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
    async def test_stop_charge_success(self, provider):
        """stop_charge() calls client.stop_charge()."""
        provider._client.stop_charge = AsyncMock()
        await provider.stop_charge("VIN1")
        provider._client.stop_charge.assert_called_once_with("VIN1")

    @pytest.mark.asyncio
    async def test_lock_not_authenticated(self, provider):
        """lock() raises AuthError when not authenticated."""
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.lock("VIN1")

    @pytest.mark.asyncio
    async def test_lock_exception_wraps(self, provider):
        """lock() wraps generic Exception in VehicleApiError."""
        provider._client.lock = AsyncMock(side_effect=Exception("timeout"))
        with pytest.raises(VehicleApiError, match="Stellantis lock failed"):
            await provider.lock("VIN1")

    @pytest.mark.asyncio
    async def test_get_vehicle_status_exception(self, provider):
        """get_vehicle_status() wraps Exception in VehicleApiError."""
        provider._client.get_vehicle_status = AsyncMock(
            side_effect=Exception("API down")
        )
        with pytest.raises(VehicleApiError, match="Failed to get Stellantis vehicle status"):
            await provider.get_vehicle_status("VIN1")

    def test_parse_status_with_dict_doors(self):
        """_parse_status() handles dict-style doors data."""
        from providers.stellantis.adapter import StellantisProvider

        status = {
            "energy": [
                {"type": "Electric", "level": 65,
                 "charging": {"status": "IN_PROGRESS", "plugged": True},
                 "autonomy": 180}
            ],
            "lockState": "LOCKED",
            "doors": {"frontLeftDoor": "CLOSED", "frontRightDoor": "CLOSED",
                      "rearLeftDoor": "CLOSED", "rearRightDoor": "CLOSED",
                      "trunk": "CLOSED", "hood": "CLOSED"},
            "mileage": 15000,
            "updatedAt": "2024-01-01",
        }
        nav = {
            "lastPosition": {
                "geometry": {"coordinates": [2.35, 48.85]},
            }
        }
        parsed = StellantisProvider._parse_status(status, nav)
        _assert_normalized_status(parsed)
        assert parsed["battery_percent"] == 65
        assert parsed["is_charging"] is True
        assert parsed["doors_locked"] is True



# ── Adapter: Commands ───────────────────────────────────────────

# Source: tests/test_adapter_commands.py
class TestStellantisProviderCommands:
    """Tests for StellantisProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.stellantis.adapter import StellantisProvider
        obj = StellantisProvider.__new__(StellantisProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._brand = "peugeot"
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
        await provider.start_climate(VID, temp=72, defrost=True)
        provider._client.start_climate.assert_awaited_once_with(
            VID, temp=72, defrost=True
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
        with pytest.raises(VehicleApiError, match="Stellantis lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {}
        provider._client.get_vehicle_navigation.return_value = {}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)


# Source: tests/test_provider_adapters_extended.py
class TestStellantisAdapterCommands:
    """Tests for Stellantis adapter command methods and status parsing."""

    @pytest.fixture
    def adapter(self):
        with patch("providers.stellantis.adapter.StellantisClient") as MockClient:
            mock_client = AsyncMock()
            MockClient.return_value = mock_client

            from providers.stellantis.adapter import StellantisProvider

            a = StellantisProvider.__new__(StellantisProvider)
            a._client = mock_client
            a._brand = "peugeot"
            a._authenticated = True
            a._login_error = None
            yield a

    async def test_lock_success(self, adapter):
        adapter._client.lock = AsyncMock()
        await adapter.lock("VIN1")
        adapter._client.lock.assert_called_once_with("VIN1")

    async def test_lock_not_authenticated(self, adapter):
        adapter._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await adapter.lock("VIN1")

    async def test_lock_auth_error_reraises(self, adapter):
        adapter._client.lock = AsyncMock(side_effect=AuthError("expired"))
        with pytest.raises(AuthError, match="expired"):
            await adapter.lock("VIN1")

    async def test_lock_generic_error_wraps(self, adapter):
        adapter._client.lock = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Stellantis lock failed"):
            await adapter.lock("VIN1")

    async def test_unlock_success(self, adapter):
        adapter._client.unlock = AsyncMock()
        await adapter.unlock("VIN1")
        adapter._client.unlock.assert_called_once_with("VIN1")

    async def test_unlock_not_authenticated(self, adapter):
        adapter._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await adapter.unlock("VIN1")

    async def test_unlock_generic_error_wraps(self, adapter):
        adapter._client.unlock = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Stellantis unlock failed"):
            await adapter.unlock("VIN1")

    async def test_start_climate_success(self, adapter):
        adapter._client.start_climate = AsyncMock()
        await adapter.start_climate("VIN1", temp=68, defrost=True)
        adapter._client.start_climate.assert_called_once_with("VIN1", temp=68, defrost=True)

    async def test_start_climate_not_authenticated(self, adapter):
        adapter._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await adapter.start_climate("VIN1")

    async def test_start_climate_error_wraps(self, adapter):
        adapter._client.start_climate = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Stellantis start climate failed"):
            await adapter.start_climate("VIN1")

    async def test_stop_climate_success(self, adapter):
        adapter._client.stop_climate = AsyncMock()
        await adapter.stop_climate("VIN1")
        adapter._client.stop_climate.assert_called_once_with("VIN1")

    async def test_stop_climate_not_authenticated(self, adapter):
        adapter._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await adapter.stop_climate("VIN1")

    async def test_start_charge_success(self, adapter):
        adapter._client.start_charge = AsyncMock()
        await adapter.start_charge("VIN1")
        adapter._client.start_charge.assert_called_once_with("VIN1")

    async def test_start_charge_not_authenticated(self, adapter):
        adapter._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await adapter.start_charge("VIN1")

    async def test_start_charge_error_wraps(self, adapter):
        adapter._client.start_charge = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Stellantis start charge failed"):
            await adapter.start_charge("VIN1")

    async def test_stop_charge_success(self, adapter):
        adapter._client.stop_charge = AsyncMock()
        await adapter.stop_charge("VIN1")
        adapter._client.stop_charge.assert_called_once_with("VIN1")

    async def test_stop_charge_not_authenticated(self, adapter):
        adapter._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await adapter.stop_charge("VIN1")

    async def test_stop_charge_error_wraps(self, adapter):
        adapter._client.stop_charge = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Stellantis stop charge failed"):
            await adapter.stop_charge("VIN1")

    async def test_set_charge_limits_success(self, adapter):
        adapter._client.set_charge_limits = AsyncMock()
        await adapter.set_charge_limits("VIN1", ac=80, dc=90)
        adapter._client.set_charge_limits.assert_called_once_with("VIN1", ac_limit=80, dc_limit=90)

    async def test_set_charge_limits_not_authenticated(self, adapter):
        adapter._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await adapter.set_charge_limits("VIN1", ac=80, dc=90)

    def test_parse_status_with_ev_data(self):
        """_parse_status with EV energy data returns normalized keys."""
        from providers.stellantis.adapter import StellantisProvider

        raw_status = {
            "energy": [
                {
                    "type": "Electric",
                    "level": 80,
                    "autonomy": 250,
                    "charging": {
                        "chargingMode": "SLOW",
                        "plugged": True,
                        "remainingTime": 120,
                        "targetSoc": 90,
                    },
                },
            ],
            "lockState": "LOCKED",
            "doors": {
                "frontLeftDoor": "CLOSED",
                "frontRightDoor": "CLOSED",
                "rearLeftDoor": None,
                "rearRightDoor": None,
                "trunk": None,
                "hood": None,
            },
            "mileage": 15000,
            "updatedAt": "2026-02-20T12:00:00Z",
        }
        status = StellantisProvider._parse_status(raw_status, {})
        _assert_normalized_status(status)
        assert status["battery_percent"] == 80
        assert status["is_charging"] is True
        assert status["doors_locked"] is True

    def test_parse_status_empty(self):
        from providers.stellantis.adapter import StellantisProvider

        status = StellantisProvider._parse_status({}, {})
        _assert_normalized_status(status)

    def test_parse_status_with_navigation(self):
        from providers.stellantis.adapter import StellantisProvider

        nav = {
            "lastPosition": {
                "geometry": {
                    "coordinates": [2.3522, 48.8566],  # lon, lat (GeoJSON)
                }
            }
        }
        status = StellantisProvider._parse_status({}, nav)
        assert status["location"]["lat"] == 48.8566
        assert status["location"]["lon"] == 2.3522



# ── Adapter: Status Parsing ─────────────────────────────────────

# Source: tests/test_adapter_deep_final.py
class TestStellantisParseStatusDeep:
    def test_parse_and_helpers(self):
        from providers.stellantis.adapter import StellantisProvider
        p = _make_custom(StellantisProvider)
        assert hasattr(StellantisProvider, '_parse_status')



# ── Adapter: Error Handling & Auth Guards ───────────────────────

# Source: tests/test_adapter_auth_guards.py
class TestStellantisAuthGuardsAndPassthrough:

    @pytest.fixture
    def provider(self):
        from providers.stellantis.adapter import StellantisProvider
        p = _make(StellantisProvider)
        p._brand = "peugeot"
        p._client._access_token = "tok"
        p._client._token_expiry = 0
        return p

    # Lines 150-151: get_vehicle_status inner try/except for nav
    @pytest.mark.asyncio
    async def test_get_vehicle_status_nav_fails(self, provider):
        provider._client.get_vehicle_status = AsyncMock(return_value={})
        provider._client.get_vehicle_navigation = AsyncMock(
            side_effect=RuntimeError("no nav")
        )
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)

    # AuthError passthrough
    @pytest.mark.asyncio
    async def test_get_vehicle_status_auth_passthrough(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
            side_effect=AuthError("expired")
        )
        with pytest.raises(AuthError, match="expired"):
            await provider.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_auth_passthrough(self, provider):
        provider._client.request_vehicle_data_sync = AsyncMock(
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

    @pytest.mark.asyncio
    async def test_stop_charge_auth_passthrough(self, provider):
        provider._client.stop_charge = AsyncMock(
            side_effect=AuthError("expired")
        )
        with pytest.raises(AuthError, match="expired"):
            await provider.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_auth_passthrough(self, provider):
        provider._client.set_charge_limits = AsyncMock(
            side_effect=AuthError("expired")
        )
        with pytest.raises(AuthError, match="expired"):
            await provider.set_charge_limits(VID, 80, 90)

    @pytest.mark.asyncio
    async def test_check_action_status_not_auth(self, provider):
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.check_action_status(VID)

    @pytest.mark.asyncio
    async def test_start_keepalive(self, provider):
        with patch("asyncio.create_task") as mock_ct:
            await provider.start_keepalive()
            mock_ct.assert_called_once()


# Source: tests/test_adapter_auth_guards.py
class TestStellantisHelperEdgeCases:
    """Lines 495-496, 502-503, 518, 520: helpers with invalid values."""

    def test_safe_int_error(self):
        from providers.stellantis.adapter import _safe_int
        assert _safe_int("bad") is None

    def test_safe_float_error(self):
        from providers.stellantis.adapter import _safe_float
        assert _safe_float("bad") is None

    def test_door_state_bool_true(self):
        from providers.stellantis.adapter import _door_state
        assert _door_state(True) == 1

    def test_door_state_bool_false(self):
        from providers.stellantis.adapter import _door_state
        assert _door_state(False) == 0

    def test_door_state_int_nonzero(self):
        from providers.stellantis.adapter import _door_state
        assert _door_state(1) == 1

    def test_door_state_int_zero(self):
        from providers.stellantis.adapter import _door_state
        assert _door_state(0) == 0

