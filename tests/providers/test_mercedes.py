"""Tests for the Mercedes provider adapter and client.

Source: providers.mercedes.adapter, providers.mercedes.client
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
class TestMercedesClient:
    """Mercedes-specific tests."""

    @pytest.fixture
    def client(self):
        with patch("providers.mercedes.client._build_ssl_context", return_value=MagicMock()):
            from providers.mercedes.client import MercedesClient
            return MercedesClient(
                client_id="cid", client_secret="csec",
                access_token="at", refresh_token="rt"
            )

    def test_initial_tokens(self, client):
        assert client._access_token == "at"
        assert client._refresh_token == "rt"

    @pytest.mark.asyncio
    async def test_refresh_auth_success(self, client):
        session = make_mock_session(200, json_data={
            "access_token": "new-at", "refresh_token": "new-rt", "expires_in": 3600
        })
        client._session = session
        result = await client.refresh_auth()
        assert result is True
        assert client._access_token == "new-at"

    @pytest.mark.asyncio
    async def test_refresh_auth_no_refresh_token(self, client):
        client._refresh_token = None
        result = await client.refresh_auth()
        assert result is False

    @pytest.mark.asyncio
    async def test_refresh_auth_failure(self, client):
        client._refresh_token = "rt"
        session = make_mock_session(401, text="expired")
        client._session = session
        result = await client.refresh_auth()
        assert result is False

    def test_auth_headers(self, client):
        headers = client._auth_headers()
        assert "Authorization" in headers
        assert "Bearer at" in headers["Authorization"]


# Source: tests/test_custom_clients.py
class TestMercedesClientExtended:
    """Extended Mercedes tests for auth code, commands, status endpoints."""

    @pytest.fixture
    def client(self):
        with patch("providers.mercedes.client._build_ssl_context", return_value=MagicMock()):
            from providers.mercedes.client import MercedesClient
            return MercedesClient(client_id="cid", client_secret="csec", access_token="at", refresh_token="rt")

    def test_get_authorization_url(self, client):
        url = client.get_authorization_url(state="test-state")
        assert "response_type=code" in url
        assert "state=test-state" in url

    def test_get_authorization_url_no_state(self, client):
        url = client.get_authorization_url()
        assert "state" not in url

    @pytest.mark.asyncio
    async def test_exchange_auth_code_success(self, client):
        session = make_mock_session(200, json_data={
            "access_token": "ex-tok", "refresh_token": "ex-ref", "expires_in": 3600
        })
        client._session = session
        result = await client.exchange_auth_code("AUTH_CODE")
        assert result is True
        assert client._access_token == "ex-tok"

    @pytest.mark.asyncio
    async def test_exchange_auth_code_failure(self, client):
        session = make_mock_session(400, text="bad code")
        client._session = session
        with pytest.raises(AuthError, match="token exchange failed"):
            await client.exchange_auth_code("BAD_CODE")

    @pytest.mark.asyncio
    async def test_exchange_auth_code_no_token(self, client):
        session = make_mock_session(200, json_data={"refresh_token": "rt"})
        client._session = session
        with pytest.raises(AuthError, match="did not return an access token"):
            await client.exchange_auth_code("CODE")

    def test_is_token_valid(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        assert client.is_token_valid is True
        client._token_expiry = time.time() - 10
        assert client.is_token_valid is False

    @pytest.mark.asyncio
    async def test_ensure_auth_raises_when_refresh_fails(self, client):
        client._access_token = None
        client._refresh_token = None
        with pytest.raises(AuthError, match="Re-authorization required"):
            await client._ensure_auth()

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"vehicles": [{"id": "mb1", "vin": "MB_VIN"}]})
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_get_electric_vehicle_status(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"soc": {"value": 80}})
        client._session = session
        result = await client.get_electric_vehicle_status("VIN1")
        assert "soc" in result

    @pytest.mark.asyncio
    async def test_lock(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"id": "cmd-1"})
        client._session = session
        await client.lock("VIN1")
        assert client.last_command_id == "cmd-1"

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"id": "cmd-2"})
        client._session = session
        await client.unlock("VIN1")
        assert client.last_command_id == "cmd-2"

    @pytest.mark.asyncio
    async def test_start_precondition(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"id": "cmd-3"})
        client._session = session
        await client.start_precondition("VIN1")

    @pytest.mark.asyncio
    async def test_stop_precondition(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"id": "cmd-4"})
        client._session = session
        await client.stop_precondition("VIN1")

    @pytest.mark.asyncio
    async def test_configure_precondition(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={})
        client._session = session
        await client.configure_precondition("VIN1", temp_celsius=22.5)

    @pytest.mark.asyncio
    async def test_start_charge(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"id": "cmd-5"})
        client._session = session
        await client.start_charge("VIN1")

    @pytest.mark.asyncio
    async def test_stop_charge(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"id": "cmd-6"})
        client._session = session
        await client.stop_charge("VIN1")

    @pytest.mark.asyncio
    async def test_set_charge_limit(self, client):
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={})
        client._session = session
        await client.set_charge_limit("VIN1", limit_percent=80)

    @pytest.mark.asyncio
    async def test_check_command_status_no_command(self, client):
        client.last_command_id = None
        result = await client.check_command_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_command_status_completed(self, client):
        client.last_command_id = "cmd-1"
        client._ensure_auth = AsyncMock()
        session = make_mock_session(200, json_data={"state": "COMPLETED"})
        client._session = session
        result = await client.check_command_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_handle_response_204_empty(self, client):
        resp = MockResponse(204, text="")
        result = await client._handle_response(resp)
        assert result == {}


# Source: tests/test_client_deep_2.py
class TestMercedesClient_ClientDeep2:
    def _make(self):
        from providers.mercedes.client import MercedesClient
        c = _make_client(MercedesClient)
        c.client_id = "cid"
        c.client_secret = "csecret"
        c.vehicles = []
        c.last_command_id = None
        return c

    # Lines 37-38: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.mercedes.client import _build_ssl_context
        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # Line 87: _handle_response 403
    @pytest.mark.asyncio
    async def test_handle_response_403(self):
        c = self._make()
        resp = MockResponse(403)
        with pytest.raises(AuthError, match="forbidden"):
            await c._handle_response(resp)

    # Line 104: _handle_response non-JSON + status < 400 returns {}
    @pytest.mark.asyncio
    async def test_handle_response_non_json_success(self):
        c = self._make()
        resp = MockResponse(200, text="not json")
        result = await c._handle_response(resp)
        assert result == {}

    # Line 158: exchange_auth_code ClientError
    @pytest.mark.asyncio
    async def test_exchange_auth_code_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        with pytest.raises(AuthError, match="connection error"):
            await c.exchange_auth_code("code123")

    # Lines 201-203: refresh_auth ClientError
    @pytest.mark.asyncio
    async def test_refresh_auth_client_error(self):
        c = self._make()
        session = MagicMock()
        session.post = MagicMock(side_effect=aiohttp.ClientError("fail"))
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # Line 211: refresh_auth no access_token
    @pytest.mark.asyncio
    async def test_refresh_auth_no_access_token(self):
        c = self._make()
        session = make_mock_session(200, {"refresh_token": "rt"})
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        result = await c.refresh_auth()
        assert result is False

    # Line 256: get_vehicles dict vehicle
    @pytest.mark.asyncio
    async def test_get_vehicles_dict(self):
        c = self._make()
        c._get = AsyncMock(return_value={"vehicles": {"vin": "V1"}})
        result = await c.get_vehicles()
        assert result == [{"vin": "V1"}]

    # Line 270: get_electric_vehicle_status
    @pytest.mark.asyncio
    async def test_get_ev_status(self):
        c = self._make()
        c._get = AsyncMock(return_value={"ev": True})
        result = await c.get_electric_vehicle_status("V1")
        assert result == {"ev": True}

    # Line 276: get_fuel_status
    @pytest.mark.asyncio
    async def test_get_fuel_status(self):
        c = self._make()
        c._get = AsyncMock(return_value={"fuel": 50})
        result = await c.get_fuel_status("V1")
        assert result == {"fuel": 50}

    # Line 282: get_vehicle_lock_status
    @pytest.mark.asyncio
    async def test_get_lock_status(self):
        c = self._make()
        c._get = AsyncMock(return_value={"locked": True})
        result = await c.get_vehicle_lock_status("V1")
        assert result == {"locked": True}

    # Line 288: get_vehicle_location
    @pytest.mark.asyncio
    async def test_get_location(self):
        c = self._make()
        c._get = AsyncMock(return_value={"lat": 40.0})
        result = await c.get_vehicle_location("V1")
        assert result == {"lat": 40.0}

    # Lines 294-311: get_vehicle_status combined (with failures)
    @pytest.mark.asyncio
    async def test_get_vehicle_status_with_errors(self):
        c = self._make()
        c.get_electric_vehicle_status = AsyncMock(return_value={"ev": True})
        c.get_fuel_status = AsyncMock(side_effect=VehicleApiError("fail"))
        c.get_vehicle_lock_status = AsyncMock(return_value={"locked": True})
        c.get_vehicle_location = AsyncMock(return_value={"lat": 40})
        c.get_pay_as_you_drive = AsyncMock(return_value={"odo": 100})
        result = await c.get_vehicle_status("V1")
        assert result["ev"] == {"ev": True}
        assert result["fuel"] == {}  # failed endpoint
        assert result["lock"] == {"locked": True}

    # Lines 411-412: check_command_status error
    @pytest.mark.asyncio
    async def test_check_command_status_error(self):
        c = self._make()
        c.last_command_id = "cmd1"
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        assert await c.check_command_status("V1") is True


# Source: tests/test_final_gaps.py
class TestMercedesClientGap:
    """Cover Mercedes client line 288 — get_pay_as_you_drive method."""

    async def test_get_pay_as_you_drive(self):
        from providers.mercedes.client import MercedesClient
        client = MercedesClient.__new__(MercedesClient)
        client._get = AsyncMock(return_value={"odo": 12345})
        result = await client.get_pay_as_you_drive("MBVIN1")
        assert result == {"odo": 12345}
        client._get.assert_called_once()



# ── Adapter: Lifecycle & Discovery ──────────────────────────────

# Source: tests/test_providers_adapters.py
class TestMercedesProvider:
    """Tests for the Mercedes provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.mercedes.adapter.MercedesClient") as MockClient:
            mock_client = MagicMock()
            mock_client._refresh_token = "refresh_tok"
            mock_client._access_token = "access_tok"
            mock_client.is_token_valid = True
            MockClient.return_value = mock_client

            from providers.mercedes.adapter import MercedesProvider

            p = MercedesProvider(
                client_id="cid",
                client_secret="csec",
                access_token="access_tok",
                refresh_token="refresh_tok",
            )
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "mercedes"

    def test_initial_state(self, provider):
        # Mercedes starts authenticated if access_token is provided
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.refresh_auth = AsyncMock(return_value=True)
        result = await provider.authenticate()
        assert result is True

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# Source: tests/test_adapter_status_custom.py
class TestMercedesAdapter:
    def _make_provider(self):
        from providers.mercedes.adapter import MercedesProvider
        p = MercedesProvider.__new__(MercedesProvider)
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.mercedes.adapter import MercedesProvider
        raw = {
            "ev": {
                "resources": [
                    {"name": "soc", "value": "85"},
                    {"name": "chargingactive", "value": "true"},
                    {"name": "chargingStatus", "value": "CHARGING"},
                    {"name": "rangeelectric", "value": "300"},
                    {"name": "chargingTimeRemaining", "value": "90"},
                    {"name": "maxSoc", "value": "80"},
                ],
                "timestamp": "2025-01-01T00:00:00Z",
            },
            "fuel": {
                "resources": [
                    {"name": "rangeliquid", "value": "400"},
                    {"name": "tanklevelpercent", "value": "5"},
                ],
            },
            "lock": {
                "resources": [
                    {"name": "doorlockstatusvehicle", "value": "LOCKED"},
                    {"name": "doorstatusfrontleft", "value": "OPEN"},
                    {"name": "doorstatusfrontright", "value": "CLOSED"},
                    {"name": "doorstatusrearleft", "value": "CLOSED"},
                    {"name": "doorstatusrearright", "value": "CLOSED"},
                    {"name": "decklidstatus", "value": "CLOSED"},
                    {"name": "enginehoodstatus", "value": "CLOSED"},
                ],
            },
            "location": {
                "resources": [
                    {"name": "latitude", "value": "48.1351"},
                    {"name": "longitude", "value": "11.5820"},
                ],
            },
            "odometer": {
                "resources": [
                    {"name": "odo", "value": "50000"},
                ],
            },
        }
        result = MercedesProvider._parse_status(raw)
        _assert_normalized(result)
        assert result["battery_percent"] == 85
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["doors_locked"] is True
        assert result["doors"]["front_left"] == 1
        assert result["doors"]["front_right"] == 0
        assert result["low_fuel_light"] is True  # 5 < 10

    def test_parse_status_empty(self):
        from providers.mercedes.adapter import MercedesProvider
        result = MercedesProvider._parse_status({})
        _assert_normalized(result)
        assert result["battery_percent"] is None
        assert result["is_charging"] is False

    def test_parse_status_dict_resources(self):
        """Test _extract_resources with dict-format resources."""
        from providers.mercedes.adapter import MercedesProvider
        raw = {
            "ev": {
                "data": {
                    "soc": {"value": "70"},
                    "chargingactive": "false",
                },
                "someField": {"name": "foo", "value": "bar"},
            },
        }
        result = MercedesProvider._parse_status(raw)
        _assert_normalized(result)

    def test_parse_status_ev_only_range(self):
        from providers.mercedes.adapter import MercedesProvider
        raw = {
            "ev": {"resources": [{"name": "rangeelectric", "value": "200"}]},
        }
        result = MercedesProvider._parse_status(raw)
        assert result["ev_range_miles"] is not None
        assert result["total_range_miles"] == result["ev_range_miles"]

    def test_parse_status_fuel_only_range(self):
        from providers.mercedes.adapter import MercedesProvider
        raw = {
            "fuel": {"resources": [{"name": "rangeliquid", "value": "300"}]},
        }
        result = MercedesProvider._parse_status(raw)
        assert result["fuel_range_miles"] is not None
        assert result["total_range_miles"] == result["fuel_range_miles"]

    def test_extract_timestamp(self):
        from providers.mercedes.adapter import _extract_timestamp
        assert _extract_timestamp({}) is None
        assert _extract_timestamp({"timestamp": "2025-01"}) == "2025-01"
        assert _extract_timestamp({"resources": [{"timestamp": "2025-02"}]}) == "2025-02"

    def test_resource_float_invalid(self):
        from providers.mercedes.adapter import _resource_float
        assert _resource_float({"foo": "bar"}, "foo") is None

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        for method, client_method, msg in [
            ("lock", "lock", "Mercedes lock failed"),
            ("unlock", "unlock", "Mercedes unlock failed"),
            ("start_charge", "start_charge", "Mercedes start charge failed"),
            ("stop_charge", "stop_charge", "Mercedes stop charge failed"),
            ("stop_climate", "stop_precondition", "Mercedes stop climate failed"),
        ]:
            getattr(p._client, client_method).side_effect = RuntimeError("err")
            with pytest.raises(VehicleApiError, match=msg):
                await getattr(p, method)("VIN1")

    @pytest.mark.asyncio
    async def test_start_climate_error(self):
        p = self._make_provider()
        p._client.configure_precondition.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Mercedes start climate failed"):
            await p.start_climate("VIN1")

    @pytest.mark.asyncio
    async def test_set_charge_limits_error(self):
        p = self._make_provider()
        p._client.set_charge_limit.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Mercedes set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.get_vehicle_status.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="Mercedes refresh failed"):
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
class TestMercedesProviderExtended:
    """Gap-fill tests for the Mercedes provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.mercedes.adapter.MercedesClient") as MockClient:
            mock_client = MagicMock()
            mock_client._refresh_token = "refresh_tok"
            mock_client._access_token = "access_tok"
            mock_client.is_token_valid = True
            mock_client.get_authorization_url = MagicMock(return_value="https://auth.url")
            MockClient.return_value = mock_client

            from providers.mercedes.adapter import MercedesProvider

            p = MercedesProvider(
                client_id="cid",
                client_secret="csec",
                access_token="access_tok",
                refresh_token="refresh_tok",
            )
            p._client = mock_client
            yield p

    @pytest.mark.asyncio
    async def test_authenticate_auth_error(self, provider):
        provider._client.refresh_auth = AsyncMock(
            side_effect=AuthError("token expired")
        )
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error == "token expired"

    @pytest.mark.asyncio
    async def test_authenticate_generic_exception(self, provider):
        provider._client.refresh_auth = AsyncMock(
            side_effect=Exception("network error")
        )
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error is not None

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "WDB12345", "licensePlate": "ABC 123", "salesDesignation": "EQS 450+", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "WDB12345"
        assert vehicles[0].provider_type == "mercedes"
        assert isinstance(vehicles[0], VehicleInfo)

    @pytest.mark.asyncio
    async def test_get_vehicles_exception(self, provider):
        provider._client.get_vehicles = AsyncMock(
            side_effect=Exception("API failure")
        )
        with pytest.raises(VehicleApiError, match="Mercedes failed to fetch vehicles"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "ev": {
                    "resources": [
                        {"name": "soc", "value": "80"},
                        {"name": "rangeelectric", "value": "300"},
                    ]
                },
                "fuel": {},
                "lock": {
                    "resources": [
                        {"name": "doorlockstatusvehicle", "value": "LOCKED"},
                    ]
                },
                "location": {
                    "resources": [
                        {"name": "latitude", "value": "48.1"},
                        {"name": "longitude", "value": "11.5"},
                    ]
                },
                "odometer": {
                    "resources": [
                        {"name": "odo", "value": "50000"},
                    ]
                },
            }
        )
        status = await provider.get_vehicle_status("WDB12345")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 80

    @pytest.mark.asyncio
    async def test_get_vehicle_status_exception(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
            side_effect=Exception("API down")
        )
        with pytest.raises(VehicleApiError, match="Mercedes failed to get status"):
            await provider.get_vehicle_status("WDB12345")

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, provider):
        provider._client.refresh_auth = AsyncMock(return_value=True)
        result = await provider.refresh_session()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_refresh_session_returns_false(self, provider):
        provider._client.refresh_auth = AsyncMock(return_value=False)
        result = await provider.refresh_session()
        assert result is False
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_refresh_session_exception(self, provider):
        provider._client.refresh_auth = AsyncMock(
            side_effect=Exception("error")
        )
        result = await provider.refresh_session()
        assert result is False
        assert provider.authenticated is False

    def test_get_auth_status(self, provider):
        status = provider.get_auth_status()
        assert "authenticated" in status
        assert "otp_pending" in status
        assert "authorization_url" in status
        assert status["otp_pending"] is False

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False
        assert provider.login_error is None



# ── Adapter: Commands ───────────────────────────────────────────

# Source: tests/test_adapter_commands.py
class TestMercedesProviderCommands:
    """Tests for MercedesProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.mercedes.adapter import MercedesProvider
        obj = MercedesProvider.__new__(MercedesProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._client = AsyncMock()
        return obj

    @pytest.mark.asyncio
    async def test_lock_success(self, provider):
        await provider.lock(VID)
        provider._client.lock.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_unlock_success(self, provider):
        await provider.unlock(VID)
        provider._client.unlock.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_start_climate_calls_configure_and_start(self, provider):
        await provider.start_climate(VID, temp=72)
        # Mercedes calls configure then start
        provider._client.configure_precondition.assert_awaited_once()
        provider._client.start_precondition.assert_awaited_once_with(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_success(self, provider):
        await provider.stop_climate(VID)
        provider._client.stop_precondition.assert_awaited_once_with(VID)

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
        provider._client.set_charge_limit.assert_awaited_once_with(
            VID, limit_percent=80
        )

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="Mercedes lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {
            "ev": {}, "fuel": {}, "lock": {}, "location": {}, "odometer": {},
        }
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)


