"""Tests for the Tesla provider adapter.

Source: providers/tesla/adapter.py
"""

import asyncio
import sys
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock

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


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestTeslaAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

    @pytest.fixture
    def provider(self):
        with patch("tesla_fleet_api.TeslaFleetApi") as MockApi:
            mock_api = MagicMock()
            mock_api.vehicle = MagicMock()
            MockApi.return_value = mock_api

            from providers.tesla.adapter import TeslaProvider

            p = TeslaProvider(access_token="fake-token")
            p._api = mock_api
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "tesla"
        assert isinstance(provider, VehicleProvider)

    def test_initial_state(self, provider):
        assert provider.otp_pending is False
        assert provider.otp_destination is None

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._api.vehicle.list = AsyncMock(return_value={"response": []})
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_authenticate_failure_raises_auth_error(self, provider):
        provider._api.vehicle.list = AsyncMock(side_effect=Exception("invalid token"))
        with pytest.raises(AuthError, match="Tesla authentication failed"):
            await provider._do_authenticate()
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, provider):
        provider._api.vehicle.list = AsyncMock(return_value={"response": []})
        result = await provider.refresh_session()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, provider):
        provider._api.vehicle.list = AsyncMock(side_effect=Exception("token expired"))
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

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False
        assert provider._api is None

    @pytest.mark.asyncio
    async def test_close_with_api(self, provider):
        provider._api.close = AsyncMock()
        await provider.close()
        provider._api.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_close_without_api(self):
        from providers.tesla.adapter import TeslaProvider

        obj = TeslaProvider.__new__(TeslaProvider)
        obj._api = None
        await obj.close()

    def test_submit_otp(self):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "tok"
        p._api = MagicMock()
        p._authenticated = True
        p._login_error = None
        p.submit_otp("123")

    def test_login_error(self):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._login_error = "oops"
        assert p.login_error == "oops"

    def test_ensure_api_lazy(self):
        install_mock_module("tesla_fleet_api")
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "tok"
        p._api = None
        api = p._ensure_api()
        assert p._api is not None

    @pytest.mark.asyncio
    async def test_keepalive_loop(self):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "tok"
        p._api = MagicMock()
        p._authenticated = True
        p._login_error = None

        calls = 0

        async def fake_refresh():
            nonlocal calls
            calls += 1
            if calls == 1:
                return True
            if calls == 2:
                return False
            raise RuntimeError("x")

        p.refresh_session = fake_refresh
        with patch("asyncio.sleep", new_callable=AsyncMock) as ms:
            ms.side_effect = [None, None, None, asyncio.CancelledError()]
            with pytest.raises(asyncio.CancelledError):
                await p._keepalive_loop()

    @pytest.mark.asyncio
    async def test_start_keepalive(self):
        from providers.tesla.adapter import TeslaProvider

        provider = TeslaProvider.__new__(TeslaProvider)
        provider._access_token = "test"
        provider._authenticated = True
        provider._login_error = None
        provider._api = MagicMock()

        async def _fake_loop():
            pass

        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()

    @pytest.mark.asyncio
    async def test_check_action_status(self):
        from providers.tesla.adapter import TeslaProvider

        provider = TeslaProvider.__new__(TeslaProvider)
        provider._access_token = "test"
        provider._authenticated = True
        provider._login_error = None
        provider._api = MagicMock()
        result = await provider.check_action_status("VIN1")
        assert result is True


# ── Adapter: Vehicle Discovery ──────────────────────────────────


