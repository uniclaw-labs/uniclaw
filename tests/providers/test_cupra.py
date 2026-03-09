"""Tests for the Cupra provider adapter and client.

Source: providers.cupra.adapter, providers.cupra.client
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
class TestCupraClient:
    """CUPRA-specific tests: multi-step VW OAuth2, refresh, commands."""

    @pytest.fixture
    def client(self):
        with patch("providers.cupra.client._build_ssl_context", return_value=MagicMock()):
            from providers.cupra.client import CupraClient
            c = CupraClient("user", "pass")
            c._last_request_time = 0
            return c

    @pytest.mark.asyncio
    async def test_login_implicit_flow(self, client):
        """Login via implicit flow sets tokens directly."""
        from providers.cupra.client import REDIRECT_URI
        # Mock at a higher level: set tokens as the implicit flow would
        init_resp = MockResponse(200, text='<input name="csrf" value="csrf-val">')
        init_resp.url = "https://identity.vwgroup.io/oidc/v1/authorize"
        login_resp = MockResponse(302, text="", headers={"Location": f"{REDIRECT_URI}#access_token=imp-tok&expires_in=3600"})
        # The redirect chain leads back to REDIRECT_URI with tokens
        redirect_resp = MockResponse(302, text="", headers={"Location": ""})
        session = make_multi_response_session([init_resp, login_resp, redirect_resp])
        client._session = session
        result = await client.login()
        assert client._access_token == "imp-tok"

    @pytest.mark.asyncio
    async def test_login_failure_401(self, client):
        """Login raises AuthError on 401."""
        init_resp = MockResponse(200, text='<html></html>')
        init_resp.url = "https://identity.vwgroup.io/oidc/v1/authorize"
        login_resp = MockResponse(401, text="Invalid")
        session = make_multi_response_session([init_resp, login_resp])
        client._session = session
        with pytest.raises(AuthError, match="CUPRA login failed"):
            await client.login()

    @pytest.mark.asyncio
    async def test_refresh_access_token_success(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(200, json_data={
            "access_token": "new-tok", "refresh_token": "new-ref", "expires_in": 3600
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
    async def test_refresh_access_token_failure(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(401, text="bad")
        client._session = session
        with pytest.raises(AuthError, match="token refresh failed"):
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
    async def test_ensure_token_valid(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        await client._ensure_token()

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={"vehicles": [{"vin": "CUP1"}]})
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_get_vehicles_list_response(self, client):
        """get_vehicles handles list response (no wrapper dict)."""
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data=[{"vin": "CUP1"}])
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
    async def test_set_charge_limits(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        client._last_request_time = 0
        session = make_mock_session(200, json_data={})
        client._session = session
        await client.set_charge_limits("VIN1", ac_limit=80)

    @pytest.mark.asyncio
    async def test_check_action_status_no_pending(self, client):
        client.last_request_id = None
        result = await client.check_action_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_handle_response_api_error_in_body(self, client):
        """API-level error key triggers VehicleApiError."""
        resp = MockResponse(200, json_data={"error": "some_error", "error_description": "bad stuff"})
        with pytest.raises(VehicleApiError, match="bad stuff"):
            await client._handle_response(resp)

    @pytest.mark.asyncio
    async def test_handle_response_auth_error_in_body(self, client):
        """API-level auth error triggers AuthError."""
        resp = MockResponse(200, json_data={"error": "token_expired", "error_description": "auth token expired"})
        with pytest.raises(AuthError, match="auth"):
            await client._handle_response(resp)


# Source: tests/test_client_deep_1.py
class TestCupraClient_ClientDeep1:
    """Tests for providers.cupra.client.CupraClient."""

    def _make(self):
        from providers.cupra.client import CupraClient
        c = _make_client(CupraClient)
        c.username = "user"
        c.password = "pass"
        c.vehicles = []
        c.last_request_id = None
        c._id_token = None
        return c

    # -- Lines 51-52: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.cupra.client import _build_ssl_context
        ctx = _build_ssl_context()
        # With patch, returns our mock
        assert ctx is _mock_ssl

    # -- Line 97: _throttle (sleep branch when elapsed < interval)
    @pytest.mark.asyncio
    async def test_throttle_sleeps(self):
        c = self._make()
        c._last_request_time = time.monotonic()  # just now
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await c._throttle()
            mock_sleep.assert_called_once()

    # -- Lines 118-125: _ensure_token refresh then fallback to login
    @pytest.mark.asyncio
    async def test_ensure_token_refresh_path(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = "rtok"
        c._refresh_access_token = AsyncMock()
        await c._ensure_token()
        c._refresh_access_token.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_ensure_token_refresh_fails_then_login(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = "rtok"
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

    # -- Lines 152-153: _request wraps ClientError as VehicleApiError
    @pytest.mark.asyncio
    async def test_request_network_error(self):
        import aiohttp
        c = self._make()
        c._ensure_token = AsyncMock()
        c._throttle = AsyncMock()
        mock_session = MagicMock()
        mock_session.request = MagicMock(side_effect=aiohttp.ClientError("conn fail"))
        c._session = mock_session
        c._ensure_session = AsyncMock(return_value=mock_session)
        with pytest.raises(VehicleApiError, match="CUPRA network error"):
            await c._request("GET", "/test")

    # -- Line 175: _handle_response 403
    @pytest.mark.asyncio
    async def test_handle_response_403(self):
        c = self._make()
        resp = MockResponse(403, text="Forbidden")
        with pytest.raises(AuthError, match="CUPRA access denied"):
            await c._handle_response(resp)

    # -- Line 177: _handle_response 204 returns {}
    @pytest.mark.asyncio
    async def test_handle_response_204(self):
        c = self._make()
        resp = MockResponse(204, text="")
        result = await c._handle_response(resp)
        assert result == {}

    # -- Lines 188-189: _handle_response non-JSON body
    @pytest.mark.asyncio
    async def test_handle_response_non_json(self):
        c = self._make()
        resp = MockResponse(200, text="<html>not json</html>")
        with pytest.raises(VehicleApiError, match="Non-JSON response"):
            await c._handle_response(resp)

    # -- Lines 252-254, 256-261: login step 1 — parse relayState, hmac from HTML
    @pytest.mark.asyncio
    async def test_login_parses_csrf_relay_hmac(self):
        """Login step 1 extracts csrf, relayState, hmac from form HTML."""
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None

        form_html = (
            '<input name="csrf" value="CSRF123"/>\n'
            '<input name="relayState" value="RS456"/>\n'
            '<input name="hmac" value="HMAC789"/>'
        )

        # Step 1: GET authorize returns form HTML
        step1 = MockResponse(200, text=form_html, headers={"Location": ""})
        # Step 2: POST login returns redirect with code in fragment
        redirect_uri = "cupra://identity-kit/login#code=AUTH_CODE&id_token=IDT&access_token=AT&expires_in=3600"
        step2 = MockResponse(302, text="", headers={"Location": redirect_uri})

        session = make_multi_response_session([step1, step2])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        result = await c.login()
        # The implicit flow path — access token from fragment
        assert c._access_token == "AT"

    # -- Line 297: login step 2 network error
    @pytest.mark.asyncio
    async def test_login_step2_network_error(self):
        import aiohttp
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None

        step1 = MockResponse(200, text="<html></html>")

        session = MagicMock()
        call_count = 0

        def side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return step1
            raise aiohttp.ClientError("network fail")

        for method_name in ("get", "post", "put", "request"):
            getattr(session, method_name).side_effect = side_effect

        session.close = AsyncMock()
        session.closed = False

        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        with pytest.raises(AuthError, match="CUPRA login network error"):
            await c.login()

    # -- Line 306: redirect loop — empty URL breaks
    @pytest.mark.asyncio
    async def test_login_empty_redirect_url(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None

        step1 = MockResponse(200, text="<html></html>")
        # Step 2 returns empty Location — no redirect
        step2 = MockResponse(302, text="", headers={"Location": ""})

        session = make_multi_response_session([step1, step2])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        with pytest.raises(AuthError, match="Failed to obtain authorization code"):
            await c.login()

    # -- Line 322: login sets _id_token from fragment
    @pytest.mark.asyncio
    async def test_login_sets_id_token_from_fragment(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        c._id_token = None

        form_html = '<input name="csrf" value="C"/>'
        step1 = MockResponse(200, text=form_html)
        redirect_uri = "cupra://identity-kit/login#code=CODE1&id_token=MY_ID_TOKEN&access_token=ATOK&expires_in=7200"
        step2 = MockResponse(302, text="", headers={"Location": redirect_uri})

        session = make_multi_response_session([step1, step2])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        await c.login()
        assert c._id_token == "MY_ID_TOKEN"

    # -- Lines 333-341: redirect loop follows Location headers
    @pytest.mark.asyncio
    async def test_login_follows_redirect_chain(self):
        """Redirect loop follows chain of Location headers until redirect_uri."""
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        c._id_token = None

        step1 = MockResponse(200, text="<html></html>")
        # Step 2: POST login returns redirect to an intermediate URL
        step2 = MockResponse(302, text="", headers={"Location": "https://mid.example.com/step1"})
        # Step 3: Following intermediate redirect goes to another
        step3 = MockResponse(302, text="", headers={"Location": "https://mid.example.com/step2"})
        # Step 4: Final redirect to the cupra:// URI with code
        final_uri = "cupra://identity-kit/login?code=FINAL_CODE"
        step4 = MockResponse(302, text="", headers={"Location": final_uri})
        # Step 5: Token exchange returns tokens
        token_resp = MockResponse(200, text=json.dumps({
            "access_token": "FINAL_AT",
            "refresh_token": "FINAL_RT",
            "id_token": "FINAL_IDT",
            "expires_in": 3600,
        }))

        session = make_multi_response_session([step1, step2, step3, step4, token_resp])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        result = await c.login()
        assert c._access_token == "FINAL_AT"
        assert c._refresh_token == "FINAL_RT"

    # -- Lines 333-341: redirect loop ClientError breaks out
    @pytest.mark.asyncio
    async def test_login_redirect_client_error_breaks(self):
        import aiohttp
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None

        step1 = MockResponse(200, text="<html></html>")
        step2 = MockResponse(302, text="", headers={"Location": "https://redirect.example.com/step"})

        call_count = 0

        session = MagicMock()

        def side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                return [step1, step2][call_count - 1]
            raise aiohttp.ClientError("redirect fail")

        for method_name in ("get", "post", "put", "request"):
            getattr(session, method_name).side_effect = side_effect
        session.close = AsyncMock()
        session.closed = False

        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        # No auth code obtained, no token either
        with pytest.raises(AuthError, match="Failed to obtain authorization code"):
            await c.login()

    # -- Lines 349-395: token exchange path (no implicit token)
    @pytest.mark.asyncio
    async def test_login_token_exchange_success(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None
        c._id_token = None

        step1 = MockResponse(200, text="<html></html>")
        # Redirect to cupra:// with code only (no access_token in fragment)
        redirect_uri = "cupra://identity-kit/login?code=AUTH_CODE"
        step2 = MockResponse(302, text="", headers={"Location": redirect_uri})
        # Token exchange response
        token_data = {
            "access_token": "EXCHANGED_AT",
            "refresh_token": "EXCHANGED_RT",
            "id_token": "EXCHANGED_IDT",
            "expires_in": 1800,
        }
        step3 = MockResponse(200, text=json.dumps(token_data))

        session = make_multi_response_session([step1, step2, step3])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        result = await c.login()
        assert c._access_token == "EXCHANGED_AT"
        assert c._refresh_token == "EXCHANGED_RT"
        assert result["access_token"] == "EXCHANGED_AT"

    # -- Lines 349-352: no auth_code raises AuthError
    @pytest.mark.asyncio
    async def test_login_no_auth_code_error(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None

        step1 = MockResponse(200, text="<html></html>")
        # Redirect to cupra:// but no code param
        redirect_uri = "cupra://identity-kit/login"
        step2 = MockResponse(302, text="", headers={"Location": redirect_uri})

        session = make_multi_response_session([step1, step2])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        with pytest.raises(AuthError, match="Failed to obtain authorization code"):
            await c.login()

    # -- Token exchange: HTTP error
    @pytest.mark.asyncio
    async def test_login_token_exchange_http_error(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None

        step1 = MockResponse(200, text="<html></html>")
        redirect_uri = "cupra://identity-kit/login?code=AUTH_CODE"
        step2 = MockResponse(302, text="", headers={"Location": redirect_uri})
        step3 = MockResponse(400, text="Bad Request")

        session = make_multi_response_session([step1, step2, step3])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        with pytest.raises(AuthError, match="CUPRA token exchange failed"):
            await c.login()

    # -- Token exchange: non-JSON response
    @pytest.mark.asyncio
    async def test_login_token_exchange_non_json(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None

        step1 = MockResponse(200, text="<html></html>")
        redirect_uri = "cupra://identity-kit/login?code=AUTH_CODE"
        step2 = MockResponse(302, text="", headers={"Location": redirect_uri})
        step3 = MockResponse(200, text="<not json>")

        session = make_multi_response_session([step1, step2, step3])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        with pytest.raises(AuthError, match="Non-JSON token response"):
            await c.login()

    # -- Token exchange: network error
    @pytest.mark.asyncio
    async def test_login_token_exchange_network_error(self):
        import aiohttp
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None

        step1 = MockResponse(200, text="<html></html>")
        redirect_uri = "cupra://identity-kit/login?code=AUTH_CODE"
        step2 = MockResponse(302, text="", headers={"Location": redirect_uri})

        call_count = 0
        session = MagicMock()

        def side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return step1
            if call_count == 2:
                return step2
            raise aiohttp.ClientError("token exchange fail")

        for method_name in ("get", "post", "put", "request"):
            getattr(session, method_name).side_effect = side_effect
        session.close = AsyncMock()
        session.closed = False

        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        with pytest.raises(AuthError, match="CUPRA token exchange network error"):
            await c.login()

    # -- Token exchange: no access_token in response
    @pytest.mark.asyncio
    async def test_login_token_exchange_no_access_token(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None

        step1 = MockResponse(200, text="<html></html>")
        redirect_uri = "cupra://identity-kit/login?code=AUTH_CODE"
        step2 = MockResponse(302, text="", headers={"Location": redirect_uri})
        step3 = MockResponse(200, text=json.dumps({"refresh_token": "rt"}))

        session = make_multi_response_session([step1, step2, step3])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        with pytest.raises(AuthError, match="No access token in CUPRA token response"):
            await c.login()

    # -- Line 428: _refresh_access_token network error
    @pytest.mark.asyncio
    async def test_refresh_access_token_network_error(self):
        import aiohttp
        c = self._make()
        session = MagicMock()
        for m in ("get", "post", "put", "request"):
            getattr(session, m).side_effect = aiohttp.ClientError("fail")
        session.close = AsyncMock()
        session.closed = False
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        with pytest.raises(AuthError, match="CUPRA token refresh network error"):
            await c._refresh_access_token()

    # -- Line 436: refresh sets _id_token
    @pytest.mark.asyncio
    async def test_refresh_access_token_updates_id_token(self):
        c = self._make()
        c._id_token = "old"
        token_data = {
            "access_token": "new_at",
            "refresh_token": "new_rt",
            "id_token": "new_idt",
            "expires_in": 3600,
        }
        session = make_mock_session(200, text=json.dumps(token_data))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        await c._refresh_access_token()
        assert c._id_token == "new_idt"
        assert c._access_token == "new_at"

    # -- Line 441: refresh no access_token raises
    @pytest.mark.asyncio
    async def test_refresh_access_token_no_access_token(self):
        c = self._make()
        token_data = {"refresh_token": "rt", "expires_in": 3600}
        session = make_mock_session(200, text=json.dumps(token_data))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        with pytest.raises(AuthError, match="No access token in CUPRA refresh response"):
            await c._refresh_access_token()

    # -- Line 472: get_vehicles returns empty for unknown type
    @pytest.mark.asyncio
    async def test_get_vehicles_non_list_non_dict(self):
        c = self._make()
        c._get = AsyncMock(return_value="unexpected")
        result = await c.get_vehicles()
        assert result == []

    # -- Lines 483-484: get_vehicle_status
    @pytest.mark.asyncio
    async def test_get_vehicle_status(self):
        c = self._make()
        c._get = AsyncMock(return_value={"battery": 80})
        result = await c.get_vehicle_status("VIN1")
        assert result == {"battery": 80}

    # -- Lines 491-495: get_vehicle_position error returns {}
    @pytest.mark.asyncio
    async def test_get_vehicle_position_error(self):
        c = self._make()
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        result = await c.get_vehicle_position("VIN1")
        assert result == {}

    @pytest.mark.asyncio
    async def test_get_vehicle_position_success(self):
        c = self._make()
        c._get = AsyncMock(return_value={"lat": 1.0, "lon": 2.0})
        result = await c.get_vehicle_position("VIN1")
        assert result == {"lat": 1.0, "lon": 2.0}

    # -- Lines 502-504: request_vehicle_data_sync
    @pytest.mark.asyncio
    async def test_request_vehicle_data_sync(self):
        c = self._make()
        c._post = AsyncMock(return_value={"requestId": "REQ1"})
        result = await c.request_vehicle_data_sync("VIN1")
        assert c.last_request_id == "REQ1"

    # -- Line 545: start_climate with defrost=True
    @pytest.mark.asyncio
    async def test_start_climate_with_defrost(self):
        c = self._make()
        c._post = AsyncMock(return_value={"requestId": "C1"})
        result = await c.start_climate("VIN1", temp=72, defrost=True)
        call_body = c._post.call_args[0][1]
        assert call_body["defrost"] is True
        assert c.last_request_id == "C1"

    # -- Lines 606-613: check_action_status
    @pytest.mark.asyncio
    async def test_check_action_status_completed(self):
        c = self._make()
        c.last_request_id = "REQ1"
        c._get = AsyncMock(return_value={"status": "COMPLETED"})
        result = await c.check_action_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_action_status_pending(self):
        c = self._make()
        c.last_request_id = "REQ1"
        c._get = AsyncMock(return_value={"status": "PENDING"})
        result = await c.check_action_status("VIN1")
        assert result is False

    @pytest.mark.asyncio
    async def test_check_action_status_error(self):
        c = self._make()
        c.last_request_id = "REQ1"
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        result = await c.check_action_status("VIN1")
        assert result is False

    # -- Login step 2: 401 error
    @pytest.mark.asyncio
    async def test_login_step2_401(self):
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None

        step1 = MockResponse(200, text="<html></html>")
        step2 = MockResponse(401, text="Unauthorized")

        session = make_multi_response_session([step1, step2])
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        with pytest.raises(AuthError, match="CUPRA login failed"):
            await c.login()

    # -- _handle_response: API-level error with auth keyword
    @pytest.mark.asyncio
    async def test_handle_response_api_error_auth_keyword(self):
        c = self._make()
        error_data = {"error": "invalid_token", "error_description": "Token expired auth"}
        resp = MockResponse(200, json_data=error_data)
        with pytest.raises(AuthError, match="CUPRA auth error"):
            await c._handle_response(resp)

    # -- _handle_response: API-level error without auth keyword
    @pytest.mark.asyncio
    async def test_handle_response_api_error_non_auth(self):
        c = self._make()
        error_data = {"error": "server_error", "error_description": "Internal server error"}
        resp = MockResponse(200, json_data=error_data)
        with pytest.raises(VehicleApiError, match="CUPRA API error"):
            await c._handle_response(resp)

    # -- Login step 1 network error (line 260-261)
    @pytest.mark.asyncio
    async def test_login_step1_network_error(self):
        import aiohttp
        c = self._make()
        c._access_token = None
        c._token_expiry = 0
        c._refresh_token = None

        session = MagicMock()
        for m in ("get", "post", "put", "request"):
            getattr(session, m).side_effect = aiohttp.ClientError("init fail")
        session.close = AsyncMock()
        session.closed = False
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)

        with pytest.raises(AuthError, match="CUPRA auth init network error"):
            await c.login()



# ── Adapter: Lifecycle & Discovery ──────────────────────────────

# Source: tests/test_providers_adapters.py
class TestCupraProvider:
    """Tests for the CUPRA / SEAT Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.cupra.adapter.CupraClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.cupra.adapter import CupraProvider

            p = CupraProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "cupra"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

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
class TestCupraAdapter:
    def _make_provider(self):
        from providers.cupra.adapter import CupraProvider
        p = CupraProvider.__new__(CupraProvider)
        p._client = AsyncMock()
        p._client._access_token = "tok"
        p._client._token_expiry = 0
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.cupra.adapter import CupraProvider
        status = {
            "vehicleStatus": {
                "batteryStatus": {
                    "currentSOC_pct": 80,
                    "chargingState": "CHARGING",
                    "plugState": "CONNECTED",
                    "remainingChargingTimeToComplete_min": 60,
                    "cruisingRangeElectric_km": 200,
                },
                "fuelRange_km": 300,
                "chargeSettings": {
                    "targetSOC_pct": 80,
                    "targetSOC_pct_dc": 90,
                },
                "doorStatus": {
                    "frontLeft": "OPEN",
                    "frontRight": "Closed",
                    "rearLeft": "Closed",
                    "rearRight": "Closed",
                    "trunk": "Closed",
                    "hood": "Closed",
                },
                "lockStatus": {"lockState": "LOCKED"},
                "climatisationStatus": {
                    "climatisationState": "HEATING",
                    "targetTemperature": 215,
                },
                "odometer_km": 50000,
                "engineStatus": "RUNNING",
                "tirePressure": {
                    "frontLeft": {"warning": True},
                },
                "batteryVoltage": 12,
                "fuelLevel": 5,
                "carCapturedTimestamp": "2025-01-01T00:00:00Z",
            },
        }
        position = {"lat": 48.0, "longitude": 11.5}
        result = CupraProvider._parse_status(status, position)
        _assert_normalized(result)
        assert result["battery_percent"] == 80
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["doors"]["front_left"] == 1
        assert result["doors_locked"] is True
        assert result["climate_on"] is True
        assert result["climate_temp"] is not None  # 215 deci-celsius converted
        assert result["engine_on"] is True
        assert result["tire_pressure_warning"] is True
        assert result["low_fuel_light"] is True

    def test_parse_status_empty(self):
        from providers.cupra.adapter import CupraProvider
        result = CupraProvider._parse_status({}, {})
        _assert_normalized(result)

    def test_parse_status_lock_status_string(self):
        from providers.cupra.adapter import CupraProvider
        status = {"vehicleStatus": {"lockStatus": "LOCKED"}}
        result = CupraProvider._parse_status(status, {})
        assert result["doors_locked"] is True

    def test_parse_status_lock_status_other(self):
        from providers.cupra.adapter import CupraProvider
        status = {"vehicleStatus": {"lockStatus": 123}}
        result = CupraProvider._parse_status(status, {})
        assert result["doors_locked"] is False

    def test_parse_status_doors_not_dict(self):
        from providers.cupra.adapter import CupraProvider
        status = {"vehicleStatus": {"doorStatus": "unknown"}}
        result = CupraProvider._parse_status(status, {})
        assert result["doors"]["front_left"] == 0

    def test_parse_status_temp_celsius(self):
        """Test temperature < 100 means actual Celsius."""
        from providers.cupra.adapter import CupraProvider
        status = {"vehicleStatus": {"climatisationStatus": {"targetTemperature": 22}}}
        result = CupraProvider._parse_status(status, {})
        # 22C -> ~72F
        assert result["climate_temp"] == round(22 * 9 / 5 + 32)

    def test_parse_status_tire_warning_string(self):
        from providers.cupra.adapter import CupraProvider
        status = {"vehicleStatus": {"tirePressure": {"fl": "LOW"}}}
        result = CupraProvider._parse_status(status, {})
        assert result["tire_pressure_warning"] is True

    def test_parse_status_ev_only_range(self):
        from providers.cupra.adapter import CupraProvider
        status = {"vehicleStatus": {"batteryStatus": {"cruisingRangeElectric_km": 200}}}
        result = CupraProvider._parse_status(status, {})
        assert result["ev_range_miles"] is not None
        assert result["total_range_miles"] == result["ev_range_miles"]

    def test_parse_status_fuel_only_range(self):
        from providers.cupra.adapter import CupraProvider
        status = {"vehicleStatus": {"fuelRange_km": 300}}
        result = CupraProvider._parse_status(status, {})
        assert result["fuel_range_miles"] is not None
        assert result["total_range_miles"] == result["fuel_range_miles"]

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        p._client.lock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="CUPRA lock failed"):
            await p.lock("VIN1")

        p._client.unlock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="CUPRA unlock failed"):
            await p.unlock("VIN1")

        p._client.start_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="CUPRA start climate failed"):
            await p.start_climate("VIN1")

        p._client.stop_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="CUPRA stop climate failed"):
            await p.stop_climate("VIN1")

        p._client.start_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="CUPRA start charge failed"):
            await p.start_charge("VIN1")

        p._client.stop_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="CUPRA stop charge failed"):
            await p.stop_charge("VIN1")

        p._client.set_charge_limits.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="CUPRA set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.request_vehicle_data_sync.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Failed to refresh CUPRA"):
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
class TestCupraProviderExtended:
    """Gap-fill tests for the CUPRA / SEAT Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.cupra.adapter.CupraClient") as MockClient:
            mock_client = MagicMock()
            mock_client._access_token = "tok"
            mock_client._token_expiry = 9999999999
            MockClient.return_value = mock_client

            from providers.cupra.adapter import CupraProvider

            p = CupraProvider(username="user", password="pass")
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
        with pytest.raises(AuthError, match="CUPRA authentication failed"):
            await provider._do_authenticate()

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "VIN123", "nickname": "My Born", "modelName": "Born", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "VIN123"
        assert vehicles[0].provider_type == "cupra"

    @pytest.mark.asyncio
    async def test_get_vehicles_not_authenticated(self, provider):
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "vehicleStatus": {
                    "batteryStatus": {
                        "currentSOC_pct": 65,
                        "chargingState": "CHARGING",
                        "plugState": "CONNECTED",
                        "cruisingRangeElectric_km": 200,
                    },
                    "doorStatus": {
                        "frontLeft": "CLOSED",
                        "frontRight": "CLOSED",
                        "rearLeft": "CLOSED",
                        "rearRight": "CLOSED",
                        "trunk": "CLOSED",
                        "hood": "CLOSED",
                    },
                    "lockStatus": {"lockState": "LOCKED"},
                    "carCapturedTimestamp": "2024-01-01T00:00:00",
                }
            }
        )
        provider._client.get_vehicle_position = AsyncMock(
            return_value={"lat": 48.2, "lng": 16.3}
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 65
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
        assert "login_error" in status
        assert status["otp_pending"] is False

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False
        assert provider._client._access_token is None



# ── Adapter: Commands ───────────────────────────────────────────

# Source: tests/test_adapter_commands.py
class TestCupraProviderCommands:
    """Tests for CupraProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.cupra.adapter import CupraProvider
        return _make_custom_provider(CupraProvider)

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
        await provider.start_climate(VID, temp=70, defrost=True)
        provider._client.start_climate.assert_awaited_once_with(
            VID, temp=70, defrost=True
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
        with pytest.raises(VehicleApiError, match="CUPRA lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {}
        provider._client.get_vehicle_position.return_value = {}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)


# Source: tests/test_provider_adapters_extended.py
class TestCupraAdapterCommands:
    """Tests for CUPRA adapter command methods and status parsing."""

    @pytest.fixture
    def adapter(self):
        with patch("providers.cupra.adapter.CupraClient") as MockClient:
            mock_client = AsyncMock()
            MockClient.return_value = mock_client

            from providers.cupra.adapter import CupraProvider

            a = CupraProvider.__new__(CupraProvider)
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
        adapter._client.lock = AsyncMock(side_effect=RuntimeError("network"))
        with pytest.raises(VehicleApiError, match="CUPRA lock failed"):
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
        with pytest.raises(VehicleApiError, match="CUPRA unlock failed"):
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
        adapter._client.start_climate = AsyncMock(side_effect=RuntimeError("cold"))
        with pytest.raises(VehicleApiError, match="CUPRA start climate failed"):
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
        with pytest.raises(VehicleApiError, match="CUPRA stop climate failed"):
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
        with pytest.raises(VehicleApiError, match="CUPRA start charge failed"):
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
        with pytest.raises(VehicleApiError, match="CUPRA stop charge failed"):
            await adapter.stop_charge("VIN1")

    async def test_set_charge_limits_success(self, adapter):
        adapter._client.set_charge_limits = AsyncMock()
        await adapter.set_charge_limits("VIN1", ac=80, dc=90)
        adapter._client.set_charge_limits.assert_called_once_with("VIN1", ac_limit=80, dc_limit=90)

    async def test_set_charge_limits_not_authenticated(self, adapter):
        adapter._authenticated = False
        with pytest.raises(AuthError, match="Not authenticated"):
            await adapter.set_charge_limits("VIN1", ac=80, dc=90)

    def test_parse_status_normalized(self):
        """_parse_status returns all expected normalized keys."""
        from providers.cupra.adapter import CupraProvider

        raw_status = {
            "vehicleStatus": {
                "batteryStatus": {"currentSOC_pct": 75, "chargingState": "CHARGING", "plugState": "CONNECTED"},
                "doorStatus": {"frontLeft": "CLOSED", "frontRight": "CLOSED", "rearLeft": "CLOSED",
                               "rearRight": "CLOSED", "trunk": "CLOSED", "hood": "CLOSED"},
                "lockStatus": {"lockState": "LOCKED"},
                "climatisationStatus": {"climatisationState": "OFF"},
                "carCapturedTimestamp": "2026-02-20T12:00:00Z",
            }
        }
        status = CupraProvider._parse_status(raw_status, {})
        _assert_normalized_status(status)
        assert status["is_charging"] is True
        assert status["is_plugged_in"] is True

    def test_parse_status_empty_data(self):
        """_parse_status handles empty input gracefully."""
        from providers.cupra.adapter import CupraProvider

        status = CupraProvider._parse_status({}, {})
        _assert_normalized_status(status)



# ── Adapter: Status Parsing ─────────────────────────────────────

# Source: tests/test_adapter_deep_final.py
class TestCupraParseStatusDeep:
    def test_parse_and_helpers(self):
        from providers.cupra.adapter import CupraProvider
        p = _make_custom(CupraProvider)
        assert hasattr(CupraProvider, '_parse_status')



# ── Adapter: Error Handling & Auth Guards ───────────────────────

# Source: tests/test_adapter_auth_guards.py
class TestCupraAuthGuardsAndPassthrough:

    @pytest.fixture
    def provider(self):
        from providers.cupra.adapter import CupraProvider
        p = _make(CupraProvider)
        p._client._access_token = "tok"
        p._client._token_expiry = 0
        return p

    # Lines 141-142: inner try for position fetch
    @pytest.mark.asyncio
    async def test_get_vehicle_status_position_fails(self, provider):
        provider._client.get_vehicle_status = AsyncMock(return_value={})
        provider._client.get_vehicle_position = AsyncMock(
            side_effect=RuntimeError("no pos")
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
class TestCupraHelperEdgeCases:
    """Lines 501-502, 508-509, 524, 526: helpers."""

    def test_safe_int_error(self):
        from providers.cupra.adapter import _safe_int
        assert _safe_int("bad") is None

    def test_safe_float_error(self):
        from providers.cupra.adapter import _safe_float
        assert _safe_float("bad") is None

    def test_door_state_bool_true(self):
        from providers.cupra.adapter import _door_state
        assert _door_state(True) == 1

    def test_door_state_int_nonzero(self):
        from providers.cupra.adapter import _door_state
        assert _door_state(1) == 1

    def test_door_state_int_zero(self):
        from providers.cupra.adapter import _door_state
        assert _door_state(0) == 0

