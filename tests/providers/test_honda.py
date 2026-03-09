"""Tests for the Honda provider adapter and client.

Source: providers.honda.adapter, providers.honda.client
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
class TestHondaClient:
    """Honda-specific tests: login, refresh, region routing, commands."""

    @pytest.fixture
    def client(self):
        with patch("providers.honda.client._build_ssl_context", return_value=MagicMock()):
            from providers.honda.client import HondaClient
            c = HondaClient("user", "pass", region="NA")
            c._last_request_time = 0
            return c

    def test_region_config_na(self, client):
        assert "hondalink" in client.base_url

    def test_region_config_eu(self):
        with patch("providers.honda.client._build_ssl_context", return_value=MagicMock()):
            from providers.honda.client import HondaClient
            c = HondaClient("u", "p", region="EU")
            assert "honda-europe" in c.base_url

    @pytest.mark.asyncio
    async def test_login_success(self, client):
        session = make_mock_session(200, json_data={
            "access_token": "hon-tok", "refresh_token": "hon-ref", "expires_in": 3600
        })
        client._session = session
        result = await client.login()
        assert client._access_token == "hon-tok"

    @pytest.mark.asyncio
    async def test_login_failure_401(self, client):
        session = make_mock_session(401, text="bad creds")
        client._session = session
        with pytest.raises(AuthError, match="Honda login failed"):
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
    async def test_refresh_access_token_no_refresh_token(self, client):
        client._refresh_token = None
        with pytest.raises(AuthError, match="No refresh token"):
            await client._refresh_access_token()

    @pytest.mark.asyncio
    async def test_refresh_access_token_failure(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(401, text="bad")
        client._session = session
        with pytest.raises(AuthError, match="token refresh failed"):
            await client._refresh_access_token()

    @pytest.mark.asyncio
    async def test_refresh_session_success_with_refresh_token(self, client):
        client._refresh_token = "ref"
        client._refresh_access_token = AsyncMock()
        result = await client.refresh_session()
        assert result is True

    @pytest.mark.asyncio
    async def test_refresh_session_success_with_login(self, client):
        client._refresh_token = None
        client.login = AsyncMock(return_value={})
        result = await client.refresh_session()
        assert result is True

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, client):
        client._refresh_token = None
        client.login = AsyncMock(side_effect=AuthError("fail"))
        result = await client.refresh_session()
        assert result is False

    @pytest.mark.asyncio
    async def test_ensure_token_valid(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        await client._ensure_token()

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"vehicles": [{"vin": "HON1"}]})
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_lock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"requestId": "r1"})
        client._session = session
        await client.lock("VIN1")
        assert client.last_request_id == "r1"

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"requestId": "r2"})
        client._session = session
        await client.unlock("VIN1")

    @pytest.mark.asyncio
    async def test_start_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"requestId": "r3"})
        client._session = session
        await client.start_climate("VIN1", temp=72)

    @pytest.mark.asyncio
    async def test_stop_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"requestId": "r4"})
        client._session = session
        await client.stop_climate("VIN1")

    @pytest.mark.asyncio
    async def test_start_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"requestId": "r5"})
        client._session = session
        await client.start_charge("VIN1")

    @pytest.mark.asyncio
    async def test_stop_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"requestId": "r6"})
        client._session = session
        await client.stop_charge("VIN1")

    @pytest.mark.asyncio
    async def test_check_action_status_no_pending(self, client):
        client.last_request_id = None
        result = await client.check_action_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_handle_response_clears_token_on_401(self, client):
        client._access_token = "tok"
        resp = MockResponse(401, text="expired")
        with pytest.raises(AuthError):
            await client._handle_response(resp)
        assert client._access_token is None


# Source: tests/test_client_deep_1.py
class TestHondaClient_ClientDeep1:
    """Tests for providers.honda.client.HondaClient."""

    def _make(self, region="NA"):
        from providers.honda.client import HondaClient
        c = _make_client(HondaClient)
        c.username = "user"
        c.password = "pass"
        c.region = region
        c.base_url = "https://api.hondalink.com"
        c.auth_url = "https://login.hondalink.com/oauth2/token"
        c.client_id = "HondaLink"
        c.user_agent = "HondaLink/5.0 (iPhone; iOS 16.0)"
        c.vehicles = []
        c.last_request_id = None
        return c

    # -- Lines 49-50: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.honda.client import _build_ssl_context
        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # -- Line 102: _throttle
    @pytest.mark.asyncio
    async def test_throttle_sleeps(self):
        c = self._make()
        c._last_request_time = time.monotonic()
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await c._throttle()
            mock_sleep.assert_called_once()

    # -- Lines 122-129: _ensure_token refresh/login paths
    @pytest.mark.asyncio
    async def test_ensure_token_refresh_success(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_access_token = AsyncMock()
        await c._ensure_token()
        c._refresh_access_token.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_ensure_token_refresh_fails_then_login(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_access_token = AsyncMock(side_effect=AuthError("fail"))
        c.login = AsyncMock(return_value={"access_token": "new"})
        await c._ensure_token()
        c.login.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_ensure_token_no_refresh_calls_login(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        c.login = AsyncMock(return_value={"access_token": "new"})
        await c._ensure_token()
        c.login.assert_awaited_once()

    # -- Lines 156-157: _request network error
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
        with pytest.raises(VehicleApiError, match="Honda network error"):
            await c._request("GET", "/test")

    # -- Line 166: _put method
    @pytest.mark.asyncio
    async def test_put_method(self):
        c = self._make()
        c._request = AsyncMock(return_value={"ok": True})
        result = await c._put("/path", {"key": "val"})
        c._request.assert_awaited_once_with("PUT", "/path", body={"key": "val"})
        assert result == {"ok": True}

    # -- Line 179: _handle_response 403
    @pytest.mark.asyncio
    async def test_handle_response_403(self):
        c = self._make()
        resp = MockResponse(403, text="Forbidden")
        with pytest.raises(AuthError, match="Honda access denied"):
            await c._handle_response(resp)

    # -- Lines 190-191: _handle_response non-JSON
    @pytest.mark.asyncio
    async def test_handle_response_non_json(self):
        c = self._make()
        resp = MockResponse(200, text="<html>not json</html>")
        with pytest.raises(VehicleApiError, match="Non-JSON response"):
            await c._handle_response(resp)

    # -- Lines 197-198: _handle_response API-level error
    @pytest.mark.asyncio
    async def test_handle_response_api_error(self):
        c = self._make()
        resp = MockResponse(200, json_data={"error": "bad", "error_description": "fail msg"})
        with pytest.raises(VehicleApiError, match="Honda API error: fail msg"):
            await c._handle_response(resp)

    # -- Line 236: login HTTP 500 error
    @pytest.mark.asyncio
    async def test_login_http_500(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        session = make_mock_session(500, text="Server Error")
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(VehicleApiError, match="Honda auth error"):
            await c.login()

    # -- Lines 242-243: login non-JSON response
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

    # -- Line 245: login network error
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
        with pytest.raises(AuthError, match="Honda auth network error"):
            await c.login()

    # -- Line 295: _refresh_access_token network error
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
        with pytest.raises(AuthError, match="Honda token refresh network error"):
            await c._refresh_access_token()

    # -- Line 300: refresh updates refresh_token
    @pytest.mark.asyncio
    async def test_refresh_updates_refresh_token(self):
        c = self._make()
        token_data = {"access_token": "at2", "refresh_token": "rt2", "expires_in": 3600}
        session = make_mock_session(200, text=json.dumps(token_data))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        await c._refresh_access_token()
        assert c._refresh_token == "rt2"

    # -- Line 305: refresh no access_token raises
    @pytest.mark.asyncio
    async def test_refresh_no_access_token(self):
        c = self._make()
        token_data = {"refresh_token": "rt2", "expires_in": 3600}
        session = make_mock_session(200, text=json.dumps(token_data))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="No access token in Honda refresh response"):
            await c._refresh_access_token()

    # -- Lines 326-327: get_vehicles EU region
    @pytest.mark.asyncio
    async def test_get_vehicles_eu(self):
        c = self._make(region="EU")
        c._get = AsyncMock(return_value={"vehicles": [{"id": "v1"}]})
        result = await c.get_vehicles()
        assert result == [{"id": "v1"}]
        c._get.assert_awaited_with("/vehicles")

    # -- Lines 326-327: get_vehicles NA region
    @pytest.mark.asyncio
    async def test_get_vehicles_na(self):
        c = self._make(region="NA")
        c._get = AsyncMock(return_value={"vehicles": [{"id": "v2"}]})
        result = await c.get_vehicles()
        assert result == [{"id": "v2"}]
        c._get.assert_awaited_with("/v2/vehicles")

    # -- Lines 339-343: get_vehicle_status EU/NA
    @pytest.mark.asyncio
    async def test_get_vehicle_status_eu(self):
        c = self._make(region="EU")
        c._get = AsyncMock(return_value={"battery": 80})
        result = await c.get_vehicle_status("VIN1")
        c._get.assert_awaited_with(f"/vehicles/VIN1/status")

    @pytest.mark.asyncio
    async def test_get_vehicle_status_na(self):
        c = self._make(region="NA")
        c._get = AsyncMock(return_value={"battery": 90})
        result = await c.get_vehicle_status("VIN1")
        c._get.assert_awaited_with(f"/v2/vehicles/VIN1/status")

    # -- Lines 347-352: request_vehicle_data_sync EU/NA
    @pytest.mark.asyncio
    async def test_request_vehicle_data_sync_eu(self):
        c = self._make(region="EU")
        c._post = AsyncMock(return_value={"requestId": "R1"})
        result = await c.request_vehicle_data_sync("VIN1")
        assert c.last_request_id == "R1"
        c._post.assert_awaited_with(f"/vehicles/VIN1/refresh")

    @pytest.mark.asyncio
    async def test_request_vehicle_data_sync_na(self):
        c = self._make(region="NA")
        c._post = AsyncMock(return_value={"commandToken": "T1"})
        result = await c.request_vehicle_data_sync("VIN1")
        assert c.last_request_id == "T1"

    # -- Line 359: lock EU
    @pytest.mark.asyncio
    async def test_lock_eu(self):
        c = self._make(region="EU")
        c._post = AsyncMock(return_value={"requestId": "L1"})
        await c.lock("VIN1")
        c._post.assert_awaited_with(f"/vehicles/VIN1/lock")

    # -- Line 368: unlock EU
    @pytest.mark.asyncio
    async def test_unlock_eu(self):
        c = self._make(region="EU")
        c._post = AsyncMock(return_value={"requestId": "U1"})
        await c.unlock("VIN1")
        c._post.assert_awaited_with(f"/vehicles/VIN1/unlock")

    # -- Lines 393, 396: start_climate EU with defrost
    @pytest.mark.asyncio
    async def test_start_climate_eu_defrost(self):
        c = self._make(region="EU")
        c._post = AsyncMock(return_value={"requestId": "C1"})
        await c.start_climate("VIN1", temp=72, defrost=True)
        call_args = c._post.call_args
        assert call_args[0][0] == f"/vehicles/VIN1/climate/start"
        assert call_args[0][1]["defrost"] is True

    @pytest.mark.asyncio
    async def test_start_climate_na(self):
        c = self._make(region="NA")
        c._post = AsyncMock(return_value={"requestId": "C2"})
        await c.start_climate("VIN1", temp=72)
        c._post.assert_awaited()
        call_args = c._post.call_args
        assert "/v2/vehicles/VIN1/remoteStart" in call_args[0][0]

    # -- Line 405: stop_climate EU
    @pytest.mark.asyncio
    async def test_stop_climate_eu(self):
        c = self._make(region="EU")
        c._post = AsyncMock(return_value={"requestId": "S1"})
        await c.stop_climate("VIN1")
        c._post.assert_awaited_with(f"/vehicles/VIN1/climate/stop")

    # -- Line 416: start_charge EU
    @pytest.mark.asyncio
    async def test_start_charge_eu(self):
        c = self._make(region="EU")
        c._post = AsyncMock(return_value={"requestId": "CH1"})
        await c.start_charge("VIN1")
        c._post.assert_awaited_with(f"/vehicles/VIN1/charge/start")

    # -- Line 425: stop_charge EU
    @pytest.mark.asyncio
    async def test_stop_charge_eu(self):
        c = self._make(region="EU")
        c._post = AsyncMock(return_value={"requestId": "CH2"})
        await c.stop_charge("VIN1")
        c._post.assert_awaited_with(f"/vehicles/VIN1/charge/stop")

    # -- Lines 435-442: set_charge_limits EU/NA
    @pytest.mark.asyncio
    async def test_set_charge_limits_eu(self):
        c = self._make(region="EU")
        c._put = AsyncMock(return_value={})
        await c.set_charge_limits("VIN1", ac_limit=80, dc_limit=85)
        c._put.assert_awaited_with(f"/vehicles/VIN1/charge/settings", {"targetSoc": 80})

    @pytest.mark.asyncio
    async def test_set_charge_limits_na(self):
        c = self._make(region="NA")
        c._put = AsyncMock(return_value={})
        await c.set_charge_limits("VIN1", ac_limit=90, dc_limit=95)
        c._put.assert_awaited_with(f"/v2/vehicles/VIN1/charge/settings", {"targetSoc": 90})

    # -- Lines 454-467: check_action_status EU/NA/error
    @pytest.mark.asyncio
    async def test_check_action_status_eu_completed(self):
        c = self._make(region="EU")
        c.last_request_id = "R1"
        c._get = AsyncMock(return_value={"status": "COMPLETED"})
        result = await c.check_action_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_action_status_na_pending(self):
        c = self._make(region="NA")
        c.last_request_id = "R1"
        c._get = AsyncMock(return_value={"status": "PENDING"})
        result = await c.check_action_status("VIN1")
        assert result is False

    @pytest.mark.asyncio
    async def test_check_action_status_error(self):
        c = self._make(region="NA")
        c.last_request_id = "R1"
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        result = await c.check_action_status("VIN1")
        assert result is False

    # -- Login success and no access_token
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



# ── Adapter: Lifecycle & Discovery ──────────────────────────────

# Source: tests/test_providers_adapters.py
class TestHondaProvider:
    """Tests for the Honda Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.honda.adapter.HondaClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.honda.adapter import HondaProvider

            p = HondaProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "honda"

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
class TestHondaAdapter:
    def _make_provider(self):
        from providers.honda.adapter import HondaProvider
        p = HondaProvider.__new__(HondaProvider)
        p._client = AsyncMock()
        p._client.region = "NA"
        p._client._access_token = "tok"
        p._client._token_expiry = 0
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.honda.adapter import HondaProvider
        raw = {
            "status": {
                "evStatus": {
                    "batteryLevel": 85,
                    "chargingStatus": "CHARGING",
                    "plugStatus": "CONNECTED",
                    "remainingChargeTime": {"hours": 2, "minutes": 30},
                    "rangeElectric": 200,
                    "chargeLimit": 80,
                    "dcChargeLimit": 90,
                    "batteryPreconditioning": "ON",
                },
                "doorStatus": {
                    "frontLeft": "OPEN",
                    "frontRight": "Closed",
                    "rearLeft": "Closed",
                    "rearRight": "Closed",
                    "trunk": "Closed",
                    "hood": "Closed",
                    "locked": True,
                },
                "doorLockStatus": "LOCKED",
                "fuelRange": 300,
                "engineStatus": "RUNNING",
                "climateStatus": {"status": "ON", "targetTemperature": 72},
                "location": {"latitude": 34.0, "longitude": -118.0},
                "odometer": 50000,
                "battery12vLevel": 95,
                "tirePressureWarning": "WARNING",
                "lowFuelLight": "ON",
                "lastUpdated": "2025-01-01T00:00:00Z",
            }
        }
        result = HondaProvider._parse_status(raw)
        _assert_normalized(result)
        assert result["battery_percent"] == 85
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["charge_remaining_minutes"] == 150
        assert result["doors"]["front_left"] == 1
        assert result["doors_locked"] is True
        assert result["engine_on"] is True
        assert result["climate_on"] is True
        assert result["tire_pressure_warning"] is True
        assert result["low_fuel_light"] is True
        assert result["battery_preconditioning"] is True

    def test_parse_status_empty(self):
        from providers.honda.adapter import HondaProvider
        result = HondaProvider._parse_status({})
        _assert_normalized(result)
        assert result["battery_percent"] is None

    def test_parse_status_charge_time_int(self):
        from providers.honda.adapter import HondaProvider
        raw = {"status": {"evStatus": {"remainingChargeTime": 90}}}
        result = HondaProvider._parse_status(raw)
        assert result["charge_remaining_minutes"] == 90

    def test_deep_get(self):
        from providers.honda.adapter import _deep_get
        assert _deep_get(None, "a.b") is None
        assert _deep_get({"a": {"b": 1}}, "a.b") == 1
        assert _deep_get({"a": "str"}, "a.b") is None
        assert _deep_get({"a": {"b": None}}, "a.b") is None

    def test_door_state(self):
        from providers.honda.adapter import _door_state
        assert _door_state(None) == 0
        assert _door_state(True) == 1
        assert _door_state(False) == 0
        assert _door_state(1) == 1
        assert _door_state(0) == 0
        assert _door_state("OPEN") == 1
        assert _door_state("Closed") == 0

    def test_str_bool(self):
        from providers.honda.adapter import _str_bool
        assert _str_bool(None, ["true"]) is False
        assert _str_bool(True, ["true"]) is True
        assert _str_bool("1", ["1"]) is True
        assert _str_bool("no", ["yes"]) is False

    def test_km_to_miles(self):
        from providers.honda.adapter import _km_to_miles
        assert _km_to_miles(None) is None
        assert _km_to_miles("bad") is None
        assert _km_to_miles(100) == round(100 * 0.621371, 1)

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        p._client.lock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Honda lock failed"):
            await p.lock("VIN1")

        p._client.unlock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Honda unlock failed"):
            await p.unlock("VIN1")

        p._client.start_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Honda start climate failed"):
            await p.start_climate("VIN1")

        p._client.stop_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Honda stop climate failed"):
            await p.stop_climate("VIN1")

        p._client.start_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Honda start charge failed"):
            await p.start_charge("VIN1")

        p._client.stop_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Honda stop charge failed"):
            await p.stop_charge("VIN1")

        p._client.set_charge_limits.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Honda set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.request_vehicle_data_sync.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Failed to refresh Honda"):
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
class TestHondaProviderExtended:
    """Gap-fill tests for the Honda Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.honda.adapter.HondaClient") as MockClient:
            mock_client = MagicMock()
            mock_client.region = "NA"
            mock_client._access_token = "tok"
            mock_client._token_expiry = 9999999999
            MockClient.return_value = mock_client

            from providers.honda.adapter import HondaProvider

            p = HondaProvider(username="user", password="pass")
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
        with pytest.raises(AuthError, match="Honda authentication failed"):
            await provider._do_authenticate()

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "VIN123", "nickName": "My Civic", "modelName": "Civic", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "VIN123"
        assert vehicles[0].provider_type == "honda"

    @pytest.mark.asyncio
    async def test_get_vehicles_not_authenticated(self, provider):
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "status": {
                    "evStatus": {
                        "batteryLevel": 85,
                        "chargingStatus": "NOT_CHARGING",
                        "plugStatus": "DISCONNECTED",
                    },
                    "doorStatus": {},
                    "location": {"latitude": 34.0, "longitude": -118.2},
                    "climateStatus": {},
                    "odometer": 15000,
                }
            }
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 85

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

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False
        assert provider._client._access_token is None


# Source: tests/test_provider_adapters_extended.py
class TestHondaProviderDeepCoverage:
    """Deep coverage tests for the Honda Connect adapter."""

    @pytest.fixture
    def provider(self):
        with patch("providers.honda.adapter.HondaClient") as MockClient:
            mock_client = MagicMock()
            mock_client.region = "NA"
            mock_client._access_token = "tok"
            mock_client._token_expiry = 9999999999
            MockClient.return_value = mock_client

            from providers.honda.adapter import HondaProvider

            p = HondaProvider(username="user", password="pass")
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
        await provider.start_climate("VIN1", temp=75, defrost=True)
        provider._client.start_climate.assert_called_once_with(
            "VIN1", temp=75, defrost=True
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
    async def test_lock_exception_wraps_in_vehicle_api_error(self, provider):
        """lock() wraps generic Exception in VehicleApiError."""
        provider._client.lock = AsyncMock(side_effect=Exception("timeout"))
        with pytest.raises(VehicleApiError, match="Honda lock failed"):
            await provider.lock("VIN1")

    @pytest.mark.asyncio
    async def test_start_climate_not_authenticated(self, provider):
        """start_climate() raises AuthError when not authenticated."""
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.start_climate("VIN1")

    @pytest.mark.asyncio
    async def test_start_charge_not_authenticated(self, provider):
        """start_charge() raises AuthError when not authenticated."""
        provider._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.start_charge("VIN1")

    @pytest.mark.asyncio
    async def test_get_vehicle_status_exception(self, provider):
        """get_vehicle_status() wraps Exception in VehicleApiError."""
        provider._client.get_vehicle_status = AsyncMock(
            side_effect=Exception("API down")
        )
        with pytest.raises(VehicleApiError, match="Failed to get Honda vehicle status"):
            await provider.get_vehicle_status("VIN1")



# ── Adapter: Commands ───────────────────────────────────────────

# Source: tests/test_adapter_commands.py
class TestHondaProviderCommands:
    """Tests for HondaProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.honda.adapter import HondaProvider
        return _make_custom_provider(HondaProvider)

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
    async def test_set_charge_limits_success(self, provider):
        await provider.set_charge_limits(VID, ac=80, dc=90)
        provider._client.set_charge_limits.assert_awaited_once_with(
            VID, ac_limit=80, dc_limit=90
        )

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="Honda lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)


