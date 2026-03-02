"""Tests for the Kia provider adapter, client, and auth manager.

Source: providers/kia/adapter.py, providers/kia/client.py, providers/kia/auth.py
"""

import asyncio
import json
import os
import ssl
import tempfile
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from uniclaw.errors import AuthError, OtpTimeout, VehicleApiError
from uniclaw.provider import VehicleInfo
from tests.helpers.aiohttp_mocks import (
    MockResponse,
    make_mock_session,
    make_multi_response_session,
)
from tests.providers.conftest import (
    make_custom_adapter, assert_normalized_status,
    EXPECTED_STATUS_KEYS, EXPECTED_DOOR_KEYS,
)


# ── Shared helpers ────────────────────────────────────────────────

# Patch SSL before importing KiaClient so _build_ssl_context doesn't fail
_mock_ssl_ctx = MagicMock(spec=ssl.SSLContext)


@pytest.fixture(autouse=True)
def _patch_ssl():
    with patch("ssl.create_default_context", return_value=_mock_ssl_ctx):
        yield


@pytest.fixture
def client():
    from providers.kia.client import KiaClient

    c = KiaClient(
        username="user@example.com",
        password="secret",
        device_id="test-device-id",
        refresh_token="saved-rt",
    )
    return c


def _ok_response(payload: dict | None = None, headers: dict | None = None) -> MockResponse:
    """Build a Kia-shaped success JSON response."""
    body = {
        "status": {"statusCode": 0, "errorCode": 0, "errorMessage": ""},
        "payload": payload or {},
    }
    return MockResponse(200, json_data=body, headers=headers or {})


def _error_response(error_code: int, message: str = "fail") -> MockResponse:
    body = {
        "status": {"statusCode": 1, "errorCode": error_code, "errorMessage": message},
        "payload": {},
    }
    return MockResponse(200, json_data=body)


# Source: tests/test_kia_client.py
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


class TestKiaClientInit:
    def test_attributes_set(self, client):
        assert client.username == "user@example.com"
        assert client.password == "secret"
        assert client.device_id == "test-device-id"
        assert client.refresh_token == "saved-rt"
        assert client.session_id is None
        assert client.vehicles == []

    def test_default_device_id_generated(self):
        from providers.kia.client import KiaClient

        c = KiaClient(username="u", password="p")
        assert c.device_id  # UUID string
        assert len(c.device_id) == 36  # standard UUID format

    def test_headers_include_session_id(self, client):
        client.session_id = "my-sid"
        h = client._headers()
        assert h["sid"] == "my-sid"

    def test_headers_include_refresh_token(self, client):
        h = client._headers()
        assert h["rmtoken"] == "saved-rt"

    def test_headers_include_vehicle_key(self, client):
        h = client._headers(vehicle_key="VK1")
        assert h["vinkey"] == "VK1"

    def test_headers_omit_missing_fields(self):
        from providers.kia.client import KiaClient

        c = KiaClient(username="u", password="p", refresh_token=None)
        c.session_id = None
        h = c._headers()
        assert "sid" not in h
        assert "rmtoken" not in h
        assert "vinkey" not in h


# Source: tests/test_kia_client.py
class TestSessionLifecycle:
    async def test_ensure_session_creates_session(self, client):
        assert client._session is None
        session = await client._ensure_session()
        assert session is not None
        await client.close()

    async def test_close_idempotent(self, client):
        await client.close()  # no session yet — should not raise


# Source: tests/test_kia_client.py
class TestKiaHandleResponse:
    async def test_success_code_0(self, client):
        resp = MockResponse(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"ok": True}},
        )
        data = await client._handle_response(resp)
        assert data["payload"]["ok"] is True
        assert "_resp_headers" in data

    async def test_non_json_raises_auth_error(self, client):
        from uniclaw.errors import AuthError

        resp = MockResponse(200, text="<html>not json</html>")
        with pytest.raises(AuthError, match="Non-JSON"):
            await client._handle_response(resp)

    async def test_auth_error_codes_raise(self, client):
        from uniclaw.errors import AuthError

        for code in (1003, 1005, 1037, 1165, 1168):
            resp = MockResponse(
                200,
                json_data={
                    "status": {"statusCode": 1, "errorCode": code, "errorMessage": "bad"},
                    "payload": {},
                },
            )
            with pytest.raises(AuthError):
                await client._handle_response(resp)

    async def test_action_in_progress_codes(self, client):
        from uniclaw.errors import ActionAlreadyInProgressError

        for code in (1001, 1132):
            resp = MockResponse(
                200,
                json_data={
                    "status": {"statusCode": 1, "errorCode": code, "errorMessage": "busy"},
                    "payload": {},
                },
            )
            with pytest.raises(ActionAlreadyInProgressError):
                await client._handle_response(resp)

    async def test_unknown_error_raises_vehicle_api_error(self, client):
        from uniclaw.errors import VehicleApiError

        resp = MockResponse(
            200,
            json_data={
                "status": {"statusCode": 1, "errorCode": 9999, "errorMessage": "unknown"},
                "payload": {},
            },
        )
        with pytest.raises(VehicleApiError, match="API error 9999"):
            await client._handle_response(resp)


