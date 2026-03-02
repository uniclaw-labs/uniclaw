"""Tests for the Skoda provider adapter.

Source: providers/skoda/adapter.py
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
def setup_skoda_mocks():
    import aiohttp as _real_aiohttp
    install_mock_module("skodaconnect")
    install_mock_module("aiohttp")
    yield
    cleanup_modules("skodaconnect", "aiohttp", "providers.skoda", "src.providers.skoda")
    # Restore real aiohttp so subsequent tests can use it
    sys.modules["aiohttp"] = _real_aiohttp


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestSkodaAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

    @pytest.fixture
    def provider(self):
        from providers.skoda.adapter import SkodaProvider

        p = SkodaProvider(username="user", password="pass")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "skoda"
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
        from providers.skoda.adapter import SkodaProvider

        provider = SkodaProvider.__new__(SkodaProvider)
        provider._username = "u"
        provider._password = "p"
        provider._authenticated = True
        provider._login_error = None
        provider._session = MagicMock()
        provider._connection = MagicMock()
        provider.submit_otp("123456")

    async def test_authenticate_import_error(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._session = None
        obj._connection = None
        obj._authenticated = False
        obj._login_error = None

        with patch.dict(sys.modules, {"skodaconnect": None}):
            with pytest.raises(VehicleApiError, match="not installed"):
                await obj.authenticate()

    async def test_authenticate_general_error(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._session = None
        obj._connection = None
        obj._authenticated = False
        obj._login_error = None

        mock_skoda = MagicMock()
        mock_conn = MagicMock()
        mock_conn.doLogin = AsyncMock(side_effect=RuntimeError("bad creds"))
        mock_skoda.Connection.return_value = mock_conn

        with patch.dict(sys.modules, {"skodaconnect": mock_skoda}):
            with patch("aiohttp.ClientSession", return_value=MagicMock()):
                with pytest.raises(AuthError, match="Skoda authentication failed"):
                    await obj.authenticate()

    async def test_refresh_session_success(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = False
        obj._login_error = None
        obj._session = MagicMock()
        obj._connection = MagicMock()
        obj._connection.doLogin = AsyncMock()
        obj._connection.update = AsyncMock()

        result = await obj.refresh_session()
        assert result is True

    async def test_refresh_session_no_connection(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = False
        obj._login_error = None
        obj._session = None
        obj._connection = None

        mock_skoda = MagicMock()
        mock_conn = MagicMock()
        mock_conn.doLogin = AsyncMock()
        mock_conn.update = AsyncMock()
        mock_conn.vehicles = []
        mock_skoda.Connection.return_value = mock_conn

        with patch.dict(sys.modules, {"skodaconnect": mock_skoda}):
            with patch("aiohttp.ClientSession", return_value=MagicMock()):
                result = await obj.refresh_session()
                assert result is True

    async def test_refresh_session_failure(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._session = MagicMock()
        obj._connection = MagicMock()
        obj._connection.doLogin = AsyncMock(side_effect=RuntimeError("fail"))

        result = await obj.refresh_session()
        assert result is False

    async def test_close(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._session = MagicMock()
        obj._session.closed = False
        obj._session.close = AsyncMock()
        obj._connection = MagicMock()

        await obj.close()
        assert obj._authenticated is False
        assert obj._connection is None

    async def test_close_session_error(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._session = MagicMock()
        obj._session.closed = False
        obj._session.close = AsyncMock(side_effect=RuntimeError("fail"))
        obj._connection = MagicMock()

        await obj.close()
        assert obj._authenticated is False

    async def test_keepalive_loop(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._session = MagicMock()
        obj._connection = MagicMock()
        obj._connection.doLogin = AsyncMock()
        obj._connection.update = AsyncMock()

        with patch("providers.skoda.adapter.REFRESH_INTERVAL_HOURS", 0):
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

    async def test_start_keepalive(self):
        from providers.skoda.adapter import SkodaProvider

        provider = SkodaProvider.__new__(SkodaProvider)
        provider._username = "u"
        provider._password = "p"
        provider._authenticated = True
        provider._login_error = None
        provider._session = MagicMock()
        provider._connection = MagicMock()

        async def _fake_loop():
            pass

        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()


# ── Adapter: Vehicle Discovery ──────────────────────────────────


class TestSkodaAdapterVehicleDiscovery:
    """get_vehicles() parsing."""

    async def test_get_vehicles_not_authenticated(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = False
        obj._connection = None
        obj._login_error = None

        with pytest.raises(AuthError):
            await obj.get_vehicles()

    async def test_get_vehicles_success(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.vin = "SKOVIN123"
        mock_v.nickname = "My Skoda"
        mock_v.model = "Enyaq"
        mock_v.model_year = "2024"
        obj._connection = MagicMock()
        obj._connection.vehicles = [mock_v]

        vehicles = await obj.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].id == "SKOVIN123"

    async def test_find_vehicle_not_found(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.vin = "OTHER"
        obj._connection = MagicMock()
        obj._connection.vehicles = [mock_v]

        with pytest.raises(VehicleApiError, match="not found"):
            obj._find_vehicle("UNKNOWN")


# ── Adapter: Commands ───────────────────────────────────────────


class TestSkodaAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge, set_charge_limits."""

    def _make_provider(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.vin = VID
        obj._connection = MagicMock()
        obj._connection.vehicles = [mock_v]
        obj._connection.update = AsyncMock()
        return obj, mock_v

    async def test_lock_success(self):
        obj, mock_v = self._make_provider()
        mock_v.set_lock = AsyncMock()
        await obj.lock(VID)
        mock_v.set_lock.assert_awaited_once_with("lock")

    async def test_lock_error(self):
        obj, mock_v = self._make_provider()
        mock_v.set_lock = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to lock"):
            await obj.lock(VID)

    async def test_unlock_success(self):
        obj, mock_v = self._make_provider()
        mock_v.set_lock = AsyncMock()
        await obj.unlock(VID)
        mock_v.set_lock.assert_awaited_once_with("unlock")

    async def test_unlock_error(self):
        obj, mock_v = self._make_provider()
        mock_v.set_lock = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to unlock"):
            await obj.unlock(VID)

    async def test_start_climate_success(self):
        obj, mock_v = self._make_provider()
        mock_v.set_climatisation = AsyncMock()
        await obj.start_climate(VID, temp=72)
        mock_v.set_climatisation.assert_awaited_once()

    async def test_start_climate_error(self):
        obj, mock_v = self._make_provider()
        mock_v.set_climatisation = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to start climate"):
            await obj.start_climate(VID)

    async def test_stop_climate_success(self):
        obj, mock_v = self._make_provider()
        mock_v.set_climatisation = AsyncMock()
        await obj.stop_climate(VID)
        mock_v.set_climatisation.assert_awaited_once_with(mode="off")

    async def test_stop_climate_error(self):
        obj, mock_v = self._make_provider()
        mock_v.set_climatisation = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to stop climate"):
            await obj.stop_climate(VID)

    async def test_start_charge_success(self):
        obj, mock_v = self._make_provider()
        mock_v.set_charger = AsyncMock()
        await obj.start_charge(VID)
        mock_v.set_charger.assert_awaited_once_with("start")

    async def test_start_charge_error(self):
        obj, mock_v = self._make_provider()
        mock_v.set_charger = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to start charging"):
            await obj.start_charge(VID)

    async def test_stop_charge_success(self):
        obj, mock_v = self._make_provider()
        mock_v.set_charger = AsyncMock()
        await obj.stop_charge(VID)
        mock_v.set_charger.assert_awaited_once_with("stop")

    async def test_stop_charge_error(self):
        obj, mock_v = self._make_provider()
        mock_v.set_charger = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to stop charging"):
            await obj.stop_charge(VID)

    async def test_set_charge_limits_success(self):
        obj, mock_v = self._make_provider()
        mock_v.set_charge_limit = AsyncMock()
        await obj.set_charge_limits(VID, ac=80, dc=90)
        mock_v.set_charge_limit.assert_awaited_once_with(limit=80)

    async def test_set_charge_limits_error(self):
        obj, mock_v = self._make_provider()
        mock_v.set_charge_limit = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to set charge limits"):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_refresh_vehicle_data_success(self):
        obj, _ = self._make_provider()
        await obj.refresh_vehicle_data(VID)

    async def test_refresh_vehicle_data_error(self):
        obj, _ = self._make_provider()
        obj._connection.update = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to refresh"):
            await obj.refresh_vehicle_data(VID)

    async def test_check_action_status(self):
        obj, _ = self._make_provider()
        result = await obj.check_action_status(VID)
        assert result is True


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestSkodaAdapterStatusParsing:
    """_parse_status() correctness."""

    def test_parse_status_fully_populated(self):
        from providers.skoda.adapter import SkodaProvider

        vehicle = MagicMock()
        vehicle.battery_level = 65
        vehicle.charging = True
        vehicle.external_power = True
        vehicle.charge_max_ampere = None
        vehicle.charging_time_left = "02:30"
        vehicle.electric_range = 200
        vehicle.combustion_range = 300
        vehicle.combined_range = 500
        vehicle.door_locked = True
        vehicle.door_left_front_open = False
        vehicle.door_right_front_open = True
        vehicle.door_left_back_open = False
        vehicle.door_right_back_open = False
        vehicle.trunk_open = False
        vehicle.hood_open = False
        vehicle.climatisation_on = True
        vehicle.climatisation_target_temperature = 22
        vehicle.position_latitude = 48.2
        vehicle.position_longitude = 16.3
        vehicle.odometer = 30000
        vehicle.battery_preconditioning = True
        vehicle.charge_max_ac_setting = 80
        vehicle.charge_max_dc_setting = 90
        vehicle.engine_running = False
        vehicle.window_heater = True
        vehicle.battery_12v = 95
        vehicle.tire_pressure_warning = False
        vehicle.fuel_level_low = False
        vehicle.last_connected = "2024-01-15"

        status = SkodaProvider._parse_status(vehicle)
        assert_normalized_status(status)
        assert status["battery_percent"] == 65
        assert status["is_charging"] is True
        assert status["charge_remaining_minutes"] == 150
        assert status["doors"]["front_right"] == 1
        assert status["climate_temp"] == "72"

    def test_parse_status_minimal(self):
        from providers.skoda.adapter import SkodaProvider

        vehicle = MagicMock(spec=[])
        status = SkodaProvider._parse_status(vehicle)
        assert_normalized_status(status)

    def test_parse_status_numeric_charge_time(self):
        from providers.skoda.adapter import SkodaProvider

        vehicle = MagicMock()
        vehicle.battery_level = 50
        vehicle.charging = False
        vehicle.external_power = False
        vehicle.charge_max_ampere = None
        vehicle.charging_time_left = 120
        vehicle.electric_range = None
        vehicle.combustion_range = None
        vehicle.combined_range = None
        vehicle.door_locked = False
        vehicle.door_left_front_open = None
        vehicle.door_right_front_open = None
        vehicle.door_left_back_open = None
        vehicle.door_right_back_open = None
        vehicle.trunk_open = None
        vehicle.hood_open = None
        vehicle.climatisation_on = False
        vehicle.climatisation_target_temperature = None
        vehicle.position_latitude = None
        vehicle.position_longitude = None
        vehicle.odometer = None
        vehicle.battery_preconditioning = None
        vehicle.charge_max_ac_setting = None
        vehicle.charge_max_dc_setting = None
        vehicle.engine_running = None
        vehicle.window_heater = None
        vehicle.battery_12v = None
        vehicle.tire_pressure_warning = False
        vehicle.fuel_level_low = False
        vehicle.last_connected = None

        status = SkodaProvider._parse_status(vehicle)
        assert status["charge_remaining_minutes"] == 120

    def test_parse_status_bad_charge_time(self):
        from providers.skoda.adapter import SkodaProvider

        vehicle = MagicMock()
        vehicle.battery_level = 50
        vehicle.charging = False
        vehicle.external_power = False
        vehicle.charge_max_ampere = None
        vehicle.charging_time_left = "bad:format:extra"
        vehicle.electric_range = None
        vehicle.combustion_range = None
        vehicle.combined_range = None
        vehicle.door_locked = False
        vehicle.door_left_front_open = None
        vehicle.door_right_front_open = None
        vehicle.door_left_back_open = None
        vehicle.door_right_back_open = None
        vehicle.trunk_open = None
        vehicle.hood_open = None
        vehicle.climatisation_on = False
        vehicle.climatisation_target_temperature = None
        vehicle.position_latitude = None
        vehicle.position_longitude = None
        vehicle.odometer = None
        vehicle.battery_preconditioning = None
        vehicle.charge_max_ac_setting = None
        vehicle.charge_max_dc_setting = None
        vehicle.engine_running = None
        vehicle.window_heater = None
        vehicle.battery_12v = None
        vehicle.tire_pressure_warning = False
        vehicle.fuel_level_low = False
        vehicle.last_connected = None

        status = SkodaProvider._parse_status(vehicle)
        assert status["charge_remaining_minutes"] is None

    def test_bool_to_int_helper(self):
        from providers.skoda.adapter import _bool_to_int

        assert _bool_to_int(None) == 0
        assert _bool_to_int(True) == 1
        assert _bool_to_int(False) == 0


# ── Adapter: Error Handling ─────────────────────────────────────


class TestSkodaAdapterErrorHandling:
    """VehicleApiError passthrough, exception wrapping."""

    async def test_get_vehicle_status_generic_error(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._session = MagicMock()

        mock_v = MagicMock()
        mock_v.vin = VID
        type(mock_v).battery_level = property(
            lambda s: (_ for _ in ()).throw(RuntimeError("boom"))
        )
        obj._connection = MagicMock()
        obj._connection.vehicles = [mock_v]

        with pytest.raises(VehicleApiError, match="Failed to get vehicle status"):
            await obj.get_vehicle_status(VID)

    async def test_get_vehicle_status_exception_wrapping(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._session = MagicMock()
        mock_v = MagicMock()
        mock_v.vin = "SKODAVIN1"
        obj._connection = MagicMock()
        obj._connection.vehicles = [mock_v]

        with patch.object(type(obj), '_parse_status', side_effect=RuntimeError("parse fail")):
            with pytest.raises(VehicleApiError, match="Failed to get vehicle status"):
                await obj.get_vehicle_status("SKODAVIN1")


# ── Adapter: Gap-Fill Tests ────────────────────────────────────


class TestSkodaAdapterGapFill:
    """Additional tests to cover remaining missed lines."""

    def _make_provider(self):
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.vin = VID
        obj._connection = MagicMock()
        obj._connection.vehicles = [mock_v]
        obj._connection.update = AsyncMock()
        obj._session = MagicMock()
        return obj, mock_v

    def test_find_vehicle_not_authenticated(self):
        """Cover line 142: _find_vehicle when connection is None."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._connection = None

        with pytest.raises(AuthError, match="Not authenticated"):
            obj._find_vehicle(VID)

    async def test_get_vehicle_status_not_authenticated(self):
        """Cover line 150: auth guard."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._connection = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.get_vehicle_status(VID)

    async def test_get_vehicle_status_passthrough(self):
        """Cover line 156: VehicleApiError passthrough."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._connection = MagicMock()
        obj._connection.vehicles = []

        with pytest.raises(VehicleApiError, match="not found"):
            await obj.get_vehicle_status(VID)

    async def test_refresh_vehicle_data_not_authenticated(self):
        """Cover line 163: auth guard."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._connection = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.refresh_vehicle_data(VID)

    async def test_lock_not_authenticated(self):
        """Cover line 174: auth guard."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._connection = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.lock(VID)

    async def test_lock_passthrough(self):
        """Cover line 181: VehicleApiError passthrough."""
        obj, mock_v = self._make_provider()
        mock_v.set_lock = AsyncMock(side_effect=VehicleApiError("lock err"))
        with pytest.raises(VehicleApiError, match="lock err"):
            await obj.lock(VID)

    async def test_unlock_not_authenticated(self):
        """Cover line 188: auth guard."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._connection = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.unlock(VID)

    async def test_unlock_passthrough(self):
        """Cover line 195: VehicleApiError passthrough."""
        obj, mock_v = self._make_provider()
        mock_v.set_lock = AsyncMock(side_effect=VehicleApiError("unlock err"))
        with pytest.raises(VehicleApiError, match="unlock err"):
            await obj.unlock(VID)

    async def test_start_climate_not_authenticated(self):
        """Cover line 214: auth guard."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._connection = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.start_climate(VID)

    async def test_start_climate_passthrough(self):
        """Cover line 231: VehicleApiError passthrough."""
        obj, mock_v = self._make_provider()
        mock_v.set_climatisation = AsyncMock(
            side_effect=VehicleApiError("climate err")
        )
        with pytest.raises(VehicleApiError, match="climate err"):
            await obj.start_climate(VID)

    async def test_stop_climate_not_authenticated(self):
        """Cover line 238: auth guard."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._connection = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.stop_climate(VID)

    async def test_stop_climate_passthrough(self):
        """Cover line 245: VehicleApiError passthrough."""
        obj, mock_v = self._make_provider()
        mock_v.set_climatisation = AsyncMock(
            side_effect=VehicleApiError("stop climate err")
        )
        with pytest.raises(VehicleApiError, match="stop climate err"):
            await obj.stop_climate(VID)

    async def test_start_charge_not_authenticated(self):
        """Cover line 252: auth guard."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._connection = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.start_charge(VID)

    async def test_start_charge_passthrough(self):
        """Cover line 259: VehicleApiError passthrough."""
        obj, mock_v = self._make_provider()
        mock_v.set_charger = AsyncMock(
            side_effect=VehicleApiError("charge err")
        )
        with pytest.raises(VehicleApiError, match="charge err"):
            await obj.start_charge(VID)

    async def test_stop_charge_not_authenticated(self):
        """Cover line 266: auth guard."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._connection = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.stop_charge(VID)

    async def test_stop_charge_passthrough(self):
        """Cover line 273: VehicleApiError passthrough."""
        obj, mock_v = self._make_provider()
        mock_v.set_charger = AsyncMock(
            side_effect=VehicleApiError("stop charge err")
        )
        with pytest.raises(VehicleApiError, match="stop charge err"):
            await obj.stop_charge(VID)

    async def test_set_charge_limits_not_authenticated(self):
        """Cover line 282: auth guard."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._connection = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_set_charge_limits_passthrough(self):
        """Cover line 294: VehicleApiError passthrough."""
        obj, mock_v = self._make_provider()
        mock_v.set_charge_limit = AsyncMock(
            side_effect=VehicleApiError("limit err")
        )
        with pytest.raises(VehicleApiError, match="limit err"):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_keepalive_loop_all_branches(self):
        """Cover lines 320-324: keepalive loop with failure and exception branches."""
        from providers.skoda.adapter import SkodaProvider

        obj = SkodaProvider.__new__(SkodaProvider)
        obj._username = "u"
        obj._password = "p"
        obj._authenticated = True
        obj._login_error = None
        obj._session = MagicMock()
        obj._connection = MagicMock()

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
