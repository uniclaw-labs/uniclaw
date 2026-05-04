"""Tests for the BMW provider adapter.

Source: providers/bmw/adapter.py
"""

import asyncio
import contextlib
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.providers.conftest import (
    EXPECTED_STATUS_KEYS,
    assert_normalized_status,
    cleanup_modules,
    install_mock_module,
)
from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.provider import VehicleInfo, VehicleProvider

VID = "TEST_VIN_123"


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestBmwAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

    @pytest.fixture
    def provider(self):
        with (
            patch("bimmer_connected.account.MyBMWAccount") as MockAccount,
            patch("bimmer_connected.api.regions.Regions") as MockRegions,
        ):
            MockRegions.NORTH_AMERICA = "NA"
            MockRegions.REST_OF_WORLD = "ROW"
            MockRegions.CHINA = "CN"
            mock_account = MagicMock()
            MockAccount.return_value = mock_account

            from providers.bmw.adapter import BmwProvider

            p = BmwProvider(username="user", password="pass")
            p._account = mock_account
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "bmw"
        assert isinstance(provider, VehicleProvider)

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False
        assert provider.otp_destination is None
        assert provider.login_error is None

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._account.get_vehicles = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True
        provider._account.get_vehicles.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_authenticate_failure_raises_auth_error(self, provider):
        provider._account.get_vehicles = AsyncMock(side_effect=Exception("connection refused"))
        with pytest.raises(AuthError, match="BMW authentication failed"):
            await provider._do_authenticate()
        assert provider.authenticated is False
        assert provider.login_error is not None

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, provider):
        provider._account.get_vehicles = AsyncMock()
        result = await provider.refresh_session()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, provider):
        provider._account.get_vehicles = AsyncMock(side_effect=Exception("token expired"))
        result = await provider.refresh_session()
        assert result is False
        assert provider.authenticated is False

    def test_get_auth_status(self, provider):
        status = provider.get_auth_status()
        assert "authenticated" in status
        assert "otp_pending" in status
        assert "otp_destination" in status
        assert "login_error" in status
        assert status["otp_pending"] is False

    def test_get_auth_status_full(self, provider):
        provider._authenticated = True
        provider._login_error = None
        status = provider.get_auth_status()
        assert status["authenticated"] is True
        assert status["otp_pending"] is False
        assert status["otp_destination"] is None
        assert status["login_error"] is None

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False

    def test_invalidate_resets_all(self, provider):
        provider._authenticated = True
        provider._login_error = "something"
        provider.invalidate()
        assert provider.authenticated is False
        assert provider.login_error is None

    @pytest.mark.asyncio
    async def test_close(self, provider):
        await provider.close()

    def test_submit_otp_noop(self):
        from providers.bmw.adapter import BmwProvider

        obj = BmwProvider.__new__(BmwProvider)
        obj.submit_otp("123456")

    @pytest.mark.asyncio
    async def test_keepalive_loop(self):
        from providers.bmw.adapter import BmwProvider

        obj = BmwProvider.__new__(BmwProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._account = MagicMock()
        obj._account.get_vehicles = AsyncMock()

        obj._keepalive_interval_hours = 0
        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            call_count = 0

            async def limited_sleep(t):
                nonlocal call_count
                call_count += 1
                if call_count >= 2:
                    raise asyncio.CancelledError()

            mock_sleep.side_effect = limited_sleep
            with pytest.raises(asyncio.CancelledError):
                await obj._keepalive_loop()

    @pytest.mark.asyncio
    async def test_keepalive_loop_refresh_fail(self):
        from providers.bmw.adapter import BmwProvider

        obj = BmwProvider.__new__(BmwProvider)
        obj._authenticated = False
        obj._login_error = "fail"
        obj._account = MagicMock()
        obj._account.get_vehicles = AsyncMock(side_effect=RuntimeError("fail"))

        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            call_count = 0

            async def limited_sleep(t):
                nonlocal call_count
                call_count += 1
                if call_count >= 2:
                    raise asyncio.CancelledError()

            mock_sleep.side_effect = limited_sleep
            with pytest.raises(asyncio.CancelledError):
                await obj._keepalive_loop()

    @pytest.mark.asyncio
    async def test_keepalive_loop_branches(self):
        from providers.bmw.adapter import BmwProvider

        p = BmwProvider.__new__(BmwProvider)
        p._account = MagicMock()
        p._authenticated = True
        p._login_error = None

        call_count = 0

        async def fake_refresh():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return True
            elif call_count == 2:
                return False
            else:
                raise RuntimeError("boom")

        p.refresh_session = fake_refresh

        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            mock_sleep.side_effect = [None, None, None, asyncio.CancelledError()]
            with contextlib.suppress(asyncio.CancelledError):
                await p._keepalive_loop()

        assert call_count == 3

    @pytest.mark.asyncio
    async def test_start_keepalive(self):
        from providers.bmw.adapter import BmwProvider

        provider = BmwProvider.__new__(BmwProvider)
        provider._authenticated = True
        provider._login_error = None
        provider._account = MagicMock()

        async def _fake_loop():
            pass

        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()


# ── Adapter: Vehicle Discovery ──────────────────────────────────


class TestBmwAdapterVehicleDiscovery:
    """get_vehicles() parsing."""

    @pytest.fixture
    def provider(self):
        with (
            patch("bimmer_connected.account.MyBMWAccount") as MockAccount,
            patch("bimmer_connected.api.regions.Regions") as MockRegions,
        ):
            MockRegions.NORTH_AMERICA = "NA"
            MockRegions.REST_OF_WORLD = "ROW"
            MockRegions.CHINA = "CN"
            mock_account = MagicMock()
            MockAccount.return_value = mock_account

            from providers.bmw.adapter import BmwProvider

            p = BmwProvider(username="user", password="pass")
            p._account = mock_account
            yield p

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "WBA12345678901234"
        mock_vehicle.name = "My BMW"
        mock_brand = MagicMock()
        mock_brand.name = "BMW"
        mock_vehicle.brand = mock_brand
        mock_vehicle.year = "2024"
        provider._account.vehicles = [mock_vehicle]
        provider._account.get_vehicles = AsyncMock()

        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "WBA12345678901234"
        assert vehicles[0].provider_type == "bmw"
        assert isinstance(vehicles[0], VehicleInfo)

    @pytest.mark.asyncio
    async def test_get_vehicles_error(self):
        from providers.bmw.adapter import BmwProvider

        obj = BmwProvider.__new__(BmwProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._account = MagicMock()
        obj._account.get_vehicles = AsyncMock(side_effect=RuntimeError("net"))

        with pytest.raises(VehicleApiError, match="BMW failed to fetch vehicles"):
            await obj.get_vehicles()


# ── Adapter: Commands ───────────────────────────────────────────


class TestBmwAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge."""

    @pytest.fixture
    def provider(self):
        from providers.bmw.adapter import BmwProvider

        obj = BmwProvider.__new__(BmwProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._account = MagicMock()

        mock_vehicle = MagicMock()
        mock_vehicle.vin = VID
        mock_vehicle.remote_services.trigger_remote_door_lock = AsyncMock()
        mock_vehicle.remote_services.trigger_remote_door_unlock = AsyncMock()
        mock_vehicle.remote_services.trigger_remote_air_conditioning = AsyncMock()
        mock_vehicle.remote_services.trigger_remote_air_conditioning_stop = AsyncMock()
        mock_vehicle.remote_services.trigger_remote_charge_start = AsyncMock()
        mock_vehicle.remote_services.trigger_remote_charge_stop = AsyncMock()
        mock_vehicle.remote_services.trigger_remote_charging_profile = AsyncMock()
        obj._account.vehicles = [mock_vehicle]
        return obj

    @pytest.mark.asyncio
    async def test_lock_success(self, provider):
        await provider.lock(VID)
        provider._account.vehicles[0].remote_services.trigger_remote_door_lock.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_unlock_success(self, provider):
        await provider.unlock(VID)
        provider._account.vehicles[
            0
        ].remote_services.trigger_remote_door_unlock.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_start_climate_success(self, provider):
        await provider.start_climate(VID)
        provider._account.vehicles[
            0
        ].remote_services.trigger_remote_air_conditioning.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_stop_climate_success(self, provider):
        await provider.stop_climate(VID)
        provider._account.vehicles[
            0
        ].remote_services.trigger_remote_air_conditioning_stop.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_start_charge_success(self, provider):
        await provider.start_charge(VID)
        provider._account.vehicles[
            0
        ].remote_services.trigger_remote_charge_start.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_stop_charge_success(self, provider):
        await provider.stop_charge(VID)
        provider._account.vehicles[
            0
        ].remote_services.trigger_remote_charge_stop.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_set_charge_limits_success(self, provider):
        await provider.set_charge_limits(VID, ac=80, dc=90)
        provider._account.vehicles[
            0
        ].remote_services.trigger_remote_charging_profile.assert_awaited_once_with(target_soc=80)

    @pytest.mark.asyncio
    async def test_lock_vehicle_not_found(self, provider):
        with pytest.raises(VehicleApiError, match="not found"):
            await provider.lock("UNKNOWN_VIN")

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._account.vehicles[
            0
        ].remote_services.trigger_remote_door_lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="BMW lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "method,error_match",
        [
            ("unlock", "BMW unlock failed"),
            ("start_climate", "BMW start climate failed"),
            ("stop_climate", "BMW stop climate failed"),
            ("start_charge", "BMW start charge failed"),
            ("stop_charge", "BMW stop charge failed"),
        ],
    )
    async def test_command_generic_error(self, method, error_match):
        from providers.bmw.adapter import BmwProvider

        p = BmwProvider.__new__(BmwProvider)
        p._account = MagicMock()
        v = MagicMock()
        v.vin = VID
        for attr in dir(v.remote_services):
            if attr.startswith("trigger_"):
                setattr(v.remote_services, attr, AsyncMock(side_effect=RuntimeError("x")))
        p._account.vehicles = [v]
        with pytest.raises(VehicleApiError, match=error_match):
            coro = getattr(p, method)
            if method == "start_climate":
                await coro(VID, temp=72)
            else:
                await coro(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_generic_error(self):
        from providers.bmw.adapter import BmwProvider

        p = BmwProvider.__new__(BmwProvider)
        p._account = MagicMock()
        v = MagicMock()
        v.vin = VID
        v.remote_services.trigger_remote_charging_profile = AsyncMock(side_effect=RuntimeError("x"))
        p._account.vehicles = [v]
        with pytest.raises(VehicleApiError, match="BMW set charge limits failed"):
            await p.set_charge_limits(VID, ac=80, dc=90)


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestBmwAdapterStatusParsing:
    """_parse_status() with full data, empty data, edge cases."""

    def test_parse_status_fully_populated(self):
        from providers.bmw.adapter import BmwProvider

        vehicle = MagicMock()
        fb = MagicMock()
        fb.remaining_battery_percent = 85
        charging_status = MagicMock()
        charging_status.__str__ = lambda s: "CHARGING"
        fb.charging_status = charging_status
        td = timedelta(hours=1, minutes=30)
        fb.charging_time_remaining = td
        ev_range = MagicMock()
        ev_range.value = 200
        ev_range.units = "km"
        fb.remaining_range_electric = ev_range
        fuel_range = MagicMock()
        fuel_range.value = 300
        fuel_range.units = "km"
        fb.remaining_range_fuel = fuel_range
        total_range = MagicMock()
        total_range.value = 500
        total_range.units = "km"
        fb.remaining_range_total = total_range
        fb.charging_target = 80
        vehicle.fuel_and_battery = fb

        dw = MagicMock()
        lock_state = MagicMock()
        lock_state.__str__ = lambda s: "LOCKED"
        dw.door_lock_state = lock_state
        lid1 = MagicMock()
        lid1.name = "front_left_door"
        lid1_state = MagicMock()
        lid1_state.__str__ = lambda s: "OPEN"
        lid1.state = lid1_state
        lid2 = MagicMock()
        lid2.name = "front_right_door"
        lid2_state = MagicMock()
        lid2_state.__str__ = lambda s: "CLOSED"
        lid2.state = lid2_state
        lid3 = MagicMock()
        lid3.name = "rear_left_door"
        lid3.state = lid1_state
        lid4 = MagicMock()
        lid4.name = "rear_right_door"
        lid4.state = lid2_state
        lid5 = MagicMock()
        lid5.name = "trunk_lid"
        lid5.state = lid1_state
        lid6 = MagicMock()
        lid6.name = "hood_bonnet"
        lid6.state = lid2_state
        dw.lids = [lid1, lid2, lid3, lid4, lid5, lid6]
        vehicle.doors_and_windows = dw

        vehicle.condition_based_services = MagicMock()

        loc_obj = MagicMock()
        loc_inner = MagicMock()
        loc_inner.latitude = 37.7749
        loc_inner.longitude = -122.4194
        loc_obj.location = loc_inner
        vehicle.vehicle_location = loc_obj

        mileage = MagicMock()
        mileage.value = 50000
        mileage.units = "mi"
        vehicle.mileage = mileage

        climate = MagicMock()
        climate.is_climate_on = True
        climate.target_temperature = 22
        vehicle.climate = climate

        ts = MagicMock()
        ts.isoformat.return_value = "2024-01-15T10:00:00Z"
        vehicle.timestamp = ts
        vehicle.is_vehicle_active = True

        status = BmwProvider._parse_status(vehicle)
        assert_normalized_status(status)
        assert status["battery_percent"] == 85
        assert status["is_charging"] is True
        assert status["is_plugged_in"] is True
        assert status["charge_remaining_minutes"] == 90
        assert status["doors_locked"] is True
        assert status["doors"]["front_left"] == 1
        assert status["doors"]["front_right"] == 0
        assert status["doors"]["trunk"] == 1
        assert status["location"]["lat"] == 37.7749
        assert status["climate_on"] is True
        assert status["engine_on"] is True
        assert status["last_synced"] == "2024-01-15T10:00:00Z"
        assert status["charge_limits"]["ac"] == 80

    def test_parse_status_minimal(self):
        from providers.bmw.adapter import BmwProvider

        vehicle = MagicMock()
        vehicle.fuel_and_battery = None
        vehicle.doors_and_windows = None
        vehicle.condition_based_services = None
        vehicle.vehicle_location = None
        vehicle.mileage = None
        vehicle.climate = None
        vehicle.timestamp = None
        vehicle.is_vehicle_active = False

        status = BmwProvider._parse_status(vehicle)
        assert_normalized_status(status)
        assert status["battery_percent"] is None
        assert status["is_charging"] is False
        assert status["doors_locked"] is False

    def test_parse_status_unplugged_charging_status(self):
        from providers.bmw.adapter import BmwProvider

        vehicle = MagicMock()
        fb = MagicMock()
        fb.remaining_battery_percent = 50
        cs = MagicMock()
        cs.__str__ = lambda s: "UNPLUGGED"
        fb.charging_status = cs
        fb.charging_time_remaining = None
        fb.remaining_range_electric = None
        fb.remaining_range_fuel = None
        fb.remaining_range_total = None
        fb.charging_target = None
        vehicle.fuel_and_battery = fb
        vehicle.doors_and_windows = None
        vehicle.condition_based_services = None
        vehicle.vehicle_location = None
        vehicle.mileage = None
        vehicle.climate = None
        vehicle.timestamp = "2024-01-01"
        vehicle.is_vehicle_active = False

        status = BmwProvider._parse_status(vehicle)
        assert status["is_charging"] is False
        assert status["is_plugged_in"] is False
        assert status["last_synced"] == "2024-01-01"

    def test_parse_status_location_without_inner(self):
        from providers.bmw.adapter import BmwProvider

        vehicle = MagicMock()
        vehicle.fuel_and_battery = None
        vehicle.doors_and_windows = None
        vehicle.condition_based_services = None
        loc_obj = MagicMock()
        loc_obj.location = None
        vehicle.vehicle_location = loc_obj
        vehicle.mileage = None
        vehicle.climate = None
        vehicle.timestamp = None
        vehicle.is_vehicle_active = False

        status = BmwProvider._parse_status(vehicle)
        assert status["location"]["lat"] is None

    def test_parse_status_doors_all_types(self):
        from providers.bmw.adapter import BmwProvider

        vehicle = MagicMock()
        vehicle.fuel_and_battery = None
        vehicle.condition_based_services = None
        vehicle.vehicle_location = None
        vehicle.mileage = None
        vehicle.climate = None
        vehicle.timestamp = None
        vehicle.is_vehicle_active = False

        dw = MagicMock()
        dw.door_lock_state = MagicMock(__str__=lambda s: "UNLOCKED")
        lids = []
        for name, state in [
            ("front_left_door", "OPEN"),
            ("front_right_door", "CLOSED"),
            ("rear_left_door", "OPEN"),
            ("rear_right_door", "CLOSED"),
            ("trunk", "OPEN"),
            ("hood", "OPEN"),
        ]:
            lid = MagicMock()
            lid.name = name
            lid.state = MagicMock(__str__=lambda s, st=state: st)
            lids.append(lid)
        dw.lids = lids
        vehicle.doors_and_windows = dw

        result = BmwProvider._parse_status(vehicle)
        assert result["doors_locked"] is False
        assert result["doors"]["front_left"] == 1
        assert result["doors"]["front_right"] == 0
        assert result["doors"]["back_left"] == 1
        assert result["doors"]["trunk"] == 1
        assert result["doors"]["hood"] == 1

    def test_parse_status_location(self):
        from providers.bmw.adapter import BmwProvider

        vehicle = MagicMock()
        vehicle.fuel_and_battery = None
        vehicle.doors_and_windows = None
        vehicle.condition_based_services = None
        vehicle.mileage = None
        vehicle.climate = None
        vehicle.timestamp = None
        vehicle.is_vehicle_active = False

        loc_obj = MagicMock()
        loc = MagicMock()
        loc.latitude = 37.5
        loc.longitude = -122.3
        loc_obj.location = loc
        vehicle.vehicle_location = loc_obj

        result = BmwProvider._parse_status(vehicle)
        assert result["location"]["lat"] == 37.5

    def test_parse_status_odometer(self):
        from providers.bmw.adapter import BmwProvider

        vehicle = MagicMock()
        vehicle.fuel_and_battery = None
        vehicle.doors_and_windows = None
        vehicle.condition_based_services = None
        vehicle.vehicle_location = None
        vehicle.climate = None
        vehicle.timestamp = None
        vehicle.is_vehicle_active = False
        vehicle.mileage = (10000, "km")
        result = BmwProvider._parse_status(vehicle)
        assert result["odometer"] is not None

    def test_parse_status_climate(self):
        from providers.bmw.adapter import BmwProvider

        vehicle = MagicMock()
        vehicle.fuel_and_battery = None
        vehicle.doors_and_windows = None
        vehicle.condition_based_services = None
        vehicle.vehicle_location = None
        vehicle.mileage = None
        vehicle.timestamp = None
        vehicle.is_vehicle_active = False
        clim = MagicMock()
        clim.is_climate_on = True
        clim.target_temperature = 22
        vehicle.climate = clim
        result = BmwProvider._parse_status(vehicle)
        assert result["climate_on"] is True
        assert result["climate_temp"] == 22

    def test_parse_status_timestamp_isoformat(self):
        from providers.bmw.adapter import BmwProvider

        vehicle = MagicMock()
        vehicle.fuel_and_battery = None
        vehicle.doors_and_windows = None
        vehicle.condition_based_services = None
        vehicle.vehicle_location = None
        vehicle.mileage = None
        vehicle.climate = None
        vehicle.is_vehicle_active = False
        vehicle.timestamp = datetime(2025, 1, 1, tzinfo=UTC)
        result = BmwProvider._parse_status(vehicle)
        assert "2025" in result["last_synced"]

    def test_parse_status_timestamp_str(self):
        from providers.bmw.adapter import BmwProvider

        vehicle = MagicMock()
        vehicle.fuel_and_battery = None
        vehicle.doors_and_windows = None
        vehicle.condition_based_services = None
        vehicle.vehicle_location = None
        vehicle.mileage = None
        vehicle.climate = None
        vehicle.is_vehicle_active = False
        vehicle.timestamp = "2025-01-01T00:00:00Z"
        result = BmwProvider._parse_status(vehicle)
        assert result["last_synced"] == "2025-01-01T00:00:00Z"

    def test_parse_status_unplugged_int_charge_time(self):
        from providers.bmw.adapter import BmwProvider

        vehicle = MagicMock()
        fb = MagicMock()
        fb.remaining_battery_percent = 50
        cs = MagicMock()
        cs.__str__ = lambda s: "UNPLUGGED"
        fb.charging_status = cs
        fb.charging_time_remaining = 30  # int, not timedelta
        fb.remaining_range_electric = None
        fb.remaining_range_fuel = None
        fb.remaining_range_total = None
        fb.charging_target = None
        vehicle.fuel_and_battery = fb
        vehicle.doors_and_windows = None
        vehicle.condition_based_services = None
        vehicle.vehicle_location = None
        vehicle.mileage = None
        vehicle.climate = None
        vehicle.timestamp = None
        vehicle.is_vehicle_active = False

        result = BmwProvider._parse_status(vehicle)
        assert result["is_plugged_in"] is False
        assert result["is_charging"] is False
        assert result["charge_remaining_minutes"] == 30

    def test_to_miles_helpers(self):
        from providers.bmw.adapter import _to_miles

        assert _to_miles(None) is None
        assert _to_miles((100, "mi")) == 100.0
        result = _to_miles((100, "km"))
        assert abs(result - 62.1) < 0.2
        result = _to_miles(100)
        assert abs(result - 62.1) < 0.2
        assert _to_miles("abc") is None
        v = MagicMock()
        v.value = 50
        v.units = "miles"
        assert _to_miles(v) == 50.0

    def test_to_miles_pint_km(self):
        from providers.bmw.adapter import _to_miles

        v = MagicMock()
        v.value = 100
        v.units = "km"
        result = _to_miles(v)
        assert abs(result - 62.1) < 0.2

    def test_to_miles_invalid(self):
        from providers.bmw.adapter import _to_miles

        assert _to_miles("bad") is None

    def test_bmw_status_keys(self):
        from providers.bmw.adapter import BmwProvider

        mock_vehicle = MagicMock()
        mock_vehicle.fuel_and_battery = None
        mock_vehicle.doors_and_windows = None
        mock_vehicle.condition_based_services = None
        mock_vehicle.vehicle_location = None
        mock_vehicle.mileage = None
        mock_vehicle.climate = None
        mock_vehicle.timestamp = None
        mock_vehicle.is_vehicle_active = False
        result = BmwProvider._parse_status(mock_vehicle)
        assert EXPECTED_STATUS_KEYS.issubset(set(result.keys()))


# ── Adapter: Error Handling ─────────────────────────────────────


class TestBmwAdapterErrorHandling:
    """VehicleApiError passthrough, exception wrapping."""

    @pytest.fixture
    def provider(self):
        with (
            patch("bimmer_connected.account.MyBMWAccount") as MockAccount,
            patch("bimmer_connected.api.regions.Regions") as MockRegions,
        ):
            MockRegions.NORTH_AMERICA = "NA"
            MockRegions.REST_OF_WORLD = "ROW"
            MockRegions.CHINA = "CN"
            mock_account = MagicMock()
            MockAccount.return_value = mock_account

            from providers.bmw.adapter import BmwProvider

            p = BmwProvider(username="user", password="pass")
            p._account = mock_account
            yield p

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "WBA12345678901234"
        mock_vehicle.fuel_and_battery = None
        mock_vehicle.doors_and_windows = None
        mock_vehicle.condition_based_services = None
        mock_vehicle.vehicle_location = None
        mock_vehicle.climate = None
        mock_vehicle.mileage = None
        mock_vehicle.timestamp = None
        mock_vehicle.is_vehicle_active = False
        provider._account.vehicles = [mock_vehicle]

        status = await provider.get_vehicle_status("WBA12345678901234")
        assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_not_found(self):
        from providers.bmw.adapter import BmwProvider

        obj = BmwProvider.__new__(BmwProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._account = MagicMock()
        obj._account.vehicles = []

        with pytest.raises(VehicleApiError, match="not found"):
            await obj.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_generic_error(self):
        from providers.bmw.adapter import BmwProvider

        obj = BmwProvider.__new__(BmwProvider)
        obj._account = MagicMock()
        v = MagicMock()
        v.vin = VID
        obj._account.vehicles = [v]
        with patch.object(BmwProvider, "_parse_status", side_effect=TypeError("bad")):
            with pytest.raises(VehicleApiError, match="BMW failed to get vehicle status"):
                await obj.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_not_found(self):
        from providers.bmw.adapter import BmwProvider

        p = BmwProvider.__new__(BmwProvider)
        p._account = MagicMock()
        p._account.vehicles = []
        with pytest.raises(VehicleApiError, match="not found"):
            await p.refresh_vehicle_data(VID)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_generic_error(self):
        from providers.bmw.adapter import BmwProvider

        obj = BmwProvider.__new__(BmwProvider)
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.vin = VID
        mock_v.remote_services.trigger_remote_vehicle_finder = AsyncMock(
            side_effect=RuntimeError("fail")
        )
        obj._account = MagicMock()
        obj._account.vehicles = [mock_v]

        with pytest.raises(VehicleApiError, match="BMW failed to refresh"):
            await obj.refresh_vehicle_data(VID)

    @pytest.fixture(autouse=False)
    def setup_bmw_gap_mocks(self):
        install_mock_module("bimmer_connected.api.regions")
        install_mock_module("bimmer_connected.account")
        yield
        cleanup_modules("bimmer_connected", "providers.bmw")

    @pytest.mark.asyncio
    async def test_unlock_passthrough_vehicleapierror(self, setup_bmw_gap_mocks):
        from providers.bmw.adapter import BmwProvider

        provider = BmwProvider.__new__(BmwProvider)
        provider._authenticated = True
        provider._login_error = None
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "BMWVIN1"
        mock_account = MagicMock()
        mock_account.vehicles = [mock_vehicle]
        provider._account = mock_account

        mock_vehicle.remote_services.trigger_remote_door_unlock = AsyncMock(
            side_effect=VehicleApiError("already unlocked")
        )
        with pytest.raises(VehicleApiError, match="already unlocked"):
            await provider.unlock("BMWVIN1")

    @pytest.mark.asyncio
    async def test_start_climate_passthrough_vehicleapierror(self, setup_bmw_gap_mocks):
        from providers.bmw.adapter import BmwProvider

        provider = BmwProvider.__new__(BmwProvider)
        provider._authenticated = True
        provider._login_error = None
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "BMWVIN1"
        mock_account = MagicMock()
        mock_account.vehicles = [mock_vehicle]
        provider._account = mock_account

        mock_vehicle.remote_services.trigger_remote_air_conditioning = AsyncMock(
            side_effect=VehicleApiError("climate error")
        )
        with pytest.raises(VehicleApiError, match="climate error"):
            await provider.start_climate("BMWVIN1")

    @pytest.mark.asyncio
    async def test_stop_climate_passthrough_vehicleapierror(self, setup_bmw_gap_mocks):
        from providers.bmw.adapter import BmwProvider

        provider = BmwProvider.__new__(BmwProvider)
        provider._authenticated = True
        provider._login_error = None
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "BMWVIN1"
        mock_account = MagicMock()
        mock_account.vehicles = [mock_vehicle]
        provider._account = mock_account

        mock_vehicle.remote_services.trigger_remote_air_conditioning_stop = AsyncMock(
            side_effect=VehicleApiError("stop climate err")
        )
        with pytest.raises(VehicleApiError, match="stop climate err"):
            await provider.stop_climate("BMWVIN1")

    @pytest.mark.asyncio
    async def test_start_charge_passthrough_vehicleapierror(self, setup_bmw_gap_mocks):
        from providers.bmw.adapter import BmwProvider

        provider = BmwProvider.__new__(BmwProvider)
        provider._authenticated = True
        provider._login_error = None
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "BMWVIN1"
        mock_account = MagicMock()
        mock_account.vehicles = [mock_vehicle]
        provider._account = mock_account

        mock_vehicle.remote_services.trigger_remote_charge_start = AsyncMock(
            side_effect=VehicleApiError("charge err")
        )
        with pytest.raises(VehicleApiError, match="charge err"):
            await provider.start_charge("BMWVIN1")

    @pytest.mark.asyncio
    async def test_stop_charge_passthrough_vehicleapierror(self, setup_bmw_gap_mocks):
        from providers.bmw.adapter import BmwProvider

        provider = BmwProvider.__new__(BmwProvider)
        provider._authenticated = True
        provider._login_error = None
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "BMWVIN1"
        mock_account = MagicMock()
        mock_account.vehicles = [mock_vehicle]
        provider._account = mock_account

        mock_vehicle.remote_services.trigger_remote_charge_stop = AsyncMock(
            side_effect=VehicleApiError("stop charge err")
        )
        with pytest.raises(VehicleApiError, match="stop charge err"):
            await provider.stop_charge("BMWVIN1")

    @pytest.mark.asyncio
    async def test_set_charge_limits_passthrough_vehicleapierror(self, setup_bmw_gap_mocks):
        from providers.bmw.adapter import BmwProvider

        provider = BmwProvider.__new__(BmwProvider)
        provider._authenticated = True
        provider._login_error = None
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "BMWVIN1"
        mock_account = MagicMock()
        mock_account.vehicles = [mock_vehicle]
        provider._account = mock_account

        mock_vehicle.remote_services.trigger_remote_charging_profile = AsyncMock(
            side_effect=VehicleApiError("limits err")
        )
        with pytest.raises(VehicleApiError, match="limits err"):
            await provider.set_charge_limits("BMWVIN1", 80, 90)