# Source: tests/test_kia_client.py
class TestAuthentication:
    async def test_login_with_password_no_otp(self, client):
        """Successful login without OTP sets session_id and refresh_token."""
        session = make_mock_session(
            200,
            json_data={
                "status": {"statusCode": 0},
                "payload": {"userId": "u1"},
            },
            headers={"sid": "new-sid", "rmtoken": "new-rt"},
        )
        client._session = session
        payload = await client.login_with_password()
        assert payload == {"userId": "u1"}
        assert client.session_id == "new-sid"
        assert client.refresh_token == "new-rt"

    async def test_login_with_password_otp_required(self, client):
        """When OTP is required, otp_key is set and auth headers are NOT extracted."""
        session = make_mock_session(
            200,
            json_data={
                "status": {"statusCode": 0},
                "payload": {"otpKey": "otp123"},
            },
            headers={"xid": "xid-val", "sid": "tmp-sid"},
        )
        client._session = session
        payload = await client.login_with_password()
        assert client.otp_key == "otp123"
        assert client.otp_xid == "xid-val"
        # session_id should NOT be set from a partial OTP login
        assert client.session_id is None

    async def test_send_otp(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"sent": True}},
        )
        client._session = session
        client.otp_key = "k1"
        client.otp_xid = "x1"
        result = await client.send_otp("EMAIL")
        assert result["sent"] is True
        assert client.notify_type == "EMAIL"

    async def test_verify_otp_success(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {}},
            headers={"sid": "otp-sid", "rmtoken": "otp-rt"},
        )
        client._session = session
        client.otp_key = "k1"
        client.otp_xid = "x1"
        sid, rt = await client.verify_otp("123456")
        assert sid == "otp-sid"
        assert rt == "otp-rt"

    async def test_verify_otp_missing_sid_raises(self, client):
        from uniclaw.errors import AuthError

        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {}},
            headers={},  # no sid
        )
        client._session = session
        client.otp_key = "k1"
        client.otp_xid = "x1"
        with pytest.raises(AuthError, match="No sid/rmtoken"):
            await client.verify_otp("123456")

    async def test_complete_login_with_otp_success(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {}},
            headers={"sid": "final-sid", "rmtoken": "final-rt"},
        )
        client._session = session
        sid = await client.complete_login_with_otp("otp-sid", "otp-rt")
        assert sid == "final-sid"
        assert client.session_id == "final-sid"
        assert client.refresh_token == "final-rt"

    async def test_complete_login_with_otp_no_sid_raises(self, client):
        from uniclaw.errors import AuthError

        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {}},
            headers={},
        )
        client._session = session
        with pytest.raises(AuthError, match="No final sid"):
            await client.complete_login_with_otp("s", "r")


# Source: tests/test_kia_client.py
class TestRefreshWithToken:
    async def test_refresh_success(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {}},
            headers={"sid": "refreshed-sid", "rmtoken": "refreshed-rt"},
        )
        client._session = session
        result = await client.refresh_with_token()
        assert result is True
        assert client.session_id == "refreshed-sid"

    async def test_refresh_no_token_returns_false(self, client):
        client.refresh_token = None
        result = await client.refresh_with_token()
        assert result is False

    async def test_refresh_otp_required_returns_false(self, client):
        session = make_mock_session(
            200,
            json_data={
                "status": {"statusCode": 0},
                "payload": {"otpKey": "otp-again"},
            },
            headers={"xid": "xid2"},
        )
        client._session = session
        result = await client.refresh_with_token()
        assert result is False
        assert client.otp_key == "otp-again"

    async def test_refresh_exception_returns_false(self, client):
        session = make_mock_session(200, text="<broken>")
        client._session = session
        result = await client.refresh_with_token()
        assert result is False


# Source: tests/test_kia_client.py
class TestVehicleDiscovery:
    async def test_get_vehicles(self, client):
        vehicles_payload = {
            "vehicleSummary": [
                {"vehicleIdentifier": "VIN1", "vehicleKey": "vk1", "nickName": "My Kia"},
                {"vehicleIdentifier": "VIN2", "vehicleKey": "vk2", "nickName": "Kia 2"},
            ]
        }
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": vehicles_payload},
        )
        client._session = session
        result = await client.get_vehicles()
        assert len(result) == 2
        assert client.vehicles == result
        assert result[0]["vehicleIdentifier"] == "VIN1"

    def test_find_vehicle_key_found(self, client):
        client.vehicles = [
            {"vehicleIdentifier": "VIN1", "vehicleKey": "vk1"},
        ]
        assert client.find_vehicle_key("VIN1") == "vk1"

    def test_find_vehicle_key_not_found(self, client):
        from uniclaw.errors import VehicleApiError

        client.vehicles = []
        with pytest.raises(VehicleApiError, match="not found"):
            client.find_vehicle_key("NOPE")


# Source: tests/test_kia_client.py
class TestVehicleStatus:
    @pytest.fixture(autouse=True)
    def _setup_vehicle(self, client):
        client.vehicles = [
            {"vehicleIdentifier": "VIN1", "vehicleKey": "vk1"},
        ]

    async def test_get_cached_vehicle_status(self, client):
        status_payload = {
            "vehicleInfoList": [{"lastVehicleInfo": {"odo": 5000}}]
        }
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": status_payload},
        )
        client._session = session
        result = await client.get_cached_vehicle_status("VIN1")
        assert result["lastVehicleInfo"]["odo"] == 5000

    async def test_get_cached_vehicle_status_empty_raises(self, client):
        from uniclaw.errors import VehicleApiError

        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"vehicleInfoList": []}},
        )
        client._session = session
        with pytest.raises(VehicleApiError, match="No vehicle info"):
            await client.get_cached_vehicle_status("VIN1")

    async def test_request_vehicle_data_sync(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"xid": "sync-1"}},
        )
        client._session = session
        result = await client.request_vehicle_data_sync("VIN1")
        assert result["xid"] == "sync-1"
        assert client.last_action == result


# Source: tests/test_kia_client.py
class TestDoorLockUnlock:
    @pytest.fixture(autouse=True)
    def _setup_vehicle(self, client):
        client.vehicles = [
            {"vehicleIdentifier": "VIN1", "vehicleKey": "vk1"},
        ]

    async def test_lock_success(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"xid": "lock-1"}},
        )
        client._session = session
        result = await client.lock("VIN1")
        assert result["xid"] == "lock-1"
        assert client.last_action == result

    async def test_unlock_success(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"xid": "unlock-1"}},
        )
        client._session = session
        result = await client.unlock("VIN1")
        assert result["xid"] == "unlock-1"
        assert client.last_action == result

    async def test_lock_unknown_vehicle(self, client):
        from uniclaw.errors import VehicleApiError

        with pytest.raises(VehicleApiError, match="not found"):
            await client.lock("NOPE")


