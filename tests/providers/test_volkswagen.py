"""Tests for the Volkswagen provider adapter.

Source: providers/volkswagen/adapter.py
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
def setup_vw_mocks():
    install_mock_module("weconnect.weconnect")
    yield
    cleanup_modules("weconnect", "providers.volkswagen", "src.providers.volkswagen")


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestVolkswagenAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

    @pytest.fixture
    def provider(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        p = VolkswagenProvider(username="user", password="pass")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "volkswagen"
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
        from providers.volkswagen.adapter import VolkswagenProvider

        provider = VolkswagenProvider.__new__(VolkswagenProvider)
        provider._username = "u"
        provider._password = "p"
        provider._authenticated = True
        provider._login_error = None
        provider._keepalive_task = None
        provider._wc = MagicMock()
        provider.submit_otp("123456")

    async def test_authenticate_import_error(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._username = "u"
        obj._password = "p"
        obj._wc = None
        obj._authenticated = False
        obj._login_error = None
        obj._keepalive_task = None

        with patch.dict(sys.modules, {"weconnect": None, "weconnect.weconnect": None}):
            with pytest.raises(VehicleApiError, match="not installed"):
                await obj.authenticate()

    async def test_authenticate_general_error(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._username = "u"
        obj._password = "p"
        obj._wc = None
        obj._authenticated = False
        obj._login_error = None
        obj._keepalive_task = None

        mock_wc = MagicMock()
        mock_wc_inner = MagicMock()
        mock_wc_inner.WeConnect = MagicMock(side_effect=RuntimeError("bad creds"))
        with patch.dict(sys.modules, {"weconnect": mock_wc, "weconnect.weconnect": mock_wc_inner}):
            with pytest.raises(AuthError, match="Volkswagen authentication failed"):
                await obj._do_authenticate()

    async def test_close_with_keepalive(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._wc = MagicMock()
        obj._wc.disconnect = MagicMock()

        task = MagicMock()
        task.cancel = MagicMock()
        obj._keepalive_task = task

        await obj.close()
        task.cancel.assert_called_once()
        assert obj._wc is None

    async def test_close_disconnect_error(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._wc = MagicMock()
        obj._keepalive_task = None

        with patch("asyncio.to_thread", side_effect=RuntimeError("x")):
            await obj.close()
        assert obj._wc is None

    async def test_keepalive_loop(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        obj._wc = MagicMock()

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
        from providers.volkswagen.adapter import VolkswagenProvider

        provider = VolkswagenProvider.__new__(VolkswagenProvider)
        provider._username = "u"
        provider._password = "p"
        provider._authenticated = True
        provider._login_error = None
        provider._keepalive_task = None
        provider._wc = MagicMock()

        async def _fake_loop():
            pass

        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()


# ── Adapter: Vehicle Discovery ──────────────────────────────────


class TestVolkswagenAdapterVehicleDiscovery:
    """get_vehicles() parsing."""

    async def test_get_vehicles_not_auth(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        obj._wc = None

        with pytest.raises(AuthError):
            await obj.get_vehicles()

    async def test_get_vehicles_success(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock()
        mock_v.nickname = "My VW"
        mock_v.model = "ID.4"
        mock_v.modelYear = "2024"
        obj._wc = MagicMock()
        obj._wc.vehicles = {"VIN1": mock_v}
        obj._wc.update = MagicMock()

        vehicles = await obj.get_vehicles()
        assert len(vehicles) == 1


# ── Adapter: Commands ───────────────────────────────────────────


class TestVolkswagenAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge, set_charge_limits."""

    def _make_provider(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock()
        mock_v.controls = MagicMock()
        obj._wc = MagicMock()
        obj._wc.vehicles = {VID: mock_v}
        obj._wc.update = MagicMock()
        return obj, mock_v

    async def test_lock_success(self):
        obj, mock_v = self._make_provider()
        mock_v.controls.lockVehicle = MagicMock()
        await obj.lock(VID)

    async def test_lock_attr_error(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock(spec=[])
        obj._wc = MagicMock()
        obj._wc.vehicles = {VID: mock_v}

        with pytest.raises(VehicleApiError, match="Lock not supported"):
            await obj.lock(VID)

    async def test_unlock_success(self):
        obj, mock_v = self._make_provider()
        mock_v.controls.unlockVehicle = MagicMock()
        await obj.unlock(VID)

    async def test_unlock_generic_error(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock()
        obj._wc = MagicMock()
        obj._wc.vehicles = {VID: mock_v}

        with patch("asyncio.to_thread", new_callable=AsyncMock, side_effect=RuntimeError("x")):
            with pytest.raises(VehicleApiError, match="Failed to unlock"):
                await obj.unlock(VID)

    async def test_start_climate_success(self):
        obj, mock_v = self._make_provider()
        mock_v.controls.setClimatisation = MagicMock()
        await obj.start_climate(VID, temp=72)

    async def test_start_climate_attribute_error(self):
        obj, mock_v = self._make_provider()
        with patch("asyncio.to_thread", side_effect=AttributeError("no")):
            with pytest.raises(VehicleApiError):
                await obj.start_climate(VID, temp=72)

    async def test_stop_climate_success(self):
        obj, mock_v = self._make_provider()
        mock_v.controls.stopClimatisation = MagicMock()
        await obj.stop_climate(VID)

    async def test_stop_climate_generic_error(self):
        obj, mock_v = self._make_provider()
        with patch("asyncio.to_thread", side_effect=RuntimeError("x")):
            with pytest.raises(VehicleApiError, match="Failed to stop climate"):
                await obj.stop_climate(VID)

    async def test_start_charge_success(self):
        obj, mock_v = self._make_provider()
        mock_v.controls.startCharging = MagicMock()
        await obj.start_charge(VID)

    async def test_start_charge_attribute_error(self):
        obj, mock_v = self._make_provider()
        with patch("asyncio.to_thread", side_effect=AttributeError("no")):
            with pytest.raises(VehicleApiError):
                await obj.start_charge(VID)

    async def test_stop_charge_success(self):
        obj, mock_v = self._make_provider()
        mock_v.controls.stopCharging = MagicMock()
        await obj.stop_charge(VID)

    async def test_stop_charge_generic_error(self):
        obj, mock_v = self._make_provider()
        with patch("asyncio.to_thread", side_effect=RuntimeError("x")):
            with pytest.raises(VehicleApiError):
                await obj.stop_charge(VID)

    async def test_set_charge_limits_success(self):
        obj, mock_v = self._make_provider()
        mock_v.controls.setChargingSettings = MagicMock()
        await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_set_charge_limits_generic_exception(self):
        obj, mock_v = self._make_provider()
        mock_v.controls.setChargingSettings = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to set charge limits"):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_set_charge_limits_attribute_error(self):
        obj, mock_v = self._make_provider()
        with patch("asyncio.to_thread", side_effect=AttributeError("no")):
            with pytest.raises(VehicleApiError):
                await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_refresh_vehicle_data(self):
        obj, _ = self._make_provider()
        await obj.refresh_vehicle_data(VID)

    async def test_refresh_vehicle_data_not_auth(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        obj._wc = None

        with pytest.raises(AuthError):
            await obj.refresh_vehicle_data(VID)

    async def test_check_action_status(self):
        obj, _ = self._make_provider()
        result = await obj.check_action_status(VID)
        assert result is True


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestVolkswagenAdapterStatusParsing:
    """_parse_status() correctness."""

    def test_parse_status_fully_populated(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        vehicle = MagicMock()
        battery_status = MagicMock()
        battery_status.value = battery_status
        battery_status.currentSOC_pct = MagicMock()
        battery_status.currentSOC_pct.value = 75
        battery_status.cruisingRangeElectric_km = MagicMock()
        battery_status.cruisingRangeElectric_km.value = 200

        charging_status = MagicMock()
        charging_status.value = charging_status
        cs_val = MagicMock()
        cs_val.value = "charging"
        charging_status.chargingState = cs_val
        charging_status.remainingChargingTimeToComplete_min = MagicMock()
        charging_status.remainingChargingTimeToComplete_min.value = 45

        charging_settings = MagicMock()
        charging_settings.value = charging_settings
        charging_settings.targetSOC_pct = MagicMock()
        charging_settings.targetSOC_pct.value = 80

        plug_status = MagicMock()
        plug_status.value = plug_status
        ps_val = MagicMock()
        ps_val.value = "connected"
        plug_status.plugConnectionState = ps_val

        vehicle.domains.charging.batteryStatus = battery_status
        vehicle.domains.charging.chargingStatus = charging_status
        vehicle.domains.charging.chargingSettings = charging_settings
        vehicle.domains.charging.plugStatus = plug_status

        clim_status = MagicMock()
        clim_status.value = clim_status
        clim_state = MagicMock()
        clim_state.value = "heating"
        clim_status.climatisationState = clim_state
        vehicle.domains.climatisation.climatisationStatus = clim_status

        clim_settings = MagicMock()
        clim_settings.value = clim_settings
        clim_settings.targetTemperature_C = MagicMock()
        clim_settings.targetTemperature_C.value = 22
        vehicle.domains.climatisation.climatisationSettings = clim_settings

        parking = MagicMock()
        parking.value = parking
        parking.latitude = MagicMock()
        parking.latitude.value = 48.1
        parking.longitude = MagicMock()
        parking.longitude.value = 11.5
        vehicle.domains.parking.parkingPosition = parking

        access = MagicMock()
        access.value = access
        overall = MagicMock()
        overall.value = "locked"
        access.overallStatus = overall

        door_items = MagicMock()
        door_items.value = door_items
        fl_door = MagicMock()
        fl_door.value = fl_door
        fl_open = MagicMock()
        fl_open.value = "open"
        fl_door.openState = fl_open
        door_items.frontLeft = fl_door
        door_items.frontRight = None
        door_items.rearLeft = None
        door_items.rearRight = None
        door_items.trunk = None
        door_items.hood = None
        access.doors = door_items
        vehicle.domains.access.accessStatus = access

        odo = MagicMock()
        odo.value = odo
        odo.odometer = MagicMock()
        odo.odometer.value = 50000
        vehicle.domains.measurements.odometerStatus = odo

        status = VolkswagenProvider._parse_status(vehicle)
        assert_normalized_status(status)
        assert status["is_charging"] is True
        assert status["climate_on"] is True
        assert status["doors_locked"] is True
        assert status["doors"]["front_left"] == 1

    def test_parse_status_with_enum_name(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        vehicle = MagicMock()
        cs = MagicMock(spec=[])
        cs.name = "chargingActive"
        type(cs).value = property(lambda s: cs)

        battery_status = MagicMock()
        battery_status.value = battery_status
        battery_status.currentSOC_pct = MagicMock()
        battery_status.currentSOC_pct.value = 60
        battery_status.cruisingRangeElectric_km = MagicMock()
        battery_status.cruisingRangeElectric_km.value = None

        charging_status = MagicMock()
        charging_status.value = charging_status
        charging_status.chargingState = MagicMock()
        charging_status.chargingState.value = cs

        vehicle.domains.charging.batteryStatus = battery_status
        vehicle.domains.charging.chargingStatus = charging_status
        vehicle.domains.charging.chargingSettings = None
        vehicle.domains.charging.plugStatus = None
        vehicle.domains.climatisation.climatisationStatus = None
        vehicle.domains.climatisation.climatisationSettings = None
        vehicle.domains.parking.parkingPosition = None
        vehicle.domains.access.accessStatus = None
        vehicle.domains.measurements.odometerStatus = None

        status = VolkswagenProvider._parse_status(vehicle)
        assert status["is_charging"] is True

    def test_parse_status_minimal(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        vehicle = MagicMock()
        vehicle.domains = None

        status = VolkswagenProvider._parse_status(vehicle)
        assert_normalized_status(status)

    def test_parse_status_with_enums(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        vehicle = MagicMock()
        charging_state = MagicMock()
        charging_state.name = "charging"
        charging_status = MagicMock()
        charging_status.chargingState = MagicMock(value=charging_state)
        plug_state = MagicMock()
        plug_state.name = "connected"
        plug_status = MagicMock()
        plug_status.plugConnectionState = MagicMock(value=plug_state)
        battery_status = MagicMock()
        battery_status.currentSOC_pct = MagicMock(value=80)
        battery_status.cruisingRangeElectric_km = MagicMock(value=200)
        charging_settings = MagicMock()
        charging_settings.targetSOC_pct = MagicMock(value=90)
        charging_status.remainingChargingTimeToComplete_min = MagicMock(value=45)

        charging = MagicMock()
        charging.batteryStatus = MagicMock(value=battery_status)
        charging.chargingStatus = MagicMock(value=charging_status)
        charging.chargingSettings = MagicMock(value=charging_settings)
        charging.plugStatus = MagicMock(value=plug_status)

        climate_state_enum = MagicMock()
        climate_state_enum.name = "heating"
        climatisation_status = MagicMock()
        climatisation_status.climatisationState = MagicMock(value=climate_state_enum)
        climatisation_settings = MagicMock()
        climatisation_settings.targetTemperature_C = MagicMock(value=22)

        climatisation = MagicMock()
        climatisation.climatisationStatus = MagicMock(value=climatisation_status)
        climatisation.climatisationSettings = MagicMock(value=climatisation_settings)

        overall_enum = MagicMock()
        overall_enum.name = "locked"
        access_status = MagicMock()
        access_status.overallStatus = MagicMock(value=overall_enum)

        door_open_enum = MagicMock()
        door_open_enum.name = "open"
        door_closed_enum = MagicMock()
        door_closed_enum.name = "closed"

        door_fl = MagicMock()
        door_fl.openState = MagicMock(value=door_open_enum)
        door_fr = MagicMock()
        door_fr.openState = MagicMock(value=door_closed_enum)
        door_items = MagicMock()
        door_items.frontLeft = MagicMock(value=door_fl)
        door_items.frontRight = MagicMock(value=door_fr)
        door_items.rearLeft = MagicMock(value=None)
        door_items.rearRight = MagicMock(value=None)
        door_items.trunk = MagicMock(value=None)
        door_items.hood = MagicMock(value=None)
        access_status.doors = MagicMock(value=door_items)

        access = MagicMock()
        access.accessStatus = MagicMock(value=access_status)

        parking_pos = MagicMock()
        parking_pos.latitude = MagicMock(value=37.5)
        parking_pos.longitude = MagicMock(value=-122.3)
        parking = MagicMock()
        parking.parkingPosition = MagicMock(value=parking_pos)

        odo_status = MagicMock()
        odo_status.odometer = MagicMock(value=50000)
        measurements = MagicMock()
        measurements.odometerStatus = MagicMock(value=odo_status)

        domains = MagicMock()
        domains.charging = MagicMock(value=charging)
        domains.climatisation = MagicMock(value=climatisation)
        domains.access = MagicMock(value=access)
        domains.parking = MagicMock(value=parking)
        domains.measurements = MagicMock(value=measurements)

        vehicle.domains = MagicMock(value=domains)

        result = VolkswagenProvider._parse_status(vehicle)
        assert isinstance(result, dict)
        assert "battery_percent" in result

    def test_parse_status_plug_enum(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        vehicle = MagicMock()
        ps = MagicMock(spec=[])
        ps.name = "connected"
        type(ps).value = property(lambda s: ps)

        plug_status = MagicMock()
        plug_status.value = plug_status
        plug_status.plugConnectionState = MagicMock()
        plug_status.plugConnectionState.value = ps

        battery_status = MagicMock()
        battery_status.value = battery_status
        battery_status.currentSOC_pct = MagicMock()
        battery_status.currentSOC_pct.value = 50
        battery_status.cruisingRangeElectric_km = MagicMock()
        battery_status.cruisingRangeElectric_km.value = 100

        vehicle.domains.charging.batteryStatus = battery_status
        vehicle.domains.charging.chargingStatus = None
        vehicle.domains.charging.chargingSettings = None
        vehicle.domains.charging.plugStatus = plug_status

        clim_state_enum = MagicMock(spec=[])
        clim_state_enum.name = "cooling"
        clim_status = MagicMock()
        clim_status.value = clim_status
        clim_status.climatisationState = MagicMock()
        clim_status.climatisationState.value = clim_state_enum
        vehicle.domains.climatisation.climatisationStatus = clim_status
        vehicle.domains.climatisation.climatisationSettings = None
        vehicle.domains.parking.parkingPosition = None

        # Access status with overallStatus enum
        overall_enum = MagicMock(spec=[])
        overall_enum.name = "safed"
        access_status = MagicMock()
        access_status.value = access_status
        access_status.overallStatus = MagicMock()
        access_status.overallStatus.value = overall_enum

        # Door with enum open state
        door_open_enum = MagicMock(spec=[])
        door_open_enum.name = "open"
        door_fl = MagicMock()
        door_fl.value = door_fl
        door_fl.openState = MagicMock()
        door_fl.openState.value = door_open_enum
        door_items = MagicMock()
        door_items.value = door_items
        door_items.frontLeft = door_fl
        door_items.frontRight = None
        door_items.rearLeft = None
        door_items.rearRight = None
        door_items.trunk = None
        door_items.hood = None
        access_status.doors = door_items
        vehicle.domains.access.accessStatus = access_status
        vehicle.domains.measurements.odometerStatus = None

        status = VolkswagenProvider._parse_status(vehicle)
        assert status["is_plugged_in"] is True
        assert status["climate_on"] is True
        assert status["doors_locked"] is True
        assert status["doors"]["front_left"] == 1


# ── Adapter: Full Auth/Command Coverage ─────────────────────────


class TestVolkswagenAdapterFullCommands:
    """Cover authenticate success, refresh_session, get_vehicle_status, etc."""

    def _make_provider(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock()
        mock_v.controls = MagicMock()
        obj._wc = MagicMock()
        obj._wc.vehicles = {VID: mock_v}
        obj._wc.update = MagicMock()
        return obj, mock_v

    async def test_authenticate_success(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._username = "u"
        obj._password = "p"
        obj._wc = None
        obj._authenticated = False
        obj._login_error = None
        obj._keepalive_task = None

        mock_wc_mod = MagicMock()
        mock_wc_instance = MagicMock()
        mock_wc_mod.WeConnect = MagicMock(return_value=mock_wc_instance)
        with patch.dict(sys.modules, {"weconnect": MagicMock(), "weconnect.weconnect": mock_wc_mod}):
            result = await obj.authenticate()
            assert result is True

    async def test_refresh_session_success(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = False
        obj._login_error = None
        obj._keepalive_task = None
        obj._wc = MagicMock()
        obj._wc.login = MagicMock()
        obj._wc.update = MagicMock()

        result = await obj.refresh_session()
        assert result is True

    async def test_refresh_session_failure(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        obj._wc = MagicMock()
        obj._wc.login = MagicMock(side_effect=RuntimeError("fail"))

        result = await obj.refresh_session()
        assert result is False

    async def test_refresh_session_wc_none(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._wc = None
        result = await obj.refresh_session()
        assert result is False

    async def test_get_vehicle_status(self):
        obj, mock_v = self._make_provider()
        mock_v.domains = None
        result = await obj.get_vehicle_status(VID)
        assert_normalized_status(result)

    async def test_get_vehicle_not_found(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._wc = MagicMock()
        obj._wc.vehicles = {}
        with pytest.raises(VehicleApiError, match="not found"):
            obj._get_vehicle("UNKNOWN")

    async def test_get_vehicle_not_auth(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._wc = None
        with pytest.raises(AuthError, match="Not authenticated"):
            obj._get_vehicle(VID)

    async def test_lock_generic_error(self):
        obj, mock_v = self._make_provider()
        mock_v.controls.lockVehicle = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to lock"):
            await obj.lock(VID)

    async def test_unlock_attr_error(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock(spec=[])
        obj._wc = MagicMock()
        obj._wc.vehicles = {VID: mock_v}
        with pytest.raises(VehicleApiError, match="Unlock not supported"):
            await obj.unlock(VID)

    async def test_start_climate_generic_error(self):
        obj, mock_v = self._make_provider()
        mock_v.controls.setClimatisation = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to start climate"):
            await obj.start_climate(VID, temp=72)

    async def test_stop_climate_attr_error(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock(spec=[])
        obj._wc = MagicMock()
        obj._wc.vehicles = {VID: mock_v}
        with pytest.raises(VehicleApiError, match="Climate control not supported"):
            await obj.stop_climate(VID)

    async def test_start_charge_generic_error(self):
        obj, mock_v = self._make_provider()
        mock_v.controls.startCharging = MagicMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to start charging"):
            await obj.start_charge(VID)

    async def test_stop_charge_attr_error(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        obj = VolkswagenProvider.__new__(VolkswagenProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._keepalive_task = None
        mock_v = MagicMock(spec=[])
        obj._wc = MagicMock()
        obj._wc.vehicles = {VID: mock_v}
        with pytest.raises(VehicleApiError, match="Charging not supported"):
            await obj.stop_charge(VID)