# Source: tests/test_provider_adapters_extended.py
class TestMercedesAdapterCommands:
    """Tests for Mercedes adapter command methods and status parsing."""

    @pytest.fixture
    def adapter(self):
        with patch("providers.mercedes.adapter.MercedesClient") as MockClient:
            mock_client = AsyncMock()
            MockClient.return_value = mock_client

            from providers.mercedes.adapter import MercedesProvider

            a = MercedesProvider.__new__(MercedesProvider)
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
        with pytest.raises(VehicleApiError, match="Mercedes lock failed"):
            await adapter.lock("VIN1")

    async def test_unlock_success(self, adapter):
        adapter._client.unlock = AsyncMock()
        await adapter.unlock("VIN1")
        adapter._client.unlock.assert_called_once_with("VIN1")

    async def test_unlock_generic_error_wraps(self, adapter):
        adapter._client.unlock = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Mercedes unlock failed"):
            await adapter.unlock("VIN1")

    async def test_start_climate_success(self, adapter):
        adapter._client.configure_precondition = AsyncMock()
        adapter._client.start_precondition = AsyncMock()
        await adapter.start_climate("VIN1", temp=72)
        adapter._client.configure_precondition.assert_called_once()
        adapter._client.start_precondition.assert_called_once_with("VIN1")

    async def test_start_climate_error_wraps(self, adapter):
        adapter._client.configure_precondition = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Mercedes start climate failed"):
            await adapter.start_climate("VIN1")

    async def test_stop_climate_success(self, adapter):
        adapter._client.stop_precondition = AsyncMock()
        await adapter.stop_climate("VIN1")
        adapter._client.stop_precondition.assert_called_once_with("VIN1")

    async def test_stop_climate_error_wraps(self, adapter):
        adapter._client.stop_precondition = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Mercedes stop climate failed"):
            await adapter.stop_climate("VIN1")

    async def test_start_charge_success(self, adapter):
        adapter._client.start_charge = AsyncMock()
        await adapter.start_charge("VIN1")
        adapter._client.start_charge.assert_called_once_with("VIN1")

    async def test_start_charge_error_wraps(self, adapter):
        adapter._client.start_charge = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Mercedes start charge failed"):
            await adapter.start_charge("VIN1")

    async def test_stop_charge_success(self, adapter):
        adapter._client.stop_charge = AsyncMock()
        await adapter.stop_charge("VIN1")
        adapter._client.stop_charge.assert_called_once_with("VIN1")

    async def test_stop_charge_error_wraps(self, adapter):
        adapter._client.stop_charge = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Mercedes stop charge failed"):
            await adapter.stop_charge("VIN1")

    async def test_set_charge_limits_success(self, adapter):
        adapter._client.set_charge_limit = AsyncMock()
        await adapter.set_charge_limits("VIN1", ac=80, dc=90)
        adapter._client.set_charge_limit.assert_called_once_with("VIN1", limit_percent=80)

    async def test_set_charge_limits_error_wraps(self, adapter):
        adapter._client.set_charge_limit = AsyncMock(side_effect=RuntimeError("err"))
        with pytest.raises(VehicleApiError, match="Mercedes set charge limits failed"):
            await adapter.set_charge_limits("VIN1", ac=80, dc=90)

    def test_parse_status_with_ev_data(self):
        """_parse_status with resource-style Mercedes data."""
        from providers.mercedes.adapter import MercedesProvider

        raw = {
            "ev": {
                "resources": [
                    {"name": "soc", "value": "85"},
                    {"name": "chargingactive", "value": "true"},
                    {"name": "rangeelectric", "value": "300"},
                ]
            },
            "fuel": {
                "resources": [
                    {"name": "rangeliquid", "value": "400"},
                    {"name": "tanklevelpercent", "value": "50"},
                ]
            },
            "lock": {
                "resources": [
                    {"name": "doorlockstatusvehicle", "value": "LOCKED"},
                    {"name": "doorstatusfrontleft", "value": "CLOSED"},
                    {"name": "doorstatusfrontright", "value": "CLOSED"},
                    {"name": "doorstatusrearleft", "value": "CLOSED"},
                    {"name": "doorstatusrearright", "value": "CLOSED"},
                    {"name": "decklidstatus", "value": "CLOSED"},
                    {"name": "enginehoodstatus", "value": "CLOSED"},
                ]
            },
            "location": {
                "resources": [
                    {"name": "latitude", "value": "48.8566"},
                    {"name": "longitude", "value": "2.3522"},
                ]
            },
            "odometer": {
                "resources": [
                    {"name": "odo", "value": "25000"},
                ]
            },
        }
        status = MercedesProvider._parse_status(raw)
        _assert_normalized_status(status)
        assert status["battery_percent"] == 85
        assert status["is_charging"] is True
        assert status["doors_locked"] is True

    def test_parse_status_empty(self):
        from providers.mercedes.adapter import MercedesProvider

        status = MercedesProvider._parse_status({})
        _assert_normalized_status(status)