# Source: tests/test_kia_client.py
class TestClimateControl:
    @pytest.fixture(autouse=True)
    def _setup_vehicle(self, client):
        client.vehicles = [
            {"vehicleIdentifier": "VIN1", "vehicleKey": "vk1"},
        ]

    async def test_start_climate_defaults(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"xid": "clim-1"}},
        )
        client._session = session
        result = await client.start_climate("VIN1")
        assert result["xid"] == "clim-1"
        assert client.last_action == result

    async def test_start_climate_with_options(self, client):
        from providers.kia.client import SeatSetting

        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"xid": "clim-2"}},
        )
        client._session = session
        result = await client.start_climate(
            "VIN1",
            set_temp=68,
            defrost=True,
            climate=True,
            heating=True,
            steering_wheel_heat=1,
            duration=10,
            driver_seat=SeatSetting.HEAT_HIGH,
            passenger_seat=SeatSetting.COOL_LOW,
        )
        assert result["xid"] == "clim-2"

    async def test_stop_climate(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"xid": "stop-1"}},
        )
        client._session = session
        result = await client.stop_climate("VIN1")
        assert result["xid"] == "stop-1"
        assert client.last_action == result


# Source: tests/test_kia_client.py
class TestCharging:
    @pytest.fixture(autouse=True)
    def _setup_vehicle(self, client):
        client.vehicles = [
            {"vehicleIdentifier": "VIN1", "vehicleKey": "vk1"},
        ]

    async def test_start_charge(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"xid": "ch-1"}},
        )
        client._session = session
        result = await client.start_charge("VIN1")
        assert result["xid"] == "ch-1"
        assert client.last_action == result

    async def test_stop_charge(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"xid": "ch-stop"}},
        )
        client._session = session
        result = await client.stop_charge("VIN1")
        assert result["xid"] == "ch-stop"

    async def test_set_charge_limits(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {}},
        )
        client._session = session
        result = await client.set_charge_limits("VIN1", ac_limit=80, dc_limit=90)
        assert isinstance(result, dict)


# Source: tests/test_kia_client.py
class TestActionStatus:
    @pytest.fixture(autouse=True)
    def _setup_vehicle(self, client):
        client.vehicles = [
            {"vehicleIdentifier": "VIN1", "vehicleKey": "vk1"},
        ]

    async def test_check_no_last_action(self, client):
        client.last_action = None
        assert await client.check_last_action_finished("VIN1") is True

    async def test_check_no_xid(self, client):
        client.last_action = {"noXid": True}
        assert await client.check_last_action_finished("VIN1") is True

    async def test_check_action_finished(self, client):
        client.last_action = {"xid": "act-1"}
        session = make_mock_session(
            200,
            json_data={
                "status": {"statusCode": 0},
                "payload": {"remoteStatus": 0},
            },
        )
        client._session = session
        result = await client.check_last_action_finished("VIN1")
        assert result is True

    async def test_check_action_not_finished(self, client):
        client.last_action = {"xid": "act-2"}
        session = make_mock_session(
            200,
            json_data={
                "status": {"statusCode": 0},
                "payload": {"remoteStatus": 1},  # non-zero = not done
            },
        )
        client._session = session
        result = await client.check_last_action_finished("VIN1")
        assert result is False


# Source: tests/test_kia_client.py
class TestSessionPersistence:
    def test_save_and_load_session(self, client):
        from providers.kia.client import KiaClient

        client.session_id = "persist-sid"
        client.refresh_token = "persist-rt"

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            path = f.name

        try:
            client.save_session(path)

            loaded = KiaClient.load_session(
                path, username="u", password="p"
            )
            assert loaded.device_id == client.device_id
            assert loaded.refresh_token == "persist-rt"
            assert loaded.session_id == "persist-sid"
        finally:
            os.unlink(path)

    def test_load_session_no_file(self):
        from providers.kia.client import KiaClient

        loaded = KiaClient.load_session(
            "/tmp/nonexistent_uniclaw_test.json",
            username="u",
            password="p",
        )
        # Should create a client with no saved session
        assert loaded.session_id is None
        assert loaded.refresh_token is None

    def test_save_session_permissions(self, client):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            path = f.name
        try:
            client.save_session(path)
            mode = os.stat(path).st_mode & 0o777
            assert mode == 0o600
        finally:
            os.unlink(path)


# Source: tests/test_kia_client.py
class TestSeatPayload:
    def test_seat_off(self):
        from providers.kia.client import SeatSetting, _seat_payload

        result = _seat_payload(SeatSetting.OFF)
        assert result["heatVentType"] == 0
        assert result["heatVentLevel"] == 1
        assert result["heatVentStep"] == 0

    def test_seat_heat_high(self):
        from providers.kia.client import SeatSetting, _seat_payload

        result = _seat_payload(SeatSetting.HEAT_HIGH)
        assert result["heatVentType"] == 1
        assert result["heatVentLevel"] == 4
        assert result["heatVentStep"] == 1

    def test_seat_cool_medium(self):
        from providers.kia.client import SeatSetting, _seat_payload

        result = _seat_payload(SeatSetting.COOL_MEDIUM)
        assert result["heatVentType"] == 2
        assert result["heatVentLevel"] == 3
        assert result["heatVentStep"] == 2


# Source: tests/test_kia_client.py
class TestOtpHeaders:
    def test_otp_headers_include_otp_fields(self, client):
        client.otp_key = "okey"
        client.otp_xid = "oxid"
        client.notify_type = "SMS"
        client.session_id = "sid-should-be-excluded"
        client.refresh_token = "rt-should-be-excluded"

        h = client._otp_headers()
        assert h["otpkey"] == "okey"
        assert h["xid"] == "oxid"
        assert h["notifytype"] == "SMS"
        # OTP headers must NOT include sid/rmtoken
        assert "sid" not in h
        assert "rmtoken" not in h

    def test_otp_headers_restore_state(self, client):
        """_otp_headers must restore session_id/refresh_token after building."""
        client.session_id = "orig-sid"
        client.refresh_token = "orig-rt"
        client.otp_key = "k"
        client._otp_headers()
        assert client.session_id == "orig-sid"
        assert client.refresh_token == "orig-rt"