# Source: tests/test_provider_adapters_extended.py
class TestHondaAdapterCommands:
    """Tests for Honda adapter command methods and status parsing."""

    @pytest.fixture
    def adapter(self):
        with patch("providers.honda.adapter.HondaClient") as MockClient:
            mock_client = AsyncMock()
            mock_client.region = "NA"
            MockClient.return_value = mock_client

            from providers.honda.adapter import HondaProvider

            a = HondaProvider.__new__(HondaProvider)
            a._client = mock_client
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
        with pytest.raises(VehicleApiError, match="Honda lock failed"):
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
        with pytest.raises(VehicleApiError, match="Honda unlock failed"):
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
        with pytest.raises(VehicleApiError, match="Honda start climate failed"):
            await adapter.start_climate("VIN1")

    async def test_stop_climate_success(self, adapter):
        adapter._client.stop_climate = AsyncMock()
        await adapter.stop_climate("VIN1")
        adapter._client.stop_climate.assert_called_once_with("VIN1")

    async def test_stop_climate_not_authenticated(self, adapter):
        adapter._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await adapter.stop_climate("VIN1")

    async def test_stop_climate_error_wraps(self, adapter):
        adapter._client.stop_climate = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Honda stop climate failed"):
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
        with pytest.raises(VehicleApiError, match="Honda start charge failed"):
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
        with pytest.raises(VehicleApiError, match="Honda stop charge failed"):
            await adapter.stop_charge("VIN1")

    async def test_set_charge_limits_success(self, adapter):
        adapter._client.set_charge_limits = AsyncMock()
        await adapter.set_charge_limits("VIN1", ac=80, dc=90)
        adapter._client.set_charge_limits.assert_called_once_with("VIN1", ac_limit=80, dc_limit=90)

    async def test_set_charge_limits_not_authenticated(self, adapter):
        adapter._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await adapter.set_charge_limits("VIN1", ac=80, dc=90)

    async def test_set_charge_limits_error_wraps(self, adapter):
        adapter._client.set_charge_limits = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Honda set charge limits failed"):
            await adapter.set_charge_limits("VIN1", ac=80, dc=90)

    def test_parse_status_full(self):
        """_parse_status with Honda raw data returns normalized keys."""
        from providers.honda.adapter import HondaProvider

        raw = {
            "status": {
                "evStatus": {
                    "batteryLevel": 82,
                    "chargingStatus": "CHARGING",
                    "plugStatus": "CONNECTED",
                    "rangeElectric": 200,
                    "chargeLimit": 90,
                    "dcChargeLimit": 80,
                },
                "doorStatus": {
                    "frontLeft": "CLOSED",
                    "frontRight": "OPEN",
                    "rearLeft": "CLOSED",
                    "rearRight": "CLOSED",
                    "trunk": "CLOSED",
                    "hood": "CLOSED",
                },
                "doorLockStatus": "LOCKED",
                "engineStatus": "OFF",
                "climateStatus": {"status": "ON", "targetTemperature": 72},
                "location": {"latitude": 35.6, "longitude": 139.7},
                "odometer": 30000,
                "lastUpdated": "2026-02-20T12:00:00Z",
            }
        }
        status = HondaProvider._parse_status(raw)
        _assert_normalized_status(status)
        assert status["battery_percent"] == 82
        assert status["is_charging"] is True
        assert status["doors_locked"] is True
        assert status["doors"]["front_right"] == 1  # OPEN

    def test_parse_status_empty(self):
        from providers.honda.adapter import HondaProvider

        status = HondaProvider._parse_status({})
        _assert_normalized_status(status)



# ── Adapter: Status Parsing ─────────────────────────────────────

# Source: tests/test_adapter_deep_final.py
class TestHondaParseStatusDeep:
    def test_parse_and_helpers(self):
        from providers.honda.adapter import HondaProvider
        p = _make_custom(HondaProvider)
        assert hasattr(HondaProvider, '_parse_status')



# ── Adapter: Error Handling & Auth Guards ───────────────────────

# Source: tests/test_adapter_auth_guards.py
class TestHondaAuthGuardsAndPassthrough:

    @pytest.fixture
    def provider(self):
        from providers.honda.adapter import HondaProvider
        p = _make(HondaProvider)
        p._client.region = "NA"
        p._client._access_token = "tok"
        p._client._token_expiry = 0
        return p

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

    # Not-authenticated guards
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
class TestHondaHelperEdgeCases:
    """Lines 452-453: _safe_int exception branch."""

    def test_safe_int_error(self):
        from providers.honda.adapter import _safe_int
        assert _safe_int("bad") is None

