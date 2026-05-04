"""Tests for the Subaru provider adapter.

Source: providers/subaru/adapter.py
"""

import asyncio
import sys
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
def setup_subaru_mocks():
    install_mock_module("subarulink")
    yield
    cleanup_modules("subarulink", "providers.subaru", "src.providers.subaru")


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestSubaruAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

    @pytest.fixture
    def provider(self):
        from providers.subaru.adapter import SubaruProvider

        p = SubaruProvider(username="user", password="pass", device_id="dev123", pin="1234")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "subaru"
        assert isinstance(provider, VehicleProvider)

    def test_get_auth_status(self, provider):
        status = provider.get_auth_status()
        assert "authenticated" in status
        assert "otp_pending" in status

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False

    def test_submit_otp_noop(self):
        from providers.subaru.adapter import SubaruProvider

        provider = SubaruProvider.__new__(SubaruProvider)
        provider._authenticated = True
        provider._login_error = None
        provider.submit_otp("123456")

    async def test_authenticate_import_error(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._username = "u"
        obj._password = "p"
        obj._device_id = "d"
        obj._pin = "1234"
        obj._device_name = "Test"
        obj._controller = None
        obj._authenticated = False
        obj._login_error = None

        with patch.dict(sys.modules, {"subarulink": None}):
            with pytest.raises(VehicleApiError, match="not installed"):
                await obj.authenticate()

    async def test_authenticate_general_error(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._username = "u"
        obj._password = "p"
        obj._device_id = "d"
        obj._pin = "1234"
        obj._device_name = "Test"
        obj._controller = None
        obj._authenticated = False
        obj._login_error = None

        mock_sub = MagicMock()
        mock_ctrl = MagicMock()
        mock_ctrl.connect = AsyncMock(side_effect=RuntimeError("bad creds"))
        mock_sub.Controller.return_value = mock_ctrl

        with patch.dict(sys.modules, {"subarulink": mock_sub}):
            with pytest.raises(AuthError, match="Subaru authentication failed"):
                await obj._do_authenticate()

    async def test_refresh_session(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._username = "u"
        obj._password = "p"
        obj._device_id = "d"
        obj._pin = "1234"
        obj._device_name = "Test"
        obj._authenticated = True
        obj._login_error = None
        obj._controller = AsyncMock()
        obj._controller.connect = AsyncMock()

        result = await obj.refresh_session()
        assert result is True

    async def test_refresh_session_failure(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._username = "u"
        obj._password = "p"
        obj._device_id = "d"
        obj._pin = "1234"
        obj._device_name = "Test"
        obj._authenticated = True
        obj._login_error = None
        obj._controller = AsyncMock()
        obj._controller.connect = AsyncMock(side_effect=RuntimeError("fail"))

        result = await obj.refresh_session()
        assert result is False

    async def test_refresh_session_no_controller(self):
        from providers.subaru.adapter import SubaruProvider

        provider = SubaruProvider.__new__(SubaruProvider)
        provider._username = "u"
        provider._password = "p"
        provider._device_id = "d"
        provider._pin = "1234"
        provider._device_name = "Test"
        provider._authenticated = True
        provider._login_error = None
        provider._controller = None

        with patch.object(
            type(provider), "authenticate", new_callable=AsyncMock, return_value=True
        ):
            result = await provider.refresh_session()
            assert result is True

    async def test_close(self):
        from providers.subaru.adapter import SubaruProvider

        provider = SubaruProvider.__new__(SubaruProvider)
        provider._authenticated = True
        provider._login_error = None
        provider._controller = AsyncMock()

        await provider.close()
        assert provider._authenticated is False

    async def test_start_keepalive(self):
        from providers.subaru.adapter import SubaruProvider

        provider = SubaruProvider.__new__(SubaruProvider)
        provider._authenticated = True
        provider._login_error = None
        provider._controller = AsyncMock()

        async def _fake_loop():
            pass

        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()


# ── Adapter: Vehicle Discovery ──────────────────────────────────


class TestSubaruAdapterVehicleDiscovery:
    """get_vehicles() parsing."""

    async def test_get_vehicles_success(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._controller = AsyncMock()
        obj._controller.get_vehicles = MagicMock(return_value=["VIN1"])
        obj._controller.get_data = AsyncMock(
            return_value={
                "vehicle_name": "My Subaru",
                "model_name": "Outback",
                "model_year": "2024",
            }
        )

        vehicles = await obj.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "VIN1"


# ── Adapter: Commands ───────────────────────────────────────────


class TestSubaruAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge, set_charge_limits."""

    def _make_provider(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._username = "u"
        obj._password = "p"
        obj._device_id = "d"
        obj._pin = "1234"
        obj._device_name = "Test"
        obj._authenticated = True
        obj._login_error = None
        obj._controller = AsyncMock()
        return obj

    async def test_lock_success(self):
        obj = self._make_provider()
        obj._controller.lock = AsyncMock()
        await obj.lock(VID)

    async def test_lock_error(self):
        obj = self._make_provider()
        obj._controller.lock = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to lock"):
            await obj.lock(VID)

    async def test_unlock_success(self):
        obj = self._make_provider()
        obj._controller.unlock = AsyncMock()
        await obj.unlock(VID)

    async def test_unlock_error(self):
        obj = self._make_provider()
        obj._controller.unlock = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to unlock"):
            await obj.unlock(VID)

    async def test_start_climate_error(self):
        obj = self._make_provider()
        obj._controller.remote_start = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to start climate"):
            await obj.start_climate(VID)

    async def test_start_climate_with_options(self):
        obj = self._make_provider()
        obj._controller.remote_start = AsyncMock()
        await obj.start_climate(
            VID,
            temp=72,
            defrost=True,
            duration=10,
            steering_wheel_heat=1,
            driver_seat=3,
            passenger_seat=1,
        )
        obj._controller.remote_start.assert_awaited_once()

    async def test_start_climate_with_heating(self):
        obj = self._make_provider()
        obj._controller.remote_start = AsyncMock()
        await obj.start_climate(VID, temp=72, heating=True)
        obj._controller.remote_start.assert_awaited_once()

    async def test_stop_climate_success(self):
        obj = self._make_provider()
        obj._controller.remote_stop = AsyncMock()
        await obj.stop_climate(VID)

    async def test_stop_climate_error(self):
        obj = self._make_provider()
        obj._controller.remote_stop = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to stop climate"):
            await obj.stop_climate(VID)

    async def test_start_charge_success(self):
        obj = self._make_provider()
        obj._controller.charge_start = AsyncMock()
        await obj.start_charge(VID)

    async def test_start_charge_error(self):
        obj = self._make_provider()
        obj._controller.charge_start = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to start charging"):
            await obj.start_charge(VID)

    async def test_stop_charge_noop(self):
        obj = self._make_provider()
        await obj.stop_charge(VID)

    async def test_set_charge_limits_noop(self):
        obj = self._make_provider()
        await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_refresh_vehicle_data_success(self):
        obj = self._make_provider()
        obj._controller.update = AsyncMock()
        await obj.refresh_vehicle_data(VID)

    async def test_refresh_vehicle_data_error(self):
        obj = self._make_provider()
        obj._controller.update = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to refresh"):
            await obj.refresh_vehicle_data(VID)

    async def test_check_action_status(self):
        obj = self._make_provider()
        result = await obj.check_action_status(VID)
        assert result is True


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestSubaruAdapterStatusParsing:
    """_parse_status() correctness."""

    def test_parse_status_fully_populated(self):
        from providers.subaru.adapter import SubaruProvider

        data = {
            "ev_status": {
                "ev_battery_level": 80,
                "ev_is_charging": True,
                "ev_plugged_in": True,
                "ev_charge_time_remaining": 90,
                "ev_range_miles": 200,
                "ev_charge_limit_ac": 80,
                "ev_charge_limit_dc": 90,
                "ev_battery_preconditioning": True,
            },
            "dist_to_empty": 300,
            "door_lock_status": "LOCKED",
            "door_front_left_status": "OPEN",
            "door_front_right_status": "CLOSED",
            "door_rear_left_status": "CLOSED",
            "door_rear_right_status": "CLOSED",
            "door_boot_status": "CLOSED",
            "door_engine_hood_status": "CLOSED",
            "engine_running": True,
            "climate_status": "ON",
            "climate_set_temp": "72",
            "defrost_status": "ON",
            "latitude": 40.7,
            "longitude": -74.0,
            "odometer": 25000,
            "battery_voltage": 12.5,
            "tire_pressure_fl": 32,
            "tire_pressure_fr": 32,
            "tire_pressure_rl": 32,
            "tire_pressure_rr": 32,
            "fuel_level_low": False,
            "last_updated": "2024-01-15",
        }

        status = SubaruProvider._parse_status(data)
        assert_normalized_status(status)
        assert status["battery_percent"] == 80
        assert status["is_charging"] is True
        assert status["doors_locked"] is True
        assert status["doors"]["front_left"] == 1
        assert status["engine_on"] is True
        assert status["climate_on"] is True
        assert status["total_range_miles"] == 500

    def test_parse_status_minimal(self):
        from providers.subaru.adapter import SubaruProvider

        status = SubaruProvider._parse_status({})
        assert_normalized_status(status)

    def test_parse_status_tire_warning(self):
        from providers.subaru.adapter import SubaruProvider

        data = {
            "ev_status": {},
            "tire_pressure_fl": 25,
            "tire_pressure_fr": 32,
            "tire_pressure_rl": 32,
            "tire_pressure_rr": 32,
        }
        status = SubaruProvider._parse_status(data)
        assert status["tire_pressure_warning"] is True

    def test_parse_status_fuel_range_km_heuristic(self):
        from providers.subaru.adapter import SubaruProvider

        data = {"ev_status": {}, "dist_to_empty": 600}
        status = SubaruProvider._parse_status(data)
        assert status["fuel_range_miles"] is not None
        assert status["fuel_range_miles"] < 600

    def test_parse_status_ev_only_range(self):
        from providers.subaru.adapter import SubaruProvider

        data = {
            "ev_status": {"ev_range_miles": 200},
        }
        status = SubaruProvider._parse_status(data)
        assert status["total_range_miles"] == 200

    def test_bool_to_int_helper(self):
        from providers.subaru.adapter import _bool_to_int

        assert _bool_to_int(None) == 0
        assert _bool_to_int(True) == 1
        assert _bool_to_int(False) == 0


# ── Adapter: Error Handling ─────────────────────────────────────


class TestSubaruAdapterErrorHandling:
    """VehicleApiError passthrough, exception wrapping."""

    async def test_get_vehicle_status_none_data(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._username = "u"
        obj._password = "p"
        obj._device_id = "d"
        obj._pin = "1234"
        obj._device_name = "Test"
        obj._authenticated = True
        obj._login_error = None
        obj._controller = AsyncMock()
        obj._controller.get_data = AsyncMock(return_value=None)

        with pytest.raises(VehicleApiError, match="No data returned"):
            await obj.get_vehicle_status(VID)

    async def test_get_vehicle_status_exception_wrapping(self):
        from providers.subaru.adapter import SubaruProvider

        provider = SubaruProvider.__new__(SubaruProvider)
        provider._username = "u"
        provider._password = "p"
        provider._device_id = "d"
        provider._pin = "1234"
        provider._device_name = "Test"
        provider._authenticated = True
        provider._login_error = None
        provider._controller = AsyncMock()
        provider._controller.get_data = AsyncMock(side_effect=RuntimeError("data fail"))

        with pytest.raises(VehicleApiError, match="Failed to get vehicle status"):
            await provider.get_vehicle_status("VIN1")

    async def test_get_vehicle_status_generic_error(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._controller = AsyncMock()
        obj._controller.get_data = AsyncMock(side_effect=RuntimeError("fail"))

        with pytest.raises(VehicleApiError, match="Failed to get vehicle status"):
            await obj.get_vehicle_status(VID)


# ── Adapter: Gap-Fill Tests ────────────────────────────────────


class TestSubaruAdapterGapFill:
    """Additional tests to cover remaining missed lines."""

    def test_otp_pending_property(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        assert obj.otp_pending is False

    def test_otp_destination_property(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        assert obj.otp_destination is None

    def test_login_error_property(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._login_error = "some error"
        assert obj.login_error == "some error"

    async def test_authenticate_success(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._username = "u"
        obj._password = "p"
        obj._device_id = "d"
        obj._pin = "1234"
        obj._device_name = "Test"
        obj._controller = None
        obj._authenticated = False
        obj._login_error = None

        mock_sub = MagicMock()
        mock_ctrl = MagicMock()
        mock_ctrl.connect = AsyncMock()
        mock_ctrl.get_vehicles = MagicMock(return_value=["VIN1", "VIN2"])
        mock_sub.Controller.return_value = mock_ctrl

        with patch.dict(sys.modules, {"subarulink": mock_sub}):
            result = await obj.authenticate()
            assert result is True
            assert obj._authenticated is True
            assert obj._login_error is None

    async def test_get_vehicles_not_authenticated(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._controller = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.get_vehicles()

    async def test_get_vehicle_status_not_authenticated(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._controller = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.get_vehicle_status(VID)

    async def test_get_vehicle_status_success(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._controller = AsyncMock()
        obj._controller.get_data = AsyncMock(
            return_value={
                "ev_status": {"ev_battery_level": 80},
            }
        )

        result = await obj.get_vehicle_status(VID)
        assert_normalized_status(result)
        assert result["battery_percent"] == 80

    async def test_refresh_vehicle_data_not_authenticated(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._controller = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.refresh_vehicle_data(VID)

    async def test_lock_not_authenticated(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._controller = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.lock(VID)

    async def test_unlock_not_authenticated(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._controller = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.unlock(VID)

    async def test_start_climate_not_authenticated(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._controller = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.start_climate(VID)

    async def test_start_climate_passthrough(self):
        """Cover except (AuthError, VehicleApiError): raise passthrough line."""
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._controller = AsyncMock()
        obj._controller.remote_start = AsyncMock(side_effect=VehicleApiError("already running"))

        with pytest.raises(VehicleApiError, match="already running"):
            await obj.start_climate(VID)

    async def test_stop_climate_not_authenticated(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._controller = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.stop_climate(VID)

    async def test_start_charge_not_authenticated(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._controller = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.start_charge(VID)

    async def test_stop_charge_not_authenticated(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._controller = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.stop_charge(VID)

    async def test_set_charge_limits_not_authenticated(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._controller = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_keepalive_loop_branches(self):
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._username = "u"
        obj._password = "p"
        obj._device_id = "d"
        obj._pin = "1234"
        obj._device_name = "Test"
        obj._authenticated = True
        obj._login_error = None
        obj._controller = AsyncMock()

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

    async def test_close_exception_handling(self):
        """Cover close() where setting _controller = None is in a try block."""
        from providers.subaru.adapter import SubaruProvider

        obj = SubaruProvider.__new__(SubaruProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._controller = MagicMock()

        await obj.close()
        assert obj._authenticated is False
        assert obj._controller is None
