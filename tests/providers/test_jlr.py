"""Tests for the JLR (Jaguar Land Rover) provider adapter.

Source: providers/jlr/adapter.py
"""

import asyncio
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.provider import VehicleInfo, VehicleProvider
from tests.providers.conftest import (
    install_mock_module,
    cleanup_modules,
    assert_normalized_status,
    EXPECTED_STATUS_KEYS,
    EXPECTED_DOOR_KEYS,
)

VID = "TEST_VIN_123"

pytestmark = pytest.mark.asyncio


# ── Module Mocking ────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def setup_jlr_mocks():
    install_mock_module("jlrpy")
    yield
    cleanup_modules("jlrpy", "providers.jlr", "src.providers.jlr")


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestJlrAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

    @pytest.fixture
    def provider(self):
        from providers.jlr.adapter import JlrProvider

        p = JlrProvider(username="user", password="pass")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "jlr"
        assert isinstance(provider, VehicleProvider)

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False
        assert provider.otp_destination is None
        assert provider.login_error is None

    def test_get_auth_status(self, provider):
        status = provider.get_auth_status()
        assert "authenticated" in status
        assert "otp_pending" in status

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False

    def test_submit_otp_noop(self):
        from providers.jlr.adapter import JlrProvider

        provider = JlrProvider.__new__(JlrProvider)
        provider._authenticated = True
        provider._login_error = None
        provider._keepalive_task = None
        provider.submit_otp("123456")

    async def test_refresh_session(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = False
        obj._login_error = None
        obj._keepalive_task = None
        obj._vehicle_cache = {}

        mock_jlrpy = MagicMock()
        mock_jlrpy.Connection = MagicMock(return_value=MagicMock())
        with patch.dict(sys.modules, {"jlrpy": mock_jlrpy}):
            result = await obj.refresh_session()
            assert result is True
            assert obj._authenticated is True

    async def test_refresh_session_failure(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        obj._vehicle_cache = {}

        mock_jlrpy = MagicMock()
        mock_jlrpy.Connection = MagicMock(side_effect=RuntimeError("fail"))
        with patch.dict(sys.modules, {"jlrpy": mock_jlrpy}):
            result = await obj.refresh_session()
            assert result is False

    async def test_close_with_keepalive(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._connection = MagicMock()
        obj._vehicle_cache = {VID: MagicMock()}
        task = MagicMock()
        task.cancel = MagicMock()
        obj._keepalive_task = task

        await obj.close()
        task.cancel.assert_called_once()
        assert obj._connection is None
        assert obj._authenticated is False

    async def test_keepalive_loop(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None

        calls = 0

        async def fake():
            nonlocal calls
            calls += 1
            if calls == 1:
                return True
            if calls == 2:
                return False
            raise RuntimeError("x")

        obj.refresh_session = fake
        with patch("asyncio.sleep", new_callable=AsyncMock) as ms:
            ms.side_effect = [None, None, None, asyncio.CancelledError()]
            with pytest.raises(asyncio.CancelledError):
                await obj._keepalive_loop()

    async def test_start_keepalive(self):
        from providers.jlr.adapter import JlrProvider

        provider = JlrProvider.__new__(JlrProvider)
        provider._authenticated = True
        provider._login_error = None
        provider._keepalive_task = None

        async def _fake_loop():
            pass

        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()


# ── Adapter: Commands ───────────────────────────────────────────


class TestJlrAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge, set_charge_limits."""

    def _make_provider(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock()
        obj._connection = MagicMock()
        obj._vehicle_cache = {VID: mock_v}
        return obj, mock_v

    async def test_start_climate_type_error_fallback(self):
        obj, mock_v = self._make_provider()
        mock_v.remote_engine_start = MagicMock(side_effect=[TypeError("no temp param"), None])
        await obj.start_climate(VID, temp=72)
        assert mock_v.remote_engine_start.call_count == 2

    async def test_start_charge_attr_error(self):
        obj, mock_v = self._make_provider()
        mock_v.charging_start = MagicMock(side_effect=AttributeError("no method"))
        with pytest.raises(VehicleApiError, match="not supported"):
            await obj.start_charge(VID)

    async def test_stop_charge_attr_error(self):
        obj, mock_v = self._make_provider()
        mock_v.charging_stop = MagicMock(side_effect=AttributeError("no method"))
        with pytest.raises(VehicleApiError, match="not supported"):
            await obj.stop_charge(VID)

    async def test_set_charge_limits_attr_error(self):
        obj, mock_v = self._make_provider()
        mock_v.set_max_soc = MagicMock(side_effect=AttributeError("no method"))
        with pytest.raises(VehicleApiError, match="not supported"):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_check_action_status(self):
        obj, _ = self._make_provider()
        result = await obj.check_action_status(VID)
        assert result is True


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestJlrAdapterStatusParsing:
    """_parse_status() correctness."""

    def test_parse_status_kv_list_format(self):
        from providers.jlr.adapter import JlrProvider

        raw = {
            "vehicleStatus": [
                {"key": "EV_STATE_OF_CHARGE", "value": "80"},
                {"key": "EV_CHARGING_STATUS", "value": "true"},
                {"key": "EV_IS_PLUGGED_IN", "value": "true"},
                {"key": "EV_MINUTES_TO_FULLY_CHARGED", "value": "90"},
                {"key": "EV_RANGE_ON_BATTERY_KM", "value": "200"},
                {"key": "DISTANCE_TO_EMPTY_FUEL", "value": "300"},
                {"key": "DOOR_IS_ALL_DOORS_LOCKED", "value": "true"},
                {"key": "DOOR_FRONT_LEFT_LOCK_STATUS", "value": "1"},
                {"key": "CLIMATE_STATUS_OPERATING_STATUS", "value": "true"},
                {"key": "CLIMATE_STATUS_FFH_TEMPERATURE", "value": "22"},
                {"key": "POSITION_LATITUDE", "value": "51.5"},
                {"key": "POSITION_LONGITUDE", "value": "-0.1"},
                {"key": "ODOMETER", "value": "50000"},
                {"key": "VEHICLE_STATE_TYPE", "value": "true"},
                {"key": "BATTERY_VOLTAGE", "value": "12"},
                {"key": "TYRE_PRESSURE_WARNING", "value": "true"},
                {"key": "FUEL_LEVEL_PERC", "value": "false"},
                {"key": "EV_PRECONDITION_OPERATING_STATUS", "value": "true"},
            ]
        }
        status = JlrProvider._parse_status(raw)
        assert_normalized_status(status)
        assert status["battery_percent"] == 80
        assert status["is_charging"] is True
        assert status["doors_locked"] is True
        assert status["climate_on"] is True
        assert status["ev_range_miles"] is not None
        assert status["fuel_range_miles"] is not None
        assert status["total_range_miles"] is not None

    def test_parse_status_dict_format(self):
        from providers.jlr.adapter import JlrProvider

        raw = {
            "vehicleStatus": {
                "EV_STATE_OF_CHARGE": "75",
                "EV_CHARGING_STATUS": "false",
            }
        }
        status = JlrProvider._parse_status(raw)
        assert_normalized_status(status)
        assert status["battery_percent"] == 75
        assert status["is_charging"] is False

    def test_parse_status_empty(self):
        from providers.jlr.adapter import JlrProvider

        status = JlrProvider._parse_status({})
        assert_normalized_status(status)

    def test_parse_status_raw_list(self):
        from providers.jlr.adapter import JlrProvider

        raw = [
            {"key": "EV_STATE_OF_CHARGE", "value": "60"},
        ]
        status = JlrProvider._parse_status(raw)
        assert status["battery_percent"] == 60

    async def test_get_vehicle_status(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None

        mock_v = MagicMock()
        mock_v.get_status = MagicMock(return_value={"vehicleStatus": {}})
        obj._connection = MagicMock()
        obj._vehicle_cache = {VID: mock_v}

        result = await obj.get_vehicle_status(VID)
        assert_normalized_status(result)

    def test_parse_status_invalid_int_value(self):
        from providers.jlr.adapter import JlrProvider

        raw = {
            "vehicleStatus": [
                {"key": "EV_STATE_OF_CHARGE", "value": "not_a_number"},
                {"key": "EV_RANGE_ON_BATTERY_KM", "value": "bad"},
                {"key": "EV_CHARGING_STATUS", "value": "yes"},
                {"key": "CLIMATE_STATUS_FFH_TEMPERATURE", "value": "bad"},
            ]
        }
        status = JlrProvider._parse_status(raw)
        assert status["battery_percent"] is None
        assert status["ev_range_miles"] is None
        assert status["is_charging"] is True

    def test_parse_status_none_ev_range(self):
        from providers.jlr.adapter import JlrProvider

        raw = {"vehicleStatus": []}
        status = JlrProvider._parse_status(raw)
        assert status["total_range_miles"] is None

    def test_parse_status_climate_temp_none(self):
        from providers.jlr.adapter import JlrProvider

        raw = {
            "vehicleStatus": {
                "CLIMATE_STATUS_FFH_TEMPERATURE": None,
            }
        }
        status = JlrProvider._parse_status(raw)
        assert status["climate_temp"] is None

    def test_parse_status_bool_with_string_values(self):
        from providers.jlr.adapter import JlrProvider

        raw = {
            "vehicleStatus": [
                {"key": "EV_CHARGING_STATUS", "value": "false"},
                {"key": "EV_IS_PLUGGED_IN", "value": "on"},
                {"key": "VEHICLE_STATE_TYPE", "value": True},
            ]
        }
        status = JlrProvider._parse_status(raw)
        assert status["is_charging"] is False
        assert status["is_plugged_in"] is True
        assert status["engine_on"] is True

    def test_find_kv_no_match(self):
        from providers.jlr.adapter import JlrProvider

        raw = {
            "vehicleStatus": [
                {"key": "OTHER_KEY", "value": "42"},
            ]
        }
        status = JlrProvider._parse_status(raw)
        assert status["battery_percent"] is None

    def test_get_bool_with_int_value(self):
        """Cover _get_bool fallthrough to return bool(val) — line 392."""
        from providers.jlr.adapter import JlrProvider

        raw = {
            "vehicleStatus": {
                "EV_CHARGING_STATUS": 1,
                "EV_IS_PLUGGED_IN": 0,
                "VEHICLE_STATE_TYPE": 42,
            }
        }
        status = JlrProvider._parse_status(raw)
        assert status["is_charging"] is True
        assert status["is_plugged_in"] is False
        assert status["engine_on"] is True


# ── Adapter: Full Command Coverage ─────────────────────────────


class TestJlrAdapterFullCommands:
    """Cover authenticate, get_vehicles, command success paths, _get_vehicle errors."""

    def _make_provider(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock()
        obj._connection = MagicMock()
        obj._vehicle_cache = {VID: mock_v}
        return obj, mock_v

    async def test_authenticate_success(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = False
        obj._login_error = None
        obj._keepalive_task = None
        obj._vehicle_cache = {}
        obj._connection = None

        mock_jlrpy = MagicMock()
        mock_jlrpy.Connection = MagicMock(return_value=MagicMock())
        with patch.dict(sys.modules, {"jlrpy": mock_jlrpy}):
            result = await obj.authenticate()
            assert result is True
            assert obj._authenticated is True

    async def test_authenticate_import_error(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = False
        obj._login_error = None
        obj._keepalive_task = None
        obj._vehicle_cache = {}
        obj._connection = None

        with patch.dict(sys.modules, {"jlrpy": None}):
            with pytest.raises((VehicleApiError, ImportError, TypeError)):
                await obj.authenticate()

    async def test_authenticate_general_error(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = False
        obj._login_error = None
        obj._keepalive_task = None
        obj._vehicle_cache = {}
        obj._connection = None

        mock_jlrpy = MagicMock()
        mock_jlrpy.Connection = MagicMock(side_effect=RuntimeError("bad creds"))
        with patch.dict(sys.modules, {"jlrpy": mock_jlrpy}):
            with pytest.raises(AuthError, match="JLR authentication failed"):
                await obj._do_authenticate()

    async def test_get_vehicles_success(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        obj._vehicle_cache = {}

        mock_v = MagicMock()
        mock_v.vin = "VIN123"
        mock_v.nickname = "My Jag"
        mock_v.modelDescription = "F-PACE"
        mock_v.modelYear = "2024"
        obj._connection = MagicMock()
        obj._connection.vehicles = [mock_v]

        vehicles = await obj.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "VIN123"

    async def test_get_vehicles_not_authenticated(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        obj._vehicle_cache = {}
        obj._connection = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.get_vehicles()

    async def test_get_vehicles_no_nickname(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        obj._vehicle_cache = {}

        mock_v = MagicMock()
        mock_v.vin = "VIN456"
        mock_v.nickname = ""
        mock_v.modelDescription = "E-PACE"
        mock_v.model = None
        mock_v.modelYear = None
        mock_v.registrationYear = "2023"
        obj._connection = MagicMock()
        obj._connection.vehicles = [mock_v]

        vehicles = await obj.get_vehicles()
        assert len(vehicles) == 1
        assert "E-PACE" in vehicles[0].name

    async def test_refresh_vehicle_data(self):
        obj, mock_v = self._make_provider()
        mock_v.get_status = MagicMock(return_value={})
        await obj.refresh_vehicle_data(VID)

    async def test_lock_success(self):
        obj, mock_v = self._make_provider()
        mock_v.lock = MagicMock()
        await obj.lock(VID)

    async def test_lock_error(self):
        obj, mock_v = self._make_provider()
        mock_v.lock = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to lock"):
            await obj.lock(VID)

    async def test_unlock_success(self):
        obj, mock_v = self._make_provider()
        mock_v.unlock = MagicMock()
        await obj.unlock(VID)

    async def test_unlock_error(self):
        obj, mock_v = self._make_provider()
        mock_v.unlock = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to unlock"):
            await obj.unlock(VID)

    async def test_start_climate_success(self):
        obj, mock_v = self._make_provider()
        mock_v.remote_engine_start = MagicMock()
        await obj.start_climate(VID, temp=72)

    async def test_start_climate_generic_error(self):
        obj, mock_v = self._make_provider()
        mock_v.remote_engine_start = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to start climate"):
            await obj.start_climate(VID, temp=72)

    async def test_start_climate_type_error_then_error(self):
        obj, mock_v = self._make_provider()
        mock_v.remote_engine_start = MagicMock(
            side_effect=[TypeError("no temp param"), RuntimeError("also fail")]
        )
        with pytest.raises(VehicleApiError, match="Failed to start climate"):
            await obj.start_climate(VID, temp=72)

    async def test_stop_climate_success(self):
        obj, mock_v = self._make_provider()
        mock_v.remote_engine_stop = MagicMock()
        await obj.stop_climate(VID)

    async def test_stop_climate_error(self):
        obj, mock_v = self._make_provider()
        mock_v.remote_engine_stop = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to stop climate"):
            await obj.stop_climate(VID)

    async def test_start_charge_success(self):
        obj, mock_v = self._make_provider()
        mock_v.charging_start = MagicMock()
        await obj.start_charge(VID)

    async def test_start_charge_generic_error(self):
        obj, mock_v = self._make_provider()
        mock_v.charging_start = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to start charging"):
            await obj.start_charge(VID)

    async def test_stop_charge_success(self):
        obj, mock_v = self._make_provider()
        mock_v.charging_stop = MagicMock()
        await obj.stop_charge(VID)

    async def test_stop_charge_generic_error(self):
        obj, mock_v = self._make_provider()
        mock_v.charging_stop = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to stop charging"):
            await obj.stop_charge(VID)

    async def test_set_charge_limits_success(self):
        obj, mock_v = self._make_provider()
        mock_v.set_max_soc = MagicMock()
        await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_set_charge_limits_generic_error(self):
        obj, mock_v = self._make_provider()
        mock_v.set_max_soc = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to set charge limits"):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_get_vehicle_not_found(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._connection = MagicMock()
        obj._vehicle_cache = {}

        with pytest.raises(VehicleApiError, match="not found"):
            obj._get_vehicle("UNKNOWN")

    async def test_get_vehicle_not_auth(self):
        from providers.jlr.adapter import JlrProvider

        obj = JlrProvider.__new__(JlrProvider)
        obj._connection = None
        obj._vehicle_cache = {}

        with pytest.raises(AuthError, match="Not authenticated"):
            obj._get_vehicle(VID)
