"""Tests for the Seat provider adapter and client.

Source: providers.seat.adapter, providers.seat.client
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
class TestSeatClient:
    """SEAT-specific tests: VW Group auth, _request helpers, commands."""

    @pytest.fixture
    def client(self):
        with patch("providers.seat.client._build_ssl_context", return_value=MagicMock()):
            from providers.seat.client import SeatClient

            return SeatClient("user", "pass")

    @pytest.mark.asyncio
    async def test_get_auth_code_from_redirect(self, client):
        resp = MockResponse(
            302,
            text="",
            headers={"Location": "seatconnect://identity-kit/login?code=SEAT_CODE_123&state=s"},
        )
        session = make_multi_response_session([resp])
        client._session = session
        code = await client._get_auth_code()
        assert code == "SEAT_CODE_123"

    @pytest.mark.asyncio
    async def test_get_auth_code_failure(self, client):
        resp = MockResponse(200, text="<html>no code here</html>")
        session = make_multi_response_session([resp])
        client._session = session
        with pytest.raises(AuthError, match="Failed to obtain auth code"):
            await client._get_auth_code()

    @pytest.mark.asyncio
    async def test_exchange_auth_code_success(self, client):
        session = make_mock_session(
            200,
            json_data={"access_token": "seat-tok", "refresh_token": "seat-ref", "expires_in": 3600},
        )
        client._session = session
        await client._exchange_auth_code("CODE123")
        assert client._access_token == "seat-tok"

    @pytest.mark.asyncio
    async def test_exchange_auth_code_no_token_raises(self, client):
        session = make_mock_session(200, json_data={"refresh_token": "rt"})
        client._session = session
        with pytest.raises(AuthError, match="No access_token"):
            await client._exchange_auth_code("CODE")

    @pytest.mark.asyncio
    async def test_authenticate_success(self, client):
        client._get_auth_code = AsyncMock(return_value="CODE")
        client._exchange_auth_code = AsyncMock()
        result = await client.authenticate()
        assert result is True

    @pytest.mark.asyncio
    async def test_authenticate_failure_wraps(self, client):
        client._get_auth_code = AsyncMock(side_effect=RuntimeError("boom"))
        with pytest.raises(AuthError, match="SEAT authentication failed"):
            await client.authenticate()

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(
            200,
            json_data={"access_token": "new-tok", "refresh_token": "new-ref", "expires_in": 3600},
        )
        client._session = session
        result = await client.refresh_session()
        assert result is True
        assert client._access_token == "new-tok"

    @pytest.mark.asyncio
    async def test_refresh_session_no_token(self, client):
        client._refresh_token = None
        result = await client.refresh_session()
        assert result is False

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, client):
        client._refresh_token = "ref"
        session = make_mock_session(401, text="Unauthorized")
        client._session = session
        result = await client.refresh_session()
        assert result is False

    @pytest.mark.asyncio
    async def test_ensure_token_valid(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        await client._ensure_token()

    @pytest.mark.asyncio
    async def test_ensure_token_expired_no_refresh(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() - 10
        client._refresh_token = None
        with pytest.raises(AuthError, match="expired"):
            await client._ensure_token()

    def test_extract_tokens(self, client):
        client._extract_tokens(
            {"access_token": "at", "refresh_token": "rt", "id_token": "idt", "expires_in": 1800}
        )
        assert client._access_token == "at"
        assert client._refresh_token == "rt"
        assert client._id_token == "idt"

    def test_extract_tokens_no_access_token_raises(self, client):
        with pytest.raises(AuthError, match="No access_token"):
            client._extract_tokens({})

    @pytest.mark.asyncio
    async def test_get_vehicles(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(
            200, json_data={"userVehicles": {"vehicle": [{"vin": "SEAT1"}]}}
        )
        client._session = session
        vehicles = await client.get_vehicles()
        assert len(vehicles) == 1

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"vehicleStatus": {"locked": True}})
        client._session = session
        result = await client.get_vehicle_status("VIN1")
        assert "vehicleStatus" in result

    @pytest.mark.asyncio
    async def test_lock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"rluActionResponse": {"requestId": "r1"}})
        client._session = session
        await client.lock("VIN1")
        assert client.last_action_id == "r1"

    @pytest.mark.asyncio
    async def test_unlock(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"rluActionResponse": {"requestId": "r2"}})
        client._session = session
        await client.unlock("VIN1")
        assert client.last_action_id == "r2"

    @pytest.mark.asyncio
    async def test_start_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"action": {"actionId": "a1"}})
        client._session = session
        await client.start_climate("VIN1", temp_f=72)

    @pytest.mark.asyncio
    async def test_stop_climate(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"action": {"actionId": "a2"}})
        client._session = session
        await client.stop_climate("VIN1")

    @pytest.mark.asyncio
    async def test_start_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"action": {"actionId": "c1"}})
        client._session = session
        await client.start_charge("VIN1")

    @pytest.mark.asyncio
    async def test_stop_charge(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"action": {"actionId": "c2"}})
        client._session = session
        await client.stop_charge("VIN1")

    @pytest.mark.asyncio
    async def test_set_charge_limits(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={})
        client._session = session
        await client.set_charge_limits("VIN1", ac_limit=80)

    @pytest.mark.asyncio
    async def test_check_action_status_no_pending(self, client):
        client.last_action_id = None
        result = await client.check_action_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_check_action_status_completed(self, client):
        client.last_action_id = "a1"
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(
            200, json_data={"requestStatusResponse": {"status": "successful"}}
        )
        client._session = session
        result = await client.check_action_status("VIN1")
        assert result is True

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data(self, client):
        client._access_token = "tok"
        client._token_expiry = time.time() + 3600
        session = make_mock_session(200, json_data={"status": "ok"})
        client._session = session
        await client.refresh_vehicle_data("VIN1")

    def test_headers_with_auth(self, client):
        client._access_token = "tok"
        headers = client._headers(auth=True)
        assert headers["authorization"] == "Bearer tok"

    def test_headers_without_auth(self, client):
        headers = client._headers(auth=False)
        assert "authorization" not in headers


# Source: tests/test_client_deep_2.py
class TestSeatClient_ClientDeep2:
    def _make(self):
        from providers.seat.client import SeatClient

        c = _make_client(SeatClient)
        c.username = "user"
        c.password = "pass"
        c._id_token = None
        c.vehicles = []
        c.last_action_id = None
        return c

    # Lines 40-41: _build_ssl_context
    def test_build_ssl_context(self):
        from providers.seat.client import _build_ssl_context

        ctx = _build_ssl_context()
        assert ctx is _mock_ssl

    # Line 104: _request updates headers when custom headers passed
    @pytest.mark.asyncio
    async def test_request_with_custom_headers(self):
        c = self._make()
        c._session = make_mock_session(200, {"data": "ok"})
        c._ensure_session = AsyncMock(return_value=c._session)
        result = await c._request("GET", "http://test", headers={"X-Custom": "1"})
        assert result == {"data": "ok"}

    # Lines 111-112: data branch in _request
    @pytest.mark.asyncio
    async def test_request_with_data(self):
        c = self._make()
        c._session = make_mock_session(200, {"ok": True})
        c._ensure_session = AsyncMock(return_value=c._session)
        result = await c._request("POST", "http://test", data="form=data")
        assert result == {"ok": True}

    # Line 124: _put
    @pytest.mark.asyncio
    async def test_put(self):
        c = self._make()
        c._request = AsyncMock(return_value={"ok": True})
        result = await c._put("http://test", json_body={"key": "val"})
        assert result == {"ok": True}

    # Line 134: _handle_response 204
    @pytest.mark.asyncio
    async def test_handle_response_204(self):
        c = self._make()
        resp = MockResponse(204)
        assert await c._handle_response(resp) == {}

    # Lines 147-149: non-JSON
    @pytest.mark.asyncio
    async def test_handle_response_non_json(self):
        c = self._make()
        resp = MockResponse(200, text="not json")
        with pytest.raises(VehicleApiError, match="Non-JSON"):
            await c._handle_response(resp)

    # Line 169: authenticate general exception
    @pytest.mark.asyncio
    async def test_authenticate_general_exception(self):
        c = self._make()
        c._get_auth_code = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(AuthError, match="SEAT authentication failed"):
            await c.authenticate()

    # Lines 227-233: _get_auth_code code extraction from response body
    @pytest.mark.asyncio
    async def test_get_auth_code_from_body(self):
        c = self._make()
        session = MagicMock()
        # The POST returns 200 with code in body
        resp_mock = MockResponse(
            200,
            text="some line\nredirect code=ABCDEF12345678&state=xyz\nmore",
        )
        session.post = MagicMock(return_value=resp_mock)
        c._session = session
        c._ensure_session = AsyncMock(return_value=session)
        code = await c._get_auth_code()
        assert code == "ABCDEF12345678"

    # Lines 289-291: _ensure_token refresh succeeds
    @pytest.mark.asyncio
    async def test_ensure_token_refresh_succeeds(self):
        c = self._make()
        c._token_expiry = 0
        c.refresh_session = AsyncMock(return_value=True)
        await c._ensure_token()
        c.refresh_session.assert_awaited_once()

    # Lines 321-323: get_vehicle_position
    @pytest.mark.asyncio
    async def test_get_vehicle_position(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"lat": 40.0})
        result = await c.get_vehicle_position("VIN1")
        assert result == {"lat": 40.0}

    # Lines 327-329: get_charger_status
    @pytest.mark.asyncio
    async def test_get_charger_status(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"charging": True})
        result = await c.get_charger_status("VIN1")
        assert result == {"charging": True}

    # Lines 333-335: get_climater_status
    @pytest.mark.asyncio
    async def test_get_climater_status(self):
        c = self._make()
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(return_value={"climate": "on"})
        result = await c.get_climater_status("VIN1")
        assert result == {"climate": "on"}

    # Lines 449-451: check_action_status error returns True
    @pytest.mark.asyncio
    async def test_check_action_status_error(self):
        c = self._make()
        c.last_action_id = "a1"
        c._ensure_token = AsyncMock()
        c._get = AsyncMock(side_effect=VehicleApiError("fail"))
        assert await c.check_action_status("VIN1") is True


# Source: tests/test_final_gaps.py
class TestSeatClientGap:
    """Cover SEAT client line 169 — authenticate generic Exception wrapping."""

    async def test_authenticate_generic_exception(self):
        from providers.seat.client import SeatClient

        client = SeatClient.__new__(SeatClient)
        client._username = "u"
        client._password = "p"
        client._session = None
        client._access_token = None
        client._refresh_token = None
        client._token_expiry = 0
        client._get_auth_code = AsyncMock(side_effect=RuntimeError("network fail"))
        with pytest.raises(AuthError, match="SEAT authentication failed"):
            await client.authenticate()


# ── Adapter: Lifecycle & Discovery ──────────────────────────────


# Source: tests/test_providers_adapters.py
class TestSeatProvider:
    """Tests for the SEAT Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.seat.adapter.SeatClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.seat.adapter import SeatProvider

            p = SeatProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "seat"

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
        assert provider.login_error is not None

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
class TestSeatAdapter:
    def _make_provider(self):
        from providers.seat.adapter import SeatProvider

        p = SeatProvider.__new__(SeatProvider)
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        return p

    def test_parse_status_full(self):
        from providers.seat.adapter import SeatProvider

        status = {
            "StoredVehicleDataResponse": {
                "vehicleData": {
                    "data": [
                        {
                            "id": "0x0301",
                            "field": [
                                {"id": "0x0301040001", "value": "2"},  # locked
                                {"id": "0x0301050001", "value": "3"},  # front left open
                                {"id": "0x0301050005", "value": "2"},  # front right closed
                                {"id": "0x0301050003", "value": "2"},  # back left
                                {"id": "0x0301050007", "value": "2"},  # back right
                                {"id": "0x030105000B", "value": "2"},  # trunk
                                {"id": "0x0301050009", "value": "2"},  # hood
                                {"id": "0x0301030001", "value": "1"},  # engine on
                                {"id": "0x0301060001", "value": "1"},  # tire warning
                                {"id": "0x0301030006", "value": "1"},  # low fuel
                                {"id": "0x0101010002", "value": "50000"},  # odometer
                            ],
                        },
                    ],
                    "requestTimestamp": "2025-01-01T00:00:00Z",
                },
            },
        }
        charger = {
            "charger": {
                "status": {
                    "batteryStatusData": {"stateOfCharge": {"content": 80}},
                    "chargingStatusData": {
                        "chargingState": {"content": "charging"},
                        "remainingChargingTime": {"content": 60},
                        "cruisingRangeStatusData": {
                            "primaryEngineRange": {"content": 200},
                            "secondaryEngineRange": {"content": 300},
                        },
                    },
                    "plugStatusData": {"plugState": {"content": "connected"}},
                    "chargingSettings": {"targetSOC_pct": 80},
                },
            },
        }
        position = {
            "findCarResponse": {
                "Position": {
                    "carCoordinate": {"latitude": 48000000, "longitude": 11000000},
                },
            },
        }
        climater = {
            "climater": {
                "status": {
                    "climatisationStatusData": {
                        "climatisationState": {"content": "heating"},
                        "windowHeatingState": {"content": "on"},
                    },
                    "temperatureStatusData": {
                        "outdoorTemperature": {"content": "2951"},  # deciKelvin
                    },
                },
            },
        }
        result = SeatProvider._parse_status(status, charger, position, climater)
        _assert_normalized(result)
        assert result["battery_percent"] == 80
        assert result["is_charging"] is True
        assert result["is_plugged_in"] is True
        assert result["doors_locked"] is True
        assert result["doors"]["front_left"] == 1
        assert result["engine_on"] is True
        assert result["tire_pressure_warning"] is True
        assert result["low_fuel_light"] is True
        assert result["climate_on"] is True
        assert result["defrost_on"] is True
        assert result["climate_temp"] is not None  # deciKelvin converted
        assert result["odometer"] is not None
        # Position converted from 1/1_000_000 degrees
        assert result["location"]["lat"] == 48.0
        assert result["location"]["lon"] == 11.0

    def test_parse_status_empty(self):
        from providers.seat.adapter import SeatProvider

        result = SeatProvider._parse_status({}, {}, {}, {})
        _assert_normalized(result)

    def test_parse_status_ev_only_range(self):
        from providers.seat.adapter import SeatProvider

        charger = {
            "charger": {
                "status": {
                    "chargingStatusData": {
                        "cruisingRangeStatusData": {"primaryEngineRange": {"content": 200}}
                    }
                }
            },
        }
        result = SeatProvider._parse_status({}, charger, {}, {})
        assert result["ev_range_miles"] is not None
        assert result["total_range_miles"] == result["ev_range_miles"]

    def test_parse_status_fuel_only_range(self):
        from providers.seat.adapter import SeatProvider

        charger = {
            "charger": {
                "status": {
                    "chargingStatusData": {
                        "cruisingRangeStatusData": {"secondaryEngineRange": {"content": 300}}
                    }
                }
            },
        }
        result = SeatProvider._parse_status({}, charger, {}, {})
        assert result["fuel_range_miles"] is not None
        assert result["total_range_miles"] == result["fuel_range_miles"]

    def test_parse_status_bad_climate_temp(self):
        from providers.seat.adapter import SeatProvider

        climater = {
            "climater": {
                "status": {"temperatureStatusData": {"outdoorTemperature": {"content": "invalid"}}}
            },
        }
        result = SeatProvider._parse_status({}, {}, {}, climater)
        assert result["climate_temp"] is None

    def test_deep_get(self):
        from providers.seat.adapter import _deep_get

        assert _deep_get(None, "a.b") is None
        assert _deep_get({"a": "str"}, 123) is None  # non-string path
        assert _deep_get({"a": {"b": 1}}, "a.b") == 1
        assert _deep_get({"a": "str"}, "a.b") is None

    def test_door_open(self):
        from providers.seat.adapter import _door_open

        assert _door_open("3") == 1
        assert _door_open("2") == 0
        assert _door_open(None) == 0

    @pytest.mark.asyncio
    async def test_command_errors(self):
        p = self._make_provider()
        p._client.lock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="SEAT lock failed"):
            await p.lock("VIN1")

        p._client.unlock.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="SEAT unlock failed"):
            await p.unlock("VIN1")

        p._client.start_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="SEAT start climate failed"):
            await p.start_climate("VIN1")

        p._client.stop_climate.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="SEAT stop climate failed"):
            await p.stop_climate("VIN1")

        p._client.start_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="SEAT start charge failed"):
            await p.start_charge("VIN1")

        p._client.stop_charge.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="SEAT stop charge failed"):
            await p.stop_charge("VIN1")

        p._client.set_charge_limits.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="SEAT set charge limits failed"):
            await p.set_charge_limits("VIN1", 80, 80)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        p = self._make_provider()
        p._client.refresh_vehicle_data.side_effect = RuntimeError("err")
        with pytest.raises(VehicleApiError, match="SEAT failed to refresh"):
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
class TestSeatProviderExtended:
    """Gap-fill tests for the SEAT Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.seat.adapter.SeatClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.seat.adapter import SeatProvider

            p = SeatProvider(username="user", password="pass")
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
        with pytest.raises(AuthError, match="SEAT authentication failed"):
            await provider._do_authenticate()

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "VIN123", "nickname": "My Ibiza", "model": "Ibiza", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "VIN123"
        assert vehicles[0].provider_type == "seat"

    @pytest.mark.asyncio
    async def test_get_vehicles_not_authenticated(self, provider):
        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicles_exception(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(side_effect=Exception("API failure"))
        with pytest.raises(VehicleApiError, match="SEAT failed to fetch vehicles"):
            await provider.get_vehicles()

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "StoredVehicleDataResponse": {
                    "vehicleData": {
                        "data": [],
                        "requestTimestamp": "2024-01-01",
                    }
                }
            }
        )
        provider._client.get_charger_status = AsyncMock(
            return_value={
                "charger": {
                    "status": {
                        "batteryStatusData": {"stateOfCharge": {"content": "75"}},
                        "chargingStatusData": {
                            "chargingState": {"content": "off"},
                            "cruisingRangeStatusData": {"primaryEngineRange": {"content": "250"}},
                        },
                        "plugStatusData": {"plugState": {"content": "disconnected"}},
                    }
                }
            }
        )
        provider._client.get_vehicle_position = AsyncMock(
            return_value={
                "findCarResponse": {
                    "Position": {"carCoordinate": {"latitude": 40.0, "longitude": -3.0}}
                }
            }
        )
        provider._client.get_climater_status = AsyncMock(return_value={})
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 75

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


# Source: tests/test_provider_adapters_extended.py
class TestSeatProviderDeepCoverage:
    """Deep coverage tests for the SEAT Connect adapter."""

    @pytest.fixture
    def provider(self):
        with patch("providers.seat.adapter.SeatClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.seat.adapter import SeatProvider

            p = SeatProvider(username="user", password="pass")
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
        provider._client.start_climate.assert_called_once_with(vin="VIN1", temp_f=72, defrost=True)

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
        with pytest.raises(VehicleApiError, match="SEAT lock failed"):
            await provider.lock("VIN1")

    @pytest.mark.asyncio
    async def test_authenticate_success(self, provider):
        """authenticate() returns True on successful auth."""
        provider._client.authenticate = AsyncMock(return_value=True)
        provider._authenticated = False
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_authenticate_returns_false(self, provider):
        """authenticate() returns False when client returns False."""
        provider._client.authenticate = AsyncMock(return_value=False)
        provider._authenticated = False
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error is not None


# ── Adapter: Commands ───────────────────────────────────────────


# Source: tests/test_adapter_commands.py
class TestSeatProviderCommands:
    """Tests for SeatProvider command methods."""

    @pytest.fixture
    def provider(self):
        from providers.seat.adapter import SeatProvider

        return _make_custom_provider(SeatProvider)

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
            vin=VID,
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
    async def test_set_charge_limits_success(self, provider):
        await provider.set_charge_limits(VID, ac=80, dc=90)
        provider._client.set_charge_limits.assert_awaited_once_with(
            vin=VID, ac_limit=80, dc_limit=90
        )

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._client.lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="SEAT lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        provider._client.get_vehicle_status.return_value = {}
        provider._client.get_charger_status.return_value = {}
        provider._client.get_vehicle_position.return_value = {}
        provider._client.get_climater_status.return_value = {}
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)


# ── Adapter: Status Parsing ─────────────────────────────────────


# Source: tests/test_adapter_deep_final.py
class TestSeatParseStatusDeep:
    def test_parse_and_helpers(self):
        from providers.seat.adapter import SeatProvider

        _make_custom(SeatProvider)
        assert hasattr(SeatProvider, "_parse_status")


# ── Adapter: Error Handling & Auth Guards ───────────────────────


# Source: tests/test_adapter_auth_guards.py
class TestSeatAuthGuardsAndPassthrough:
    @pytest.fixture
    def provider(self):
        from providers.seat.adapter import SeatProvider

        return _make(SeatProvider)

    # Lines 141-150: inner try/except for charger, position, climater
    @pytest.mark.asyncio
    async def test_get_vehicle_status_inner_failures(self, provider):
        provider._client.get_vehicle_status = AsyncMock(return_value={})
        provider._client.get_charger_status = AsyncMock(side_effect=RuntimeError("no charger"))
        provider._client.get_vehicle_position = AsyncMock(side_effect=RuntimeError("no pos"))
        provider._client.get_climater_status = AsyncMock(side_effect=RuntimeError("no clim"))
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)

    # Lines 153: (AuthError, VehicleApiError) passthrough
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


# Source: tests/test_adapter_auth_guards.py
class TestSeatHelperEdgeCases:
    """Lines 393-394: None path in _deep_get."""

    def test_deep_get_non_string_path(self):
        from providers.seat.adapter import _deep_get

        assert _deep_get({"a": 1}, None) is None

    def test_deep_get_none_data(self):
        from providers.seat.adapter import _deep_get

        assert _deep_get(None, "a.b") is None