# Source: tests/test_kia_client.py
class TestAuthBody:
    def test_auth_body_structure(self, client):
        body = client._auth_body()
        assert body["deviceKey"] == "test-device-id"
        assert body["deviceType"] == 2
        assert body["userCredential"]["userId"] == "user@example.com"
        assert body["userCredential"]["password"] == "secret"
        assert body["tncFlag"] == 1


# Source: tests/test_kia_client.py
class TestPostGet:
    async def test_post_calls_session(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"ok": True}},
        )
        client._session = session
        data = await client._post("test/endpoint", {"key": "val"})
        assert data["payload"]["ok"] is True
        session.post.assert_called_once()

    async def test_get_calls_session(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {"ok": True}},
        )
        client._session = session
        data = await client._get("test/endpoint")
        assert data["payload"]["ok"] is True
        session.get.assert_called_once()

    async def test_post_with_extra_headers(self, client):
        session = make_mock_session(
            200,
            json_data={"status": {"statusCode": 0}, "payload": {}},
        )
        client._session = session
        await client._post(
            "ep", {"k": "v"}, extra_headers={"X-Custom": "yes"}, vehicle_key="vk"
        )
        call_kwargs = session.post.call_args
        assert "X-Custom" in call_kwargs.kwargs.get("headers", call_kwargs[1].get("headers", {}))


