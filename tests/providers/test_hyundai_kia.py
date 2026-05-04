"""Tests for the Hyundai/Kia provider adapter.

Source: providers/hyundai_kia/adapter.py
"""

import asyncio
import sys
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.providers.conftest import (
    assert_normalized_status,
    cleanup_modules,
    install_mock_module,
)
from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.provider import VehicleProvider

VID = "TEST_VIN_123"

pytestmark = pytest.mark.asyncio


# ── Module Mocking ────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def setup_hk_mocks():
    install_mock_module("hyundai_kia_connect_api")
    yield
    cleanup_modules("hyundai_kia_connect_api", "providers.hyundai_kia", "src.providers.hyundai_kia")


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestHyundaiKiaAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

    @pytest.fixture
    def provider(self):
        with patch("hyundai_kia_connect_api.VehicleManager") as MockVM:
            mock_vm = MagicMock()
            mock_vm.check_and_refresh_token = MagicMock()
            mock_vm.update_all_vehicles_with_cached_state = MagicMock()
            mock_vm.vehicles = {}
            MockVM.return_value = mock_vm

            from providers.hyundai_kia.adapter import HyundaiKiaProvider

            p = HyundaiKiaProvider(username="user", password="pass", brand=1)
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type in ("hyundai", "kia", "genesis")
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
        assert status["authenticated"] is False

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False
        assert provider._vm is None

    def test_submit_otp_noop(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        provider = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        provider._authenticated = True
        provider._login_error = None
        provider._brand_name = "kia"
        provider.submit_otp("123456")

    async def test_authenticate_import_error(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        p = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        p._username = "u"
        p._password = "p"
        p._brand = 1
        p._region = 2
        p._pin = ""
        p._brand_name = "kia"
        p._vm = None
        p._authenticated = False
        p._login_error = None
        p._keepalive_task = None

        with patch.dict(sys.modules, {"hyundai_kia_connect_api": None}):
            with pytest.raises((VehicleApiError, ImportError, TypeError)):
                await p.authenticate()

    async def test_refresh_session(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        provider = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        provider._username = "u"
        provider._password = "p"
        provider._brand = 1
        provider._region = 2
        provider._pin = ""
        provider._brand_name = "kia"
        provider._authenticated = True
        provider._login_error = None
        provider._keepalive_task = None
        provider._vm = MagicMock()
        provider._vm.check_and_refresh_token = MagicMock()
        provider._vm.update_all_vehicles_with_cached_state = MagicMock()

        result = await provider.refresh_session()
        assert result is True
        assert provider._authenticated is True

    async def test_refresh_session_failure(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        obj = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        obj._brand_name = "kia"
        obj._authenticated = True
        obj._login_error = None
        obj._vm = MagicMock()
        obj._vm.check_and_refresh_token = MagicMock(side_effect=RuntimeError("fail"))

        result = await obj.refresh_session()
        assert result is False

    async def test_refresh_session_vm_none(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        p = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        p._username = "u"
        p._password = "p"
        p._brand = 1
        p._region = 2
        p._pin = ""
        p._brand_name = "kia"
        p._authenticated = True
        p._login_error = None
        p._keepalive_task = None
        p._vm = None

        result = await p.refresh_session()
        assert result is False

    async def test_close_with_task(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        p = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        p._username = "u"
        p._password = "p"
        p._brand = 1
        p._region = 2
        p._pin = ""
        p._brand_name = "kia"
        p._authenticated = True
        p._login_error = None
        p._vm = MagicMock()
        task = MagicMock()
        p._keepalive_task = task

        await p.close()
        task.cancel.assert_called_once()

    async def test_keepalive_loop(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        p = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        p._username = "u"
        p._password = "p"
        p._brand = 1
        p._region = 2
        p._pin = ""
        p._brand_name = "kia"
        p._authenticated = True
        p._login_error = None
        p._keepalive_task = None
        p._vm = MagicMock()

        calls = 0

        async def fake():
            nonlocal calls
            calls += 1
            if calls == 1:
                return True
            if calls == 2:
                return False
            raise RuntimeError("x")

        p.refresh_session = fake
        with patch("asyncio.sleep", new_callable=AsyncMock) as ms:
            ms.side_effect = [None, None, None, asyncio.CancelledError()]
            with pytest.raises(asyncio.CancelledError):
                await p._keepalive_loop()

    async def test_start_keepalive(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        provider = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        provider._authenticated = True
        provider._login_error = None
        provider._keepalive_task = None
        provider._brand_name = "kia"
        provider._vm = MagicMock()

        async def _fake_loop():
            pass

        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()


# ── Adapter: Vehicle Discovery ──────────────────────────────────


class TestHyundaiKiaAdapterVehicleDiscovery:
    """get_vehicles() parsing."""

    async def test_get_vehicles_not_authenticated(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        provider = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        provider._brand_name = "kia"
        provider._authenticated = True
        provider._login_error = None
        provider._keepalive_task = None
        provider._vm = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await provider.get_vehicles()


# ── Adapter: Commands ───────────────────────────────────────────


class TestHyundaiKiaAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge, set_charge_limits."""

    def _make_provider(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        obj = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._brand = 1
        obj._region = 2
        obj._pin = ""
        obj._brand_name = "kia"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        obj._vm = MagicMock()
        obj._vm.vehicles = {}
        obj._vm.check_and_refresh_token = MagicMock()
        obj._vm.update_all_vehicles_with_cached_state = MagicMock()
        return obj

    async def test_set_charge_limits_attr_error(self):
        obj = self._make_provider()
        obj._vm.set_charge_limits = MagicMock(side_effect=AttributeError("no method"))

        with pytest.raises(VehicleApiError, match="not supported"):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_set_charge_limits_attribute_error_deep(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        p = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        p._username = "u"
        p._password = "p"
        p._brand = 1
        p._region = 2
        p._pin = ""
        p._brand_name = "kia"
        p._authenticated = True
        p._login_error = None
        p._keepalive_task = None
        p._vm = MagicMock()

        with patch("asyncio.to_thread", side_effect=AttributeError("no")):
            with pytest.raises(VehicleApiError):
                await p.set_charge_limits(VID, ac=80, dc=90)

    async def test_set_charge_limits_generic_error(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        p = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        p._username = "u"
        p._password = "p"
        p._brand = 1
        p._region = 2
        p._pin = ""
        p._brand_name = "kia"
        p._authenticated = True
        p._login_error = None
        p._keepalive_task = None
        p._vm = MagicMock()

        with patch("asyncio.to_thread", side_effect=RuntimeError("x")):
            with pytest.raises(VehicleApiError, match="Failed to set charge limits"):
                await p.set_charge_limits(VID, ac=80, dc=90)

    async def test_check_action_status(self):
        obj = self._make_provider()
        result = await obj.check_action_status(VID)
        assert result is True

    async def test_check_action_status_failure(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        obj = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        obj._brand_name = "kia"
        obj._vm = MagicMock()
        obj._vm.check_and_refresh_token = MagicMock(side_effect=RuntimeError("fail"))

        result = await obj.check_action_status(VID)
        assert result is False

    async def test_refresh_vehicle_data_exception(self):
        obj = self._make_provider()
        obj._vm.force_refresh_vehicle_state = MagicMock(side_effect=RuntimeError("refresh fail"))

        with pytest.raises(VehicleApiError, match="Failed to refresh"):
            await obj.refresh_vehicle_data("VIN1")


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestHyundaiKiaAdapterStatusParsing:
    """_parse_status() correctness."""

    def test_parse_status_fully_populated(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        vehicle = MagicMock()
        vehicle.ev_battery_percentage = 75
        vehicle.ev_battery_is_charging = True
        vehicle.ev_battery_is_plugged_in = True
        vehicle.ev_estimated_current_charge_duration = "120"
        vehicle.ev_driving_range = 200
        vehicle.fuel_driving_range = 300
        vehicle.total_driving_range = 500
        vehicle.ev_charge_limits_ac = 80
        vehicle.ev_charge_limits_dc = 90
        vehicle.is_locked = True
        vehicle.front_left_door_is_open = False
        vehicle.front_right_door_is_open = True
        vehicle.back_left_door_is_open = False
        vehicle.back_right_door_is_open = False
        vehicle.trunk_is_open = False
        vehicle.hood_is_open = False
        vehicle.air_control_is_on = True
        vehicle.air_temperature = "22"
        vehicle.defrost_is_on = True
        vehicle.location_latitude = 37.5
        vehicle.location_longitude = 127.0
        vehicle.latitude = None
        vehicle.longitude = None
        vehicle.engine_is_running = True
        vehicle.odometer = 30000
        vehicle.car_battery_percentage = 95
        vehicle.tire_pressure_all_warning = True
        vehicle.tire_pressure_rear_left_warning = None
        vehicle.low_fuel_light = True
        vehicle.last_updated_at = datetime(2024, 1, 15, tzinfo=UTC)
        vehicle.ev_battery_preconditioning = True

        status = HyundaiKiaProvider._parse_status(vehicle)
        assert_normalized_status(status)
        assert status["battery_percent"] == 75
        assert status["is_charging"] is True
        assert status["charge_remaining_minutes"] == 120
        assert status["doors"]["front_right"] == 1
        assert status["climate_on"] is True
        assert status["tire_pressure_warning"] is True
        assert "T" in status["last_synced"]

    def test_parse_status_minimal(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        vehicle = MagicMock()
        for attr in [
            "ev_battery_percentage",
            "ev_battery_is_charging",
            "ev_battery_is_plugged_in",
            "ev_estimated_current_charge_duration",
            "ev_driving_range",
            "fuel_driving_range",
            "total_driving_range",
            "ev_charge_limits_ac",
            "ev_charge_limits_dc",
            "is_locked",
            "front_left_door_is_open",
            "front_right_door_is_open",
            "back_left_door_is_open",
            "back_right_door_is_open",
            "trunk_is_open",
            "hood_is_open",
            "air_control_is_on",
            "air_temperature",
            "defrost_is_on",
            "location_latitude",
            "location_longitude",
            "latitude",
            "longitude",
            "engine_is_running",
            "odometer",
            "car_battery_percentage",
            "tire_pressure_all_warning",
            "tire_pressure_rear_left_warning",
            "low_fuel_light",
            "last_updated_at",
            "ev_battery_preconditioning",
        ]:
            setattr(vehicle, attr, None)

        status = HyundaiKiaProvider._parse_status(vehicle)
        assert_normalized_status(status)
        assert status["last_synced"] is not None

    def test_parse_status_string_last_updated(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        vehicle = MagicMock()
        for attr in [
            "ev_battery_percentage",
            "ev_battery_is_charging",
            "ev_battery_is_plugged_in",
            "ev_estimated_current_charge_duration",
            "ev_driving_range",
            "fuel_driving_range",
            "total_driving_range",
            "ev_charge_limits_ac",
            "ev_charge_limits_dc",
            "is_locked",
            "front_left_door_is_open",
            "front_right_door_is_open",
            "back_left_door_is_open",
            "back_right_door_is_open",
            "trunk_is_open",
            "hood_is_open",
            "air_control_is_on",
            "air_temperature",
            "defrost_is_on",
            "location_latitude",
            "location_longitude",
            "latitude",
            "longitude",
            "engine_is_running",
            "odometer",
            "car_battery_percentage",
            "tire_pressure_all_warning",
            "tire_pressure_rear_left_warning",
            "low_fuel_light",
            "ev_battery_preconditioning",
        ]:
            setattr(vehicle, attr, None)
        vehicle.last_updated_at = "2024-01-15T10:00:00Z"

        status = HyundaiKiaProvider._parse_status(vehicle)
        assert status["last_synced"] == "2024-01-15T10:00:00Z"

    def test_parse_status_bad_charge_duration(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        vehicle = MagicMock()
        for attr in [
            "ev_battery_percentage",
            "ev_battery_is_charging",
            "ev_battery_is_plugged_in",
            "ev_driving_range",
            "fuel_driving_range",
            "total_driving_range",
            "ev_charge_limits_ac",
            "ev_charge_limits_dc",
            "is_locked",
            "front_left_door_is_open",
            "front_right_door_is_open",
            "back_left_door_is_open",
            "back_right_door_is_open",
            "trunk_is_open",
            "hood_is_open",
            "air_control_is_on",
            "air_temperature",
            "defrost_is_on",
            "location_latitude",
            "location_longitude",
            "latitude",
            "longitude",
            "engine_is_running",
            "odometer",
            "car_battery_percentage",
            "tire_pressure_all_warning",
            "tire_pressure_rear_left_warning",
            "low_fuel_light",
            "last_updated_at",
            "ev_battery_preconditioning",
        ]:
            setattr(vehicle, attr, None)
        vehicle.ev_estimated_current_charge_duration = "not_a_number"

        status = HyundaiKiaProvider._parse_status(vehicle)
        assert status["charge_remaining_minutes"] is None

    def test_parse_status_full_deep(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        v = MagicMock()
        v.ev_battery_percentage = 80
        v.ev_battery_is_charging = True
        v.ev_battery_is_plugged_in = True
        v.ev_estimated_current_charge_duration = "45"
        v.ev_driving_range = 200
        v.fuel_driving_range = 300
        v.total_driving_range = 500
        v.ev_charge_limits_ac = 80
        v.ev_charge_limits_dc = 90
        v.is_locked = True
        v.front_left_door_is_open = True
        v.front_right_door_is_open = False
        v.back_left_door_is_open = False
        v.back_right_door_is_open = False
        v.trunk_is_open = False
        v.hood_is_open = False
        v.air_control_is_on = True
        v.air_temperature = "22"
        v.defrost_is_on = True
        v.location_latitude = 37.5
        v.location_longitude = -122.3
        v.latitude = None
        v.longitude = None
        v.engine_is_running = True
        v.odometer = "50000"
        v.car_battery_percentage = 95
        v.tire_pressure_all_warning = True
        v.tire_pressure_rear_left_warning = None
        v.low_fuel_light = True
        v.last_updated_at = datetime(2025, 1, 1, tzinfo=UTC)
        v.ev_battery_preconditioning = True

        result = HyundaiKiaProvider._parse_status(v)
        assert result["battery_percent"] == 80
        assert result["charge_remaining_minutes"] == 45
        assert result["odometer"] == 50000.0
        assert "climate_temp" in result

    def test_parse_status_invalid_charge_duration(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        v = MagicMock()
        for attr in [
            "ev_battery_percentage",
            "ev_battery_is_charging",
            "ev_battery_is_plugged_in",
            "ev_driving_range",
            "fuel_driving_range",
            "total_driving_range",
            "ev_charge_limits_ac",
            "ev_charge_limits_dc",
            "is_locked",
            "front_left_door_is_open",
            "front_right_door_is_open",
            "back_left_door_is_open",
            "back_right_door_is_open",
            "trunk_is_open",
            "hood_is_open",
            "air_control_is_on",
            "defrost_is_on",
            "location_latitude",
            "location_longitude",
            "latitude",
            "longitude",
            "engine_is_running",
            "car_battery_percentage",
            "tire_pressure_all_warning",
            "tire_pressure_rear_left_warning",
            "low_fuel_light",
            "last_updated_at",
            "ev_battery_preconditioning",
        ]:
            setattr(v, attr, None)
        v.ev_estimated_current_charge_duration = "bad"
        v.air_temperature = "bad"
        v.odometer = "bad"

        result = HyundaiKiaProvider._parse_status(v)
        assert result["charge_remaining_minutes"] is None
        assert result["odometer"] is None
        assert result["last_synced"] is not None

    def test_to_float_helper(self):
        from providers.hyundai_kia.adapter import _to_float

        assert _to_float(None) is None
        assert _to_float(42) == 42.0
        assert _to_float("abc") is None
        assert _to_float("3.14") == 3.14

    def test_bool_to_int_helper(self):
        from providers.hyundai_kia.adapter import _bool_to_int

        assert _bool_to_int(None) is None
        assert _bool_to_int(True) == 1
        assert _bool_to_int(False) == 0

    def test_parse_status_climate_temp_invalid(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        vehicle = MagicMock()
        for attr in [
            "ev_battery_percentage",
            "ev_battery_is_charging",
            "ev_battery_is_plugged_in",
            "ev_estimated_current_charge_duration",
            "ev_driving_range",
            "fuel_driving_range",
            "total_driving_range",
            "ev_charge_limits_ac",
            "ev_charge_limits_dc",
            "is_locked",
            "front_left_door_is_open",
            "front_right_door_is_open",
            "back_left_door_is_open",
            "back_right_door_is_open",
            "trunk_is_open",
            "hood_is_open",
            "defrost_is_on",
            "location_latitude",
            "location_longitude",
            "latitude",
            "longitude",
            "engine_is_running",
            "odometer",
            "car_battery_percentage",
            "tire_pressure_all_warning",
            "tire_pressure_rear_left_warning",
            "low_fuel_light",
            "last_updated_at",
            "ev_battery_preconditioning",
        ]:
            setattr(vehicle, attr, None)
        vehicle.air_control_is_on = True
        vehicle.air_temperature = object()  # non-convertible type

        status = HyundaiKiaProvider._parse_status(vehicle)
        assert status["climate_temp"] is not None  # str(object) fallback


# ── Adapter: Full Command Coverage ─────────────────────────────


class TestHyundaiKiaAdapterFullCommands:
    """Cover authenticate success, get_vehicles, lock/unlock/climate/charge flows."""

    def _make_provider(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        obj = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._brand = 1
        obj._region = 2
        obj._pin = ""
        obj._brand_name = "kia"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        obj._vm = MagicMock()
        mock_v = MagicMock()
        obj._vm.vehicles = {VID: mock_v}
        obj._vm.check_and_refresh_token = MagicMock()
        return obj, mock_v

    async def test_authenticate_success(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        obj = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._brand = 1
        obj._region = 2
        obj._pin = ""
        obj._brand_name = "kia"
        obj._vm = None
        obj._authenticated = False
        obj._login_error = None
        obj._keepalive_task = None

        mock_mod = MagicMock()
        mock_vm = MagicMock()
        mock_vm.check_and_refresh_token = MagicMock()
        mock_vm.update_all_vehicles_with_cached_state = MagicMock()
        mock_mod.VehicleManager.return_value = mock_vm
        with patch.dict(sys.modules, {"hyundai_kia_connect_api": mock_mod}):
            result = await obj.authenticate()
            assert result is True

    async def test_authenticate_general_error(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        obj = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._brand = 1
        obj._region = 2
        obj._pin = ""
        obj._brand_name = "kia"
        obj._vm = None
        obj._authenticated = False
        obj._login_error = None
        obj._keepalive_task = None

        mock_mod = MagicMock()
        mock_vm = MagicMock()
        mock_vm.check_and_refresh_token = MagicMock(side_effect=RuntimeError("bad"))
        mock_mod.VehicleManager.return_value = mock_vm
        with patch.dict(sys.modules, {"hyundai_kia_connect_api": mock_mod}):
            with pytest.raises(AuthError, match="authentication failed"):
                await obj._do_authenticate()

    async def test_get_vehicles_success(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        obj = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        obj._brand_name = "kia"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock()
        mock_v.name = "My Kia"
        mock_v.model = "EV6"
        mock_v.model_year = "2024"
        obj._vm = MagicMock()
        obj._vm.vehicles = {"VIN1": mock_v}
        obj._vm.check_and_refresh_token = MagicMock()

        vehicles = await obj.get_vehicles()
        assert len(vehicles) == 1

    async def test_get_vehicles_no_name(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        obj = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        obj._brand_name = "kia"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock()
        mock_v.name = None
        mock_v.nickname = None
        mock_v.model = "EV6"
        mock_v.model_year = "2024"
        mock_v.year = None
        obj._vm = MagicMock()
        obj._vm.vehicles = {"VIN1": mock_v}
        obj._vm.check_and_refresh_token = MagicMock()

        vehicles = await obj.get_vehicles()
        assert len(vehicles) == 1
        assert "Kia" in vehicles[0].name

    async def test_get_vehicle_status(self):
        obj, mock_v = self._make_provider()
        mock_v.ev_battery_percentage = 80
        for attr in [
            "ev_battery_is_charging",
            "ev_battery_is_plugged_in",
            "ev_estimated_current_charge_duration",
            "ev_driving_range",
            "fuel_driving_range",
            "total_driving_range",
            "ev_charge_limits_ac",
            "ev_charge_limits_dc",
            "is_locked",
            "front_left_door_is_open",
            "front_right_door_is_open",
            "back_left_door_is_open",
            "back_right_door_is_open",
            "trunk_is_open",
            "hood_is_open",
            "air_control_is_on",
            "air_temperature",
            "defrost_is_on",
            "location_latitude",
            "location_longitude",
            "latitude",
            "longitude",
            "engine_is_running",
            "odometer",
            "car_battery_percentage",
            "tire_pressure_all_warning",
            "tire_pressure_rear_left_warning",
            "low_fuel_light",
            "last_updated_at",
            "ev_battery_preconditioning",
        ]:
            setattr(mock_v, attr, None)
        result = await obj.get_vehicle_status(VID)
        assert_normalized_status(result)

    async def test_get_vehicle_not_found(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        obj = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        obj._brand_name = "kia"
        obj._vm = MagicMock()
        obj._vm.vehicles = {}

        with pytest.raises(VehicleApiError, match="not found"):
            obj._get_vehicle("UNKNOWN")

    async def test_ensure_vm_not_authenticated(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        obj = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        obj._brand_name = "kia"
        obj._vm = None

        with pytest.raises(AuthError, match="Not authenticated"):
            obj._ensure_vm()

    async def test_refresh_vehicle_data_success(self):
        obj, _ = self._make_provider()
        obj._vm.force_refresh_vehicle_state = MagicMock()
        await obj.refresh_vehicle_data(VID)

    async def test_refresh_vehicle_data_not_auth(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        obj = HyundaiKiaProvider.__new__(HyundaiKiaProvider)
        obj._brand_name = "kia"
        obj._vm = None
        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.refresh_vehicle_data(VID)

    async def test_lock_success(self):
        obj, _ = self._make_provider()
        obj._vm.lock = MagicMock()
        await obj.lock(VID)

    async def test_lock_error(self):
        obj, _ = self._make_provider()
        obj._vm.lock = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to lock"):
            await obj.lock(VID)

    async def test_unlock_success(self):
        obj, _ = self._make_provider()
        obj._vm.unlock = MagicMock()
        await obj.unlock(VID)

    async def test_unlock_error(self):
        obj, _ = self._make_provider()
        obj._vm.unlock = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to unlock"):
            await obj.unlock(VID)

    async def test_start_climate_success(self):
        obj, _ = self._make_provider()
        await obj.start_climate(VID, temp=72)

    async def test_start_climate_with_duration(self):
        obj, _ = self._make_provider()
        await obj.start_climate(VID, temp=72, duration=15)

    async def test_start_climate_error(self):
        obj, _ = self._make_provider()
        with patch("asyncio.to_thread", side_effect=RuntimeError("fail")):
            with pytest.raises(VehicleApiError, match="Failed to start climate"):
                await obj.start_climate(VID, temp=72)

    async def test_stop_climate_success(self):
        obj, _ = self._make_provider()
        obj._vm.stop_climate = MagicMock()
        await obj.stop_climate(VID)

    async def test_stop_climate_error(self):
        obj, _ = self._make_provider()
        obj._vm.stop_climate = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to stop climate"):
            await obj.stop_climate(VID)

    async def test_start_charge_success(self):
        obj, _ = self._make_provider()
        obj._vm.start_charge = MagicMock()
        await obj.start_charge(VID)

    async def test_start_charge_error(self):
        obj, _ = self._make_provider()
        obj._vm.start_charge = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to start charging"):
            await obj.start_charge(VID)

    async def test_stop_charge_success(self):
        obj, _ = self._make_provider()
        obj._vm.stop_charge = MagicMock()
        await obj.stop_charge(VID)

    async def test_stop_charge_error(self):
        obj, _ = self._make_provider()
        obj._vm.stop_charge = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to stop charging"):
            await obj.stop_charge(VID)

    async def test_set_charge_limits_success(self):
        obj, _ = self._make_provider()
        obj._vm.set_charge_limits = MagicMock()
        await obj.set_charge_limits(VID, ac=80, dc=90)