# ── Adapter: Status Parsing ─────────────────────────────────────

# Source: tests/test_adapter_deep_final.py
class TestMercedesParseStatusDeep:
    def test_full(self):
        from providers.mercedes.adapter import (
            MercedesProvider, _extract_resources, _resource_float,
            _resource_str, _door_val, _extract_timestamp,
        )
        raw = {
            "ev": {
                "resources": [
                    {"name": "soc", "value": "80"},
                    {"name": "chargingactive", "value": "true"},
                    {"name": "chargingStatus", "value": "PLUGGED"},
                    {"name": "rangeelectric", "value": "200"},
                    {"name": "chargingTimeRemaining", "value": "45"},
                    {"name": "maxSoc", "value": "90"},
                ],
                "timestamp": "2025-01-01T00:00:00Z",
            },
            "fuel": {
                "resources": [
                    {"name": "rangeliquid", "value": "300"},
                    {"name": "tanklevelpercent", "value": "5"},
                ],
            },
            "lock": {
                "resources": [
                    {"name": "doorlockstatusvehicle", "value": "LOCKED"},
                    {"name": "doorstatusfrontleft", "value": "OPEN"},
                    {"name": "doorstatusfrontright", "value": "CLOSED"},
                    {"name": "doorstatusrearleft", "value": "CLOSED"},
                    {"name": "doorstatusrearright", "value": "CLOSED"},
                    {"name": "decklidstatus", "value": "CLOSED"},
                    {"name": "enginehoodstatus", "value": "CLOSED"},
                ],
            },
            "location": {
                "resources": [
                    {"name": "latitude", "value": "37.5"},
                    {"name": "longitude", "value": "-122.3"},
                ],
            },
            "odometer": {
                "resources": [
                    {"name": "odo", "value": "50000"},
                ],
            },
        }
        result = MercedesProvider._parse_status(raw)
        assert result["battery_percent"] == 80
        assert result["is_charging"] is True
        assert result["doors"]["front_left"] == 1
        assert result["low_fuel_light"] is True

        # Test helpers
        assert _resource_float({}, "missing") is None
        assert _resource_float({"x": "bad"}, "x") is None
        assert _resource_str({}, "missing") is None
        assert _door_val({}, "missing") == 0

    def test_extract_resources_dict_format(self):
        from providers.mercedes.adapter import _extract_resources
        container = {
            "data": {"soc": {"value": "80"}, "range": 200},
            "extra": {"name": "extra_name", "value": "extra_val"},
        }
        resources = _extract_resources(container)
        assert "soc" in resources or "extra_name" in resources

    def test_extract_timestamp_from_resource(self):
        from providers.mercedes.adapter import _extract_timestamp
        container = {"resources": [{"timestamp": "2025-01-01"}]}
        assert _extract_timestamp(container) == "2025-01-01"

    def test_extract_timestamp_empty(self):
        from providers.mercedes.adapter import _extract_timestamp
        assert _extract_timestamp({}) is None