# Source: tests/test_provider.py
class TestKiaProvider:
    async def test_provider_type(self, mock_kia_provider):
        assert mock_kia_provider.provider_type == "kia"

    async def test_authenticated(self, mock_kia_provider):
        assert mock_kia_provider.authenticated is True

    async def test_get_vehicles(self, mock_kia_provider):
        vehicles = await mock_kia_provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "TEST123"
        assert vehicles[0].provider_type == "kia"

    async def test_get_vehicle_status(self, mock_kia_provider, mock_kia_client):
        status = await mock_kia_provider.get_vehicle_status("TEST123")
        assert status["battery_percent"] == 78
        assert status["doors_locked"] is True
        assert status["ev_range_miles"] == 215.5
        mock_kia_client.get_cached_vehicle_status.assert_called_once_with("TEST123")

    async def test_lock(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.lock("TEST123")
        mock_kia_client.lock.assert_called_once_with("TEST123")

    async def test_unlock(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.unlock("TEST123")
        mock_kia_client.unlock.assert_called_once_with("TEST123")

    async def test_start_climate(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.start_climate("TEST123", temp=68, defrost=True)
        mock_kia_client.start_climate.assert_called_once()

    async def test_stop_climate(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.stop_climate("TEST123")
        mock_kia_client.stop_climate.assert_called_once_with("TEST123")

    async def test_start_charge(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.start_charge("TEST123")
        mock_kia_client.start_charge.assert_called_once_with("TEST123")

    async def test_stop_charge(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.stop_charge("TEST123")
        mock_kia_client.stop_charge.assert_called_once_with("TEST123")

    async def test_set_charge_limits(self, mock_kia_provider, mock_kia_client):
        await mock_kia_provider.set_charge_limits("TEST123", ac=80, dc=90)
        mock_kia_client.set_charge_limits.assert_called_once_with(
            vehicle_id="TEST123", ac_limit=80, dc_limit=90
        )

    async def test_check_action_status(self, mock_kia_provider, mock_kia_client):
        result = await mock_kia_provider.check_action_status("TEST123")
        assert result is True


# Source: tests/test_client_deep_1.py
class TestKiaAuthManager:
    """Tests for providers.kia.auth.AuthManager."""

    def _make(self):
        from providers.kia.auth import AuthManager

        with patch("providers.kia.auth.KiaClient") as MockKiaClient:
            mock_client = MagicMock()
            mock_client.session_id = None
            mock_client.refresh_token = None
            mock_client.device_id = "test-device"
            mock_client.otp_key = None
            MockKiaClient.load_session.return_value = mock_client
            am = AuthManager(
                username="user",
                password="pass",
                vehicle_id="VID1",
                token_path="/tmp/test_session.json",
                default_notify="EMAIL",
            )
        return am

    # -- Line 55: otp_destination property
    def test_otp_destination(self):
        am = self._make()
        assert am.otp_destination is None
        am._otp_destination = "test@example.com"
        assert am.otp_destination == "test@example.com"

    # -- Line 63: login_error property
    def test_login_error(self):
        am = self._make()
        assert am.login_error is None
        am._login_error = "some error"
        assert am.login_error == "some error"

    # -- Line 68: authenticated property
    def test_authenticated_property(self):
        am = self._make()
        assert am.authenticated is False
        am._authenticated = True
        assert am.authenticated is True

    # -- Lines 72, 76-79: ensure_authenticated already auth / lock re-check
    @pytest.mark.asyncio
    async def test_ensure_authenticated_already_auth(self):
        am = self._make()
        am._authenticated = True
        result = await am.ensure_authenticated()
        assert result is True

    @pytest.mark.asyncio
    async def test_ensure_authenticated_lock_recheck(self):
        """Test that within the lock, we re-check _authenticated."""
        am = self._make()
        am._authenticated = False

        async def side_effect():
            am._authenticated = True  # simulate another coroutine authenticating

        am._do_login = AsyncMock(side_effect=side_effect)
        result = await am.ensure_authenticated()
        assert result is True

    @pytest.mark.asyncio
    async def test_ensure_authenticated_auth_error(self):
        am = self._make()
        am._authenticated = False
        am._do_login = AsyncMock(side_effect=AuthError("bad creds"))
        result = await am.ensure_authenticated()
        assert result is False
        assert am.login_error == "bad creds"

    # -- Lines 105-158: _do_login full OTP flow
    @pytest.mark.asyncio
    async def test_do_login_saved_session_works(self):
        """Saved session works — no OTP needed."""
        am = self._make()
        am.client.session_id = "saved-sid"
        am.client.get_vehicles = AsyncMock(return_value=[{"vehicleIdentifier": "VID1"}])
        await am._do_login()
        assert am._authenticated is True

    @pytest.mark.asyncio
    async def test_do_login_saved_session_expired_refresh_works(self):
        """Saved session expired, refresh token works."""
        am = self._make()
        am.client.session_id = "saved-sid"
        am.client.get_vehicles = AsyncMock(side_effect=[Exception("expired"), [{"vehicleIdentifier": "VID1"}]])
        am.client.refresh_token = "rtok"
        am.client.refresh_with_token = AsyncMock(return_value=True)
        am.client.save_session = MagicMock()
        await am._do_login()
        assert am._authenticated is True

    @pytest.mark.asyncio
    async def test_do_login_refresh_fails_password_succeeds(self):
        """Refresh fails, password login succeeds without OTP."""
        am = self._make()
        am.client.session_id = None
        am.client.refresh_token = "rtok"
        am.client.refresh_with_token = AsyncMock(return_value=False)
        am.client.login_with_password = AsyncMock(return_value={})
        # After login_with_password, session_id is set
        am.client.session_id = "new-sid"
        am.client.get_vehicles = AsyncMock(return_value=[{"vehicleIdentifier": "VID1"}])
        am.client.save_session = MagicMock()

        # Monkey-patch _do_login to simulate the flow
        # We need session_id to be set after login_with_password call
        original_login = am.client.login_with_password

        async def login_side_effect():
            am.client.session_id = "new-sid"
            return {}

        am.client.login_with_password = AsyncMock(side_effect=login_side_effect)
        await am._do_login()
        assert am._authenticated is True

    @pytest.mark.asyncio
    async def test_do_login_otp_flow(self):
        """Full OTP flow: password login fails, OTP required."""
        am = self._make()
        am.client.session_id = None
        am.client.refresh_token = None
        am.client.otp_key = None

        # login_with_password raises AuthError
        am.client.login_with_password = AsyncMock(side_effect=AuthError("need otp"))
        # After login failure, client.session_id is still None
        # And payload had no otpKey, so we attempt OTP anyway
        am.client.send_otp = AsyncMock()
        am.client.verify_otp = AsyncMock(return_value=("sid123", "rtok123"))
        am.client.complete_login_with_otp = AsyncMock()
        am.client.save_session = MagicMock()
        am.client.get_vehicles = AsyncMock(return_value=[{"vehicleIdentifier": "VID1"}])

        async def simulate_otp():
            # Wait a bit then submit OTP
            await asyncio.sleep(0.01)
            am.submit_otp("123456")

        task = asyncio.create_task(simulate_otp())
        await am._do_login()
        await task
        assert am._authenticated is True

    @pytest.mark.asyncio
    async def test_do_login_otp_timeout(self):
        """OTP timeout raises OtpTimeout."""
        am = self._make()
        am.client.session_id = None
        am.client.refresh_token = None
        am.client.otp_key = None
        am.client.login_with_password = AsyncMock(side_effect=AuthError("need otp"))
        am.client.send_otp = AsyncMock()

        with patch("asyncio.wait_for", side_effect=asyncio.TimeoutError):
            with pytest.raises(OtpTimeout, match="No OTP code provided"):
                await am._do_login()
        assert am._otp_pending is False

    @pytest.mark.asyncio
    async def test_do_login_send_otp_fails(self):
        """send_otp failure raises AuthError."""
        am = self._make()
        am.client.session_id = None
        am.client.refresh_token = None
        am.client.otp_key = None
        am.client.login_with_password = AsyncMock(side_effect=AuthError("need otp"))
        am.client.send_otp = AsyncMock(side_effect=Exception("send failed"))

        with pytest.raises(AuthError, match="Failed to send OTP"):
            await am._do_login()

    @pytest.mark.asyncio
    async def test_do_login_otp_with_otp_key_in_payload(self):
        """Login payload contains otpKey — OTP flow triggered."""
        am = self._make()
        am.client.session_id = None
        am.client.refresh_token = None
        am.client.otp_key = "otp-key-123"

        am.client.login_with_password = AsyncMock(return_value={"otpKey": "otp-key-123"})
        am.client.send_otp = AsyncMock()
        am.client.verify_otp = AsyncMock(return_value=("sid2", "rt2"))
        am.client.complete_login_with_otp = AsyncMock()
        am.client.save_session = MagicMock()
        am.client.get_vehicles = AsyncMock(return_value=[{"vehicleIdentifier": "VID1"}])

        async def simulate_otp():
            await asyncio.sleep(0.01)
            am.submit_otp("654321")

        task = asyncio.create_task(simulate_otp())
        await am._do_login()
        await task
        assert am._authenticated is True

    # -- Lines 170-171: _discover_vehicle without vehicle_id
    @pytest.mark.asyncio
    async def test_discover_vehicle_no_filter(self):
        am = self._make()
        am.vehicle_id = ""
        am.client.get_vehicles = AsyncMock(return_value=[{"vin": "V1"}])
        await am._discover_vehicle()
        am.client.get_vehicles.assert_awaited_once()

    # -- submit_otp brute-force protection
    def test_submit_otp_limit_exceeded(self):
        am = self._make()
        am._otp_pending = True
        am._max_otp_attempts = 2
        am.submit_otp("111")
        am.submit_otp("222")
        with pytest.raises(AuthError, match="Too many OTP attempts"):
            am.submit_otp("333")

    # -- Lines 201-202: refresh_session with _discover_vehicle failing
    @pytest.mark.asyncio
    async def test_refresh_session_discover_fails(self):
        am = self._make()
        am.client.refresh_with_token = AsyncMock(return_value=True)
        am.client.save_session = MagicMock()
        am.client.get_vehicles = AsyncMock(side_effect=Exception("discover fail"))
        result = await am.refresh_session()
        assert result is True  # refresh itself succeeded

    @pytest.mark.asyncio
    async def test_refresh_session_fails(self):
        am = self._make()
        am.client.refresh_with_token = AsyncMock(return_value=False)
        result = await am.refresh_session()
        assert result is False
        assert am._authenticated is False

    # -- invalidate
    def test_invalidate(self):
        am = self._make()
        am._authenticated = True
        am.client.session_id = "sid"
        am.invalidate()
        assert am._authenticated is False
        assert am.client.session_id is None

    # -- get_status
    def test_get_status(self):
        am = self._make()
        status = am.get_status()
        assert "authenticated" in status
        assert "otp_pending" in status
        assert "vehicle_id" in status


# Source: tests/test_client_deep_1.py
class TestKiaProviderDeep:
    """Tests for providers.kia.adapter.KiaProvider."""

    def _make(self):
        from providers.kia.adapter import KiaProvider

        with patch("providers.kia.adapter.AuthManager") as MockAM:
            mock_auth = MagicMock()
            mock_auth.authenticated = False
            mock_auth.otp_pending = False
            mock_auth.otp_destination = None
            mock_auth.login_error = None
            mock_auth.client = MagicMock()
            mock_auth.ensure_authenticated = AsyncMock(return_value=True)
            mock_auth.refresh_session = AsyncMock(return_value=True)
            mock_auth.get_status = MagicMock(return_value={"authenticated": False})
            MockAM.return_value = mock_auth
            provider = KiaProvider(
                username="user",
                password="pass",
                token_path="/tmp/test.json",
                otp_notify="EMAIL",
                vehicle_id_filter="VID1",
            )
        return provider

    # -- Lines 26-33: __init__ constructs properly
    def test_init(self):
        p = self._make()
        assert p._vehicle_id_filter == "VID1"

    # -- provider_type property
    def test_provider_type(self):
        p = self._make()
        assert p.provider_type == "kia"

    # -- Line 51: otp_pending property
    def test_otp_pending(self):
        p = self._make()
        p._auth.otp_pending = True
        assert p.otp_pending is True

    # -- Line 55: login_error property
    def test_login_error(self):
        from providers.kia.adapter import KiaProvider
        p = KiaProvider.__new__(KiaProvider)
        auth = MagicMock()
        auth.login_error = "err"
        p._auth = auth
        assert p.login_error == "err"

    # -- Line 60: authenticate
    @pytest.mark.asyncio
    async def test_authenticate(self):
        p = self._make()
        result = await p.authenticate()
        assert result is True

    # -- Line 63: submit_otp
    def test_submit_otp(self):
        p = self._make()
        p.submit_otp("123456")
        p._auth.submit_otp.assert_called_once_with("123456")

    # -- Line 66: refresh_session
    @pytest.mark.asyncio
    async def test_refresh_session(self):
        p = self._make()
        result = await p.refresh_session()
        assert result is True

    # -- Line 69: invalidate
    def test_invalidate(self):
        p = self._make()
        p.invalidate()
        p._auth.invalidate.assert_called_once()

    # -- get_auth_status
    def test_get_auth_status(self):
        p = self._make()
        status = p.get_auth_status()
        assert "authenticated" in status

    # -- Line 82: get_vehicles with filter
    @pytest.mark.asyncio
    async def test_get_vehicles_with_filter(self):
        p = self._make()
        p._auth.client.get_vehicles = AsyncMock(return_value=[
            {"vehicleIdentifier": "VID1", "nickName": "MyKia", "modelName": "EV6", "modelYear": "2023"},
            {"vehicleIdentifier": "VID2", "nickName": "Other", "modelName": "K5", "modelYear": "2022"},
        ])
        result = await p.get_vehicles()
        assert len(result) == 1
        assert result[0].id == "VID1"

    @pytest.mark.asyncio
    async def test_get_vehicles_no_filter(self):
        p = self._make()
        p._vehicle_id_filter = ""
        p._auth.client.get_vehicles = AsyncMock(return_value=[
            {"vehicleIdentifier": "VID1", "nickName": "MyKia", "modelName": "EV6", "modelYear": "2023"},
            {"vehicleIdentifier": "VID2", "nickName": "Other", "modelName": "K5", "modelYear": "2022"},
        ])
        result = await p.get_vehicles()
        assert len(result) == 2

    # -- get_vehicle_status
    @pytest.mark.asyncio
    async def test_get_vehicle_status(self):
        p = self._make()
        p._auth.client.get_cached_vehicle_status = AsyncMock(return_value={
            "lastVehicleInfo": {
                "vehicleStatusRpt": {
                    "vehicleStatus": {
                        "evStatus": {"batteryStatus": 80},
                        "doorStatus": {},
                        "climate": {},
                    }
                },
                "location": {"coord": {}},
            }
        })
        result = await p.get_vehicle_status("VID1")
        assert "battery_percent" in result

    # -- refresh_vehicle_data
    @pytest.mark.asyncio
    async def test_refresh_vehicle_data(self):
        p = self._make()
        p._auth.client.request_vehicle_data_sync = AsyncMock()
        await p.refresh_vehicle_data("VID1")
        p._auth.client.request_vehicle_data_sync.assert_awaited_once_with("VID1")

    # -- lock
    @pytest.mark.asyncio
    async def test_lock(self):
        p = self._make()
        p._auth.client.lock = AsyncMock()
        await p.lock("VID1")
        p._auth.client.lock.assert_awaited_once_with("VID1")

    # -- unlock
    @pytest.mark.asyncio
    async def test_unlock(self):
        p = self._make()
        p._auth.client.unlock = AsyncMock()
        await p.unlock("VID1")
        p._auth.client.unlock.assert_awaited_once_with("VID1")

    # -- start_climate with all options
    @pytest.mark.asyncio
    async def test_start_climate(self):
        p = self._make()
        p._auth.client.start_climate = AsyncMock()
        await p.start_climate(
            "VID1", temp=72, defrost=True, heating=True,
            duration=10, steering_wheel_heat=1,
            driver_seat=4, passenger_seat=0, left_rear_seat=0, right_rear_seat=0,
        )
        p._auth.client.start_climate.assert_awaited_once()

    # -- stop_climate
    @pytest.mark.asyncio
    async def test_stop_climate(self):
        p = self._make()
        p._auth.client.stop_climate = AsyncMock()
        await p.stop_climate("VID1")
        p._auth.client.stop_climate.assert_awaited_once_with("VID1")

    # -- start_charge
    @pytest.mark.asyncio
    async def test_start_charge(self):
        p = self._make()
        p._auth.client.start_charge = AsyncMock()
        await p.start_charge("VID1")
        p._auth.client.start_charge.assert_awaited_once_with("VID1")

    # -- stop_charge
    @pytest.mark.asyncio
    async def test_stop_charge(self):
        p = self._make()
        p._auth.client.stop_charge = AsyncMock()
        await p.stop_charge("VID1")
        p._auth.client.stop_charge.assert_awaited_once_with("VID1")

    # -- set_charge_limits
    @pytest.mark.asyncio
    async def test_set_charge_limits(self):
        p = self._make()
        p._auth.client.set_charge_limits = AsyncMock()
        await p.set_charge_limits("VID1", ac=80, dc=90)
        p._auth.client.set_charge_limits.assert_awaited_once()

    # -- check_action_status
    @pytest.mark.asyncio
    async def test_check_action_status(self):
        p = self._make()
        p._auth.client.check_last_action_finished = AsyncMock(return_value=True)
        result = await p.check_action_status("VID1")
        assert result is True

    # -- Line 158: start_keepalive creates a task
    @pytest.mark.asyncio
    async def test_start_keepalive(self):
        p = self._make()
        with patch("asyncio.create_task") as mock_ct:
            await p.start_keepalive()
            mock_ct.assert_called_once()

    # -- Lines 161-173: _keepalive_loop
    @pytest.mark.asyncio
    async def test_keepalive_loop_success(self):
        p = self._make()
        call_count = 0

        async def mock_sleep(seconds):
            nonlocal call_count
            call_count += 1
            if call_count > 1:
                raise asyncio.CancelledError()

        p._auth.refresh_session = AsyncMock(return_value=True)
        with patch("asyncio.sleep", side_effect=mock_sleep):
            with pytest.raises(asyncio.CancelledError):
                await p._keepalive_loop()

    @pytest.mark.asyncio
    async def test_keepalive_loop_failure(self):
        p = self._make()
        call_count = 0

        async def mock_sleep(seconds):
            nonlocal call_count
            call_count += 1
            if call_count > 1:
                raise asyncio.CancelledError()

        p._auth.refresh_session = AsyncMock(return_value=False)
        with patch("asyncio.sleep", side_effect=mock_sleep):
            with pytest.raises(asyncio.CancelledError):
                await p._keepalive_loop()

    @pytest.mark.asyncio
    async def test_keepalive_loop_exception(self):
        p = self._make()
        call_count = 0

        async def mock_sleep(seconds):
            nonlocal call_count
            call_count += 1
            if call_count > 1:
                raise asyncio.CancelledError()

        p._auth.refresh_session = AsyncMock(side_effect=Exception("boom"))
        with patch("asyncio.sleep", side_effect=mock_sleep):
            with pytest.raises(asyncio.CancelledError):
                await p._keepalive_loop()

    # -- Line 176: close
    @pytest.mark.asyncio
    async def test_close(self):
        p = self._make()
        p._auth.client.close = AsyncMock()
        await p.close()
        p._auth.client.close.assert_awaited_once()

    # -- Line 250: _deep_get traversal
    def test_deep_get(self):
        from providers.kia.adapter import _deep_get
        data = {"a": {"b": {"c": 42}}}
        assert _deep_get(data, "a.b.c") == 42
        assert _deep_get(data, "a.b.d") is None
        assert _deep_get(data, "a.b.d", "default") == "default"
        assert _deep_get(data, "x.y.z") is None
        # Non-dict in path
        assert _deep_get({"a": 5}, "a.b") is None

    # -- Lines 259-260: _safe_list_get
    def test_safe_list_get(self):
        from providers.kia.adapter import _safe_list_get
        assert _safe_list_get([1, 2, 3], 0) == 1
        assert _safe_list_get([1, 2, 3], 5) is None
        assert _safe_list_get([], 0) is None
        assert _safe_list_get(None, 0) is None

    # -- _parse_status comprehensive
    def test_parse_status_full(self):
        from providers.kia.adapter import KiaProvider
        raw = {
            "lastVehicleInfo": {
                "vehicleStatusRpt": {
                    "vehicleStatus": {
                        "evStatus": {
                            "batteryStatus": 85,
                            "batteryCharge": True,
                            "batteryPlugin": 1,
                            "batteryPrecondition": False,
                            "remainChargeTime": [
                                {"timeInterval": {"value": 120}}
                            ],
                            "targetSOC": [
                                {"plugType": 0, "targetSOClevel": 80},
                                {"plugType": 1, "targetSOClevel": 90},
                            ],
                            "drvDistance": [
                                {
                                    "rangeByFuel": {
                                        "evModeRange": {"value": 200},
                                        "gasModeRange": {"value": 300},
                                        "totalAvailableRange": {"value": 500},
                                    }
                                }
                            ],
                        },
                        "doorLock": True,
                        "doorStatus": {
                            "frontLeft": 0,
                            "frontRight": 0,
                            "backLeft": 0,
                            "backRight": 0,
                            "trunk": 0,
                            "hood": 0,
                        },
                        "engine": False,
                        "climate": {
                            "airCtrl": True,
                            "airTemp": {"value": "72"},
                            "defrost": False,
                        },
                        "batteryStatus": {"stateOfCharge": 95},
                        "tirePressure": {"all": 0},
                        "lowFuelLight": False,
                        "syncDate": {"utc": "2024-01-01T00:00:00Z"},
                    }
                },
                "location": {"coord": {"lat": 37.7, "lon": -122.4}},
            },
            "vehicleConfig": {
                "vehicleDetail": {"vehicle": {"mileage": 15000}}
            },
        }
        result = KiaProvider._parse_status(raw)
        assert result["battery_percent"] == 85
        assert result["is_charging"] is True
        assert result["charge_limits"]["dc"] == 80
        assert result["charge_limits"]["ac"] == 90
        assert result["ev_range_miles"] == 200
        assert result["total_range_miles"] == 500
        assert result["doors_locked"] is True
        assert result["climate_on"] is True
        assert result["location"]["lat"] == 37.7
        assert result["odometer"] == 15000
        assert result["charge_remaining_minutes"] == 120


# Source: tests/test_adapter_auth_guards.py
class TestKiaAuthManagerGaps:

    @pytest.fixture
    def auth_mgr(self):
        from providers.kia.auth import AuthManager
        mgr = AuthManager.__new__(AuthManager)
        mgr.client = AsyncMock()
        mgr.vehicle_id = "V1"
        mgr.token_path = "/tmp/test_session.json"
        mgr.default_notify = "EMAIL"
        mgr._authenticated = False
        mgr._otp_pending = False
        mgr._otp_destination = None
        mgr._otp_event = asyncio.Event()
        mgr._otp_code = None
        mgr._login_lock = asyncio.Lock()
        mgr._login_error = None
        mgr._otp_attempts = 0
        mgr._max_otp_attempts = 5
        return mgr

    @pytest.mark.asyncio
    async def test_ensure_authenticated_double_check(self, auth_mgr):
        """Line 72: double-check inside lock."""
        auth_mgr._authenticated = True
        result = await auth_mgr.ensure_authenticated()
        assert result is True

    @pytest.mark.asyncio
    async def test_do_login_refresh_token_works(self, auth_mgr):
        """Line 105: refresh token doesn't work, falls back."""
        auth_mgr.client.session_id = None
        auth_mgr.client.refresh_token = "rm_tok"
        auth_mgr.client.refresh_with_token = AsyncMock(return_value=False)
        auth_mgr.client.login_with_password = AsyncMock(return_value={})
        auth_mgr.client.otp_key = None
        auth_mgr.client.send_otp = AsyncMock()

        # Will enter OTP wait -> timeout
        with pytest.raises(OtpTimeout):
            with patch("asyncio.wait_for", side_effect=asyncio.TimeoutError):
                await auth_mgr._do_login()

    @pytest.mark.asyncio
    async def test_do_login_session_obtained_without_otp(self, auth_mgr):
        """Lines 115-119: session obtained without OTP."""
        auth_mgr.client.session_id = None
        auth_mgr.client.refresh_token = None

        async def mock_login():
            auth_mgr.client.session_id = "sid123"
            return {}

        auth_mgr.client.login_with_password = mock_login
        auth_mgr.client.save_session = MagicMock()
        auth_mgr.client.get_vehicles = AsyncMock(return_value=[])

        await auth_mgr._do_login()
        assert auth_mgr._authenticated is True


# Source: tests/test_adapter_auth_guards.py
class TestKiaClientGaps:

    @pytest.fixture
    def client(self):
        from providers.kia.client import KiaClient
        c = KiaClient.__new__(KiaClient)
        c.username = "test"
        c.password = "pass"
        c.device_id = "dev123"
        c.session_id = "sid"
        c.refresh_token = "rt"
        c.otp_key = None
        c.otp_xid = None
        c.vin = None
        c._session = None
        c._ssl = False
        return c

    @pytest.mark.asyncio
    async def test_get_method_with_extra_headers(self, client):
        """Line 167: extra_headers branch in _get."""
        mock_session = AsyncMock()
        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.headers = {}
        mock_resp.text = AsyncMock(return_value='{"result": "ok"}')
        mock_resp.__aenter__ = AsyncMock(return_value=mock_resp)
        mock_resp.__aexit__ = AsyncMock()

        mock_session.get = MagicMock(return_value=mock_resp)
        client._session = mock_session

        with patch.object(client, '_ensure_session', return_value=mock_session):
            with patch.object(client, '_handle_response', return_value={"ok": True}):
                result = await client._get(
                    "test/endpoint",
                    extra_headers={"X-Custom": "value"}
                )
                assert result == {"ok": True}

    def test_save_session_chmod_failure(self, client, tmp_path):
        """Lines 560-561: OSError on chmod is caught."""
        session_file = tmp_path / "session.json"

        with patch("os.chmod", side_effect=OSError("perm denied")):
            client.save_session(str(session_file))

        # Should still save the file despite chmod failure
        assert session_file.exists()

    @pytest.mark.asyncio
    async def test_refresh_with_token_returns_false(self, client):
        """Line 360: no session_id after refresh -> returns False."""
        client.refresh_token = "some_token"

        async def mock_post(endpoint, body):
            return {"payload": {}, "_resp_headers": {}}

        with patch.object(client, '_post', side_effect=mock_post):
            with patch.object(client, '_extract_auth_headers'):
                client.session_id = None
                result = await client.refresh_with_token()
                assert result is False


# Source: tests/test_adapter_auth_guards.py
class TestKiaAdapterGaps:
    """Line 51: otp_destination property."""

    def test_otp_destination(self):
        from providers.kia.adapter import KiaProvider

        provider = KiaProvider.__new__(KiaProvider)
        provider._auth = MagicMock()
        provider._auth.otp_destination = "EMAIL"
        assert provider.otp_destination == "EMAIL"