class TestTeslaAdapterVehicleDiscovery:
    """get_vehicles() parsing."""

    @pytest.fixture
    def provider(self):
        with patch("tesla_fleet_api.TeslaFleetApi") as MockApi:
            mock_api = MagicMock()
            mock_api.vehicle = MagicMock()
            MockApi.return_value = mock_api

            from providers.tesla.adapter import TeslaProvider

            p = TeslaProvider(access_token="fake-token")
            p._api = mock_api
            yield p

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._api.vehicle.list = AsyncMock(
            return_value={
                "response": [
                    {
                        "id": "12345",
                        "display_name": "My Tesla",
                        "vehicle_type": "Model 3",
                        "year": "2024",
                    }
                ]
            }
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "tesla"


# ── Adapter: Commands ───────────────────────────────────────────


class TestTeslaAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge."""

    @pytest.fixture
    def provider(self):
        mock_module = MagicMock()
        with patch.dict(sys.modules, {"tesla_fleet_api": mock_module}):
            from providers.tesla.adapter import TeslaProvider

            obj = TeslaProvider.__new__(TeslaProvider)
            obj._access_token = "test_token"
            obj._authenticated = True
            obj._login_error = None
            obj._api = MagicMock()
            obj._api.vehicle = MagicMock()
            obj._api.vehicle.door_lock = AsyncMock()
            obj._api.vehicle.door_unlock = AsyncMock()
            obj._api.vehicle.auto_conditioning_start = AsyncMock()
            obj._api.vehicle.auto_conditioning_stop = AsyncMock()
            obj._api.vehicle.set_temps = AsyncMock()
            obj._api.vehicle.set_preconditioning_max = AsyncMock()
            obj._api.vehicle.remote_seat_heater_request = AsyncMock()
            obj._api.vehicle.remote_steering_wheel_heater_request = AsyncMock()
            obj._api.vehicle.charge_start = AsyncMock()
            obj._api.vehicle.charge_stop = AsyncMock()
            obj._api.vehicle.set_charge_limit = AsyncMock()
            obj._api.vehicle.vehicle_data = AsyncMock(
                return_value={"response": {"charge_state": {}, "climate_state": {}, "vehicle_state": {}, "drive_state": {}}}
            )
            return obj

    @pytest.mark.asyncio
    async def test_lock_success(self, provider):
        await provider.lock(VID)
        provider._api.vehicle.door_lock.assert_awaited_once_with(vehicle_id=VID)

    @pytest.mark.asyncio
    async def test_unlock_success(self, provider):
        await provider.unlock(VID)
        provider._api.vehicle.door_unlock.assert_awaited_once_with(vehicle_id=VID)

    @pytest.mark.asyncio
    async def test_start_climate_success(self, provider):
        await provider.start_climate(VID, temp=72)
        provider._api.vehicle.set_temps.assert_awaited_once()
        provider._api.vehicle.auto_conditioning_start.assert_awaited_once_with(vehicle_id=VID)

    @pytest.mark.asyncio
    async def test_stop_climate_success(self, provider):
        await provider.stop_climate(VID)
        provider._api.vehicle.auto_conditioning_stop.assert_awaited_once_with(vehicle_id=VID)

    @pytest.mark.asyncio
    async def test_start_charge_success(self, provider):
        await provider.start_charge(VID)
        provider._api.vehicle.charge_start.assert_awaited_once_with(vehicle_id=VID)

    @pytest.mark.asyncio
    async def test_stop_charge_success(self, provider):
        await provider.stop_charge(VID)
        provider._api.vehicle.charge_stop.assert_awaited_once_with(vehicle_id=VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_success(self, provider):
        await provider.set_charge_limits(VID, ac=80, dc=90)
        provider._api.vehicle.set_charge_limit.assert_awaited_once_with(vehicle_id=VID, percent=80)

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._api.vehicle.door_lock.side_effect = RuntimeError("boom")
        with pytest.raises(VehicleApiError, match="Tesla lock failed"):
            await provider.lock(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, provider):
        result = await provider.get_vehicle_status(VID)
        assert isinstance(result, dict)
        assert "battery_percent" in result

    @pytest.mark.asyncio
    async def test_start_climate_with_options(self):
        from providers.tesla.adapter import TeslaProvider

        obj = TeslaProvider.__new__(TeslaProvider)
        obj._access_token = "tok"
        obj._authenticated = True
        obj._login_error = None
        obj._api = MagicMock()
        obj._api.vehicle = MagicMock()
        obj._api.vehicle.set_temps = AsyncMock()
        obj._api.vehicle.auto_conditioning_start = AsyncMock()
        obj._api.vehicle.set_preconditioning_max = AsyncMock()
        obj._api.vehicle.remote_seat_heater_request = AsyncMock()
        obj._api.vehicle.remote_steering_wheel_heater_request = AsyncMock()

        await obj.start_climate(
            VID, temp=72, defrost=True, steering_wheel_heat=1,
            driver_seat=3, passenger_seat=1,
        )
        obj._api.vehicle.set_preconditioning_max.assert_awaited_once()
        obj._api.vehicle.remote_steering_wheel_heater_request.assert_awaited_once()
        assert obj._api.vehicle.remote_seat_heater_request.await_count == 2

    @pytest.mark.asyncio
    async def test_start_climate_full(self):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "tok"
        p._api = MagicMock()
        p._authenticated = True
        p._login_error = None
        p._api.vehicle = MagicMock()
        p._api.vehicle.set_temps = AsyncMock()
        p._api.vehicle.auto_conditioning_start = AsyncMock()
        p._api.vehicle.set_preconditioning_max = AsyncMock()
        p._api.vehicle.remote_seat_heater_request = AsyncMock()
        p._api.vehicle.remote_steering_wheel_heater_request = AsyncMock()
        await p.start_climate(VID, temp=75, defrost=True, steering_wheel_heat=1,
                              driver_seat=2, passenger_seat=1, left_rear_seat=3, right_rear_seat=1)
        p._api.vehicle.set_preconditioning_max.assert_awaited_once()
        assert p._api.vehicle.remote_seat_heater_request.await_count == 4
        p._api.vehicle.remote_steering_wheel_heater_request.assert_awaited_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method,attr,match", [
        ("lock", "door_lock", "Tesla lock failed"),
        ("unlock", "door_unlock", "Tesla unlock failed"),
        ("stop_climate", "auto_conditioning_stop", "Tesla stop climate failed"),
        ("start_charge", "charge_start", "Tesla start charge failed"),
        ("stop_charge", "charge_stop", "Tesla stop charge failed"),
    ])
    async def test_command_error(self, method, attr, match):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "tok"
        p._api = MagicMock()
        p._authenticated = True
        p._login_error = None
        setattr(p._api.vehicle, attr, AsyncMock(side_effect=RuntimeError("x")))
        with pytest.raises(VehicleApiError, match=match):
            await getattr(p, method)(VID)

    @pytest.mark.asyncio
    async def test_start_climate_error(self):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "tok"
        p._api = MagicMock()
        p._authenticated = True
        p._login_error = None
        p._api.vehicle.set_temps = AsyncMock(side_effect=RuntimeError("x"))
        with pytest.raises(VehicleApiError, match="Tesla start climate failed"):
            await p.start_climate(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_error(self):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "tok"
        p._api = MagicMock()
        p._authenticated = True
        p._login_error = None
        p._api.vehicle.set_charge_limit = AsyncMock(side_effect=RuntimeError("x"))
        with pytest.raises(VehicleApiError, match="Tesla set charge limits failed"):
            await p.set_charge_limits(VID, ac=80, dc=80)


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestTeslaAdapterStatusParsing:
    """_parse_status() with full data, empty data, edge cases."""

    def test_parse_status_fully_populated(self):
        from providers.tesla.adapter import TeslaProvider

        data = {
            "charge_state": {
                "battery_level": 78,
                "charging_state": "Charging",
                "minutes_to_full_charge": 45,
                "battery_range": 230.5,
                "charge_limit_soc": 90,
                "preconditioning_enabled": True,
                "battery_heater_on": True,
            },
            "climate_state": {
                "is_climate_on": True,
                "driver_temp_setting": 22.0,
                "defrost_mode": 2,
            },
            "vehicle_state": {
                "locked": True,
                "df": 0, "pf": 0, "dr": 0, "pr": 0, "ft": 0, "rt": 1,
                "odometer": 15000.5,
                "tpms_soft_warning_fl": True,
                "tpms_soft_warning_fr": False,
                "tpms_soft_warning_rl": False,
                "tpms_soft_warning_rr": False,
                "tpms_pressure_fl": 2.8,
            },
            "drive_state": {
                "latitude": 37.7749,
                "longitude": -122.4194,
                "shift_state": "D",
                "timestamp": 1705312000000,
            },
        }
        status = TeslaProvider._parse_status(data)
        assert EXPECTED_STATUS_KEYS <= set(status.keys())
        assert status["battery_percent"] == 78
        assert status["is_charging"] is True
        assert status["is_plugged_in"] is True
        assert status["charge_remaining_minutes"] == 45
        assert status["doors_locked"] is True
        assert status["doors"]["trunk"] == 1
        assert status["climate_on"] is True
        assert status["climate_temp"] == "72"
        assert status["defrost_on"] is True
        assert status["engine_on"] is True
        assert status["tire_pressure_warning"] is True

    def test_parse_status_minimal(self):
        from providers.tesla.adapter import TeslaProvider

        status = TeslaProvider._parse_status({})
        assert EXPECTED_STATUS_KEYS <= set(status.keys())
        assert status["battery_percent"] is None
        assert status["is_charging"] is False

    def test_parse_status_not_charging_zero_minutes(self):
        from providers.tesla.adapter import TeslaProvider

        data = {
            "charge_state": {
                "charging_state": "Disconnected",
                "minutes_to_full_charge": 0,
            },
        }
        status = TeslaProvider._parse_status(data)
        assert status["charge_remaining_minutes"] is None
        assert status["is_plugged_in"] is False

    def test_parse_status_bad_timestamp(self):
        from providers.tesla.adapter import TeslaProvider

        data = {"drive_state": {"timestamp": "not_a_number"}}
        status = TeslaProvider._parse_status(data)
        assert status["last_synced"] == "not_a_number"

    def test_tesla_status_keys(self):
        from providers.tesla.adapter import TeslaProvider

        result = TeslaProvider._parse_status({})
        assert EXPECTED_STATUS_KEYS.issubset(set(result.keys()))


# ── Adapter: Error Handling ─────────────────────────────────────


class TestTeslaAdapterErrorHandling:
    """VehicleApiError passthrough, exception wrapping."""

    @pytest.mark.asyncio
    async def test_get_vehicle_status_error_wrapping(self):
        from providers.tesla.adapter import TeslaProvider

        obj = TeslaProvider.__new__(TeslaProvider)
        obj._access_token = "tok"
        obj._authenticated = True
        obj._login_error = None
        obj._api = MagicMock()
        obj._api.vehicle = MagicMock()
        obj._api.vehicle.vehicle_data = AsyncMock(side_effect=RuntimeError("fail"))

        with pytest.raises(VehicleApiError, match="Tesla failed to get vehicle status"):
            await obj.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status_passthrough(self):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "tok"
        p._api = MagicMock()
        p._authenticated = True
        p._login_error = None
        p._api.vehicle.vehicle_data = AsyncMock(side_effect=VehicleApiError("x"))
        with pytest.raises(VehicleApiError, match="x"):
            await p.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "tok"
        p._api = MagicMock()
        p._authenticated = True
        p._login_error = None
        p._api.vehicle.wake_up = AsyncMock(side_effect=RuntimeError("z"))
        with pytest.raises(VehicleApiError, match="Tesla failed to refresh"):
            await p.refresh_vehicle_data(VID)

    @pytest.mark.asyncio
    async def test_start_climate_passthrough_vehicleapierror(self):
        from providers.tesla.adapter import TeslaProvider

        provider = TeslaProvider.__new__(TeslaProvider)
        provider._access_token = "test"
        provider._authenticated = True
        provider._login_error = None
        provider._api = MagicMock()
        provider._api.vehicle.set_temps = AsyncMock(
            side_effect=VehicleApiError("tesla climate err")
        )
        with pytest.raises(VehicleApiError, match="tesla climate err"):
            await provider.start_climate("VIN1")

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self):
        from providers.tesla.adapter import TeslaProvider

        with patch("tesla_fleet_api.TeslaFleetApi") as MockApi:
            mock_api = MagicMock()
            mock_api.vehicle = MagicMock()
            MockApi.return_value = mock_api

            p = TeslaProvider(access_token="fake-token")
            p._api = mock_api
            p._authenticated = True
            p._api.vehicle.vehicle_data = AsyncMock(
                return_value={
                    "response": {
                        "charge_state": {"battery_level": 80, "charging_state": "Complete"},
                        "climate_state": {"is_climate_on": False},
                        "vehicle_state": {"locked": True, "df": 0, "pf": 0, "dr": 0, "pr": 0, "ft": 0, "rt": 0},
                        "drive_state": {"latitude": 37.0, "longitude": -122.0},
                    }
                }
            )
            status = await p.get_vehicle_status("12345")
            assert_normalized_status(status)
            assert status["battery_percent"] == 80

    @pytest.mark.asyncio
    async def test_ensure_api_creates_api(self):
        mock_module = MagicMock()
        with patch.dict(sys.modules, {"tesla_fleet_api": mock_module}):
            from providers.tesla.adapter import TeslaProvider

            obj = TeslaProvider.__new__(TeslaProvider)
            obj._access_token = "tok"
            obj._api = None
            api = obj._ensure_api()
            assert api is not None

    @pytest.mark.asyncio
    async def test_refresh_session(self):
        from providers.tesla.adapter import TeslaProvider

        obj = TeslaProvider.__new__(TeslaProvider)
        obj._access_token = "tok"
        obj._authenticated = False
        obj._login_error = None
        obj._api = MagicMock()
        obj._api.vehicle = MagicMock()
        obj._api.vehicle.list = AsyncMock(return_value={"response": []})

        result = await obj.refresh_session()
        assert result is True
        assert obj._authenticated is True

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self):
        from providers.tesla.adapter import TeslaProvider

        obj = TeslaProvider.__new__(TeslaProvider)
        obj._access_token = "tok"
        obj._authenticated = True
        obj._login_error = None
        obj._api = MagicMock()
        obj._api.vehicle = MagicMock()
        obj._api.vehicle.list = AsyncMock(side_effect=RuntimeError("fail"))

        result = await obj.refresh_session()
        assert result is False
        assert obj._authenticated is False