# ── Adapter: Error Handling & Auth Guards ───────────────────────

# Source: tests/test_adapter_auth_guards.py
class TestMercedesAuthBranches:

    @pytest.fixture
    def provider(self):
        from providers.mercedes.adapter import MercedesProvider
        p = _make(MercedesProvider, authenticated=False)
        p._client._refresh_token = None
        p._client._access_token = None
        p._client.is_token_valid = False
        return p

    @pytest.mark.asyncio
    async def test_authenticate_access_token_valid(self, provider):
        """Lines 74-77: access_token exists and is valid -> authenticated."""
        provider._client._refresh_token = None
        provider._client._access_token = "some-token"
        provider._client.is_token_valid = True
        result = await provider.authenticate()
        assert result is True
        assert provider._authenticated is True

    @pytest.mark.asyncio
    async def test_authenticate_no_tokens(self, provider):
        """Lines 79-83: no refresh or access token -> error message."""
        provider._client._refresh_token = None
        provider._client._access_token = None
        provider._client.is_token_valid = False
        result = await provider.authenticate()
        assert result is False
        assert "OAuth2" in provider._login_error


# Source: tests/test_adapter_auth_guards.py
class TestMercedesVehicleApiErrorPassthrough:

    @pytest.fixture
    def provider(self):
        from providers.mercedes.adapter import MercedesProvider
        return _make(MercedesProvider)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_passthrough(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
            side_effect=VehicleApiError("status")
        )
        with pytest.raises(VehicleApiError, match="status"):
            await provider.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_passthrough(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
            side_effect=VehicleApiError("refresh")
        )
        with pytest.raises(VehicleApiError, match="refresh"):
            await provider.refresh_vehicle_data(VID)

    @pytest.mark.asyncio
    async def test_lock_passthrough(self, provider):
        provider._client.lock = AsyncMock(side_effect=VehicleApiError("lock"))
        with pytest.raises(VehicleApiError, match="lock"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_unlock_passthrough(self, provider):
        provider._client.unlock = AsyncMock(
            side_effect=VehicleApiError("unlock")
        )
        with pytest.raises(VehicleApiError, match="unlock"):
            await provider.unlock(VID)

    @pytest.mark.asyncio
    async def test_start_climate_passthrough(self, provider):
        provider._client.configure_precondition = AsyncMock()
        provider._client.start_precondition = AsyncMock(
            side_effect=VehicleApiError("climate")
        )
        with pytest.raises(VehicleApiError, match="climate"):
            await provider.start_climate(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_passthrough(self, provider):
        provider._client.stop_precondition = AsyncMock(
            side_effect=VehicleApiError("stop")
        )
        with pytest.raises(VehicleApiError, match="stop"):
            await provider.stop_climate(VID)

    @pytest.mark.asyncio
    async def test_start_charge_passthrough(self, provider):
        provider._client.start_charge = AsyncMock(
            side_effect=VehicleApiError("charge")
        )
        with pytest.raises(VehicleApiError, match="charge"):
            await provider.start_charge(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_passthrough(self, provider):
        provider._client.stop_charge = AsyncMock(
            side_effect=VehicleApiError("stop charge")
        )
        with pytest.raises(VehicleApiError, match="stop charge"):
            await provider.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_passthrough(self, provider):
        provider._client.set_charge_limit = AsyncMock(
            side_effect=VehicleApiError("limit")
        )
        with pytest.raises(VehicleApiError, match="limit"):
            await provider.set_charge_limits(VID, 80, 90)

    @pytest.mark.asyncio
    async def test_start_keepalive(self, provider):
        with patch("asyncio.create_task") as mock_ct:
            await provider.start_keepalive()
            mock_ct.assert_called_once()

