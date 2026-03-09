"""Tests for the Audi provider adapter.

Source: providers/audi/adapter.py
"""

import asyncio
import sys
from datetime import datetime, timezone
from types import SimpleNamespace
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
def setup_audi_mocks():
    install_mock_module("audiconnectpy")
    yield
    cleanup_modules("audiconnectpy", "providers.audi", "src.providers.audi")


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestAudiAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

    @pytest.fixture
    def provider(self):
        mock_audiconnect_mod = MagicMock()
        mock_api_instance = MagicMock()
        mock_api_instance.async_update = AsyncMock()
        mock_api_instance.vehicles = {}
        mock_audiconnect_mod.AudiConnect.return_value = mock_api_instance
        sys.modules.setdefault("audiconnectpy", mock_audiconnect_mod)

        from providers.audi.adapter import AudiProvider

        p = AudiProvider(username="user", password="pass", country="US")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "audi"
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

    def test_submit_otp_noop(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._authenticated = True
        obj._login_error = None
        obj.submit_otp("123")

    def test_ensure_api_import_error(self):
        from providers.audi.adapter import AudiProvider

        p = AudiProvider.__new__(AudiProvider)
        p._api = None
        p._username = "u"
        p._password = "p"
        p._country = "US"
        p._spin = ""
        with patch.dict(sys.modules, {"audiconnectpy": None}):
            with pytest.raises((VehicleApiError, ImportError, TypeError)):
                p._ensure_api()

    async def test_keepalive_loop(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        obj._api = MagicMock()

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
        from providers.audi.adapter import AudiProvider

        provider = AudiProvider.__new__(AudiProvider)
        provider._authenticated = True
        provider._login_error = None
        provider._api = MagicMock()

        async def _fake_loop():
            pass

        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()


# ── Adapter: Commands ───────────────────────────────────────────


class TestAudiAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge, set_charge_limits."""

    def _make_provider(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        obj._api = MagicMock()
        obj._api.vehicles = {VID: MagicMock()}
        obj._api.async_update = AsyncMock()
        return obj

    async def test_lock_async(self):
        obj = self._make_provider()
        v = obj._api.vehicles[VID]
        v.async_lock = AsyncMock()
        await obj.lock(VID)
        v.async_lock.assert_awaited_once()

    async def test_lock_sync_fallback(self):
        obj = self._make_provider()
        v = obj._api.vehicles[VID]
        del v.async_lock
        v.lock = MagicMock()
        with patch("asyncio.to_thread", new_callable=AsyncMock) as tt:
            await obj.lock(VID)
            tt.assert_awaited_once()

    async def test_lock_unsupported(self):
        obj = self._make_provider()
        v = MagicMock(spec=[])
        obj._api.vehicles[VID] = v
        with pytest.raises(VehicleApiError, match="lock not supported"):
            await obj.lock(VID)

    async def test_unlock_sync_fallback(self):
        obj = self._make_provider()
        v = obj._api.vehicles[VID]
        del v.async_unlock
        v.unlock = MagicMock()
        with patch("asyncio.to_thread", new_callable=AsyncMock):
            await obj.unlock(VID)

    async def test_unlock_with_sync_spec(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None

        mock_v = MagicMock(spec=["unlock"])
        mock_v.unlock = MagicMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.unlock(VID)

    async def test_unlock_unsupported(self):
        obj = self._make_provider()
        v = MagicMock(spec=[])
        obj._api.vehicles[VID] = v
        with pytest.raises(VehicleApiError, match="unlock not supported"):
            await obj.unlock(VID)

    async def test_start_climate_sync_fallback(self):
        obj = self._make_provider()
        v = obj._api.vehicles[VID]
        del v.async_climater_on
        v.climater_on = MagicMock()
        with patch("asyncio.to_thread", new_callable=AsyncMock):
            await obj.start_climate(VID, temp=72)

    async def test_start_climate_with_sync_spec(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None

        mock_v = MagicMock(spec=["climater_on"])
        mock_v.climater_on = MagicMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.start_climate(VID, temp=72)

    async def test_start_climate_unsupported(self):
        obj = self._make_provider()
        v = MagicMock(spec=[])
        obj._api.vehicles[VID] = v
        with pytest.raises(VehicleApiError, match="climate start not supported"):
            await obj.start_climate(VID, temp=72)

    async def test_stop_climate_sync_fallback(self):
        obj = self._make_provider()
        v = obj._api.vehicles[VID]
        del v.async_climater_off
        v.climater_off = MagicMock()
        with patch("asyncio.to_thread", new_callable=AsyncMock):
            await obj.stop_climate(VID)

    async def test_stop_climate_unsupported(self):
        obj = self._make_provider()
        v = MagicMock(spec=[])
        obj._api.vehicles[VID] = v
        with pytest.raises(VehicleApiError, match="climate stop not supported"):
            await obj.stop_climate(VID)

    async def test_stop_climate_no_support_spec(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None

        mock_v = MagicMock(spec=[])
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        with pytest.raises(VehicleApiError, match="not supported"):
            await obj.stop_climate(VID)

    async def test_start_charge_sync(self):
        obj = self._make_provider()
        v = obj._api.vehicles[VID]
        del v.async_charger_on
        v.charger_on = MagicMock()
        with patch("asyncio.to_thread", new_callable=AsyncMock):
            await obj.start_charge(VID)

    async def test_start_charge_sync_spec(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None

        mock_v = MagicMock(spec=["charger_on"])
        mock_v.charger_on = MagicMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.start_charge(VID)

    async def test_start_charge_unsupported(self):
        obj = self._make_provider()
        v = MagicMock(spec=[])
        obj._api.vehicles[VID] = v
        with pytest.raises(VehicleApiError, match="charge start not supported"):
            await obj.start_charge(VID)

    async def test_stop_charge_sync(self):
        obj = self._make_provider()
        v = obj._api.vehicles[VID]
        del v.async_charger_off
        v.charger_off = MagicMock()
        with patch("asyncio.to_thread", new_callable=AsyncMock):
            await obj.stop_charge(VID)

    async def test_stop_charge_sync_spec(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None

        mock_v = MagicMock(spec=["charger_off"])
        mock_v.charger_off = MagicMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.stop_charge(VID)

    async def test_stop_charge_unsupported(self):
        obj = self._make_provider()
        v = MagicMock(spec=[])
        obj._api.vehicles[VID] = v
        with pytest.raises(VehicleApiError, match="charge stop not supported"):
            await obj.stop_charge(VID)

    async def test_set_charge_limits_sync(self):
        obj = self._make_provider()
        v = obj._api.vehicles[VID]
        del v.async_set_charge_limit
        v.set_charge_limit = MagicMock()
        with patch("asyncio.to_thread", new_callable=AsyncMock):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_set_charge_limits_sync_spec(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None

        mock_v = MagicMock(spec=["set_charge_limit"])
        mock_v.set_charge_limit = MagicMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_set_charge_limits_unsupported(self):
        obj = self._make_provider()
        v = MagicMock(spec=[])
        obj._api.vehicles[VID] = v
        # Should return without error (just logs warning)
        await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_set_charge_limits_no_support(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None

        mock_v = MagicMock(spec=[])
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        # Should return without error (just logs warning)
        await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_set_charge_limits_passthrough_vehicleapierror(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_set_charge_limit = AsyncMock(
            side_effect=VehicleApiError("limit err")
        )
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        with pytest.raises(VehicleApiError, match="limit err"):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_refresh_vehicle_data_error(self):
        obj = self._make_provider()
        obj._api.async_update = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Audi failed to refresh"):
            await obj.refresh_vehicle_data(VID)

    async def test_check_action_status(self):
        obj = self._make_provider()
        result = await obj.check_action_status(VID)
        assert result is True


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestAudiAdapterStatusParsing:
    """_parse_status() correctness."""

    def test_parse_status_fully_populated(self):
        from providers.audi.adapter import AudiProvider

        vehicle = MagicMock()
        vehicle.state_of_charge = 70
        vehicle.charging_state = "charging"
        vehicle.plug_state = "connected"
        vehicle.remaining_charging_time = 120
        vehicle.electric_range = 200
        vehicle.fuel_range = 300
        vehicle.charge_limit = 80
        vehicle.doors_trunk_status = "locked"
        vehicle.door_front_left = False
        vehicle.door_front_right = True
        vehicle.door_rear_left = False
        vehicle.door_rear_right = False
        vehicle.trunk_open = False
        vehicle.hood_open = False
        vehicle.latitude = "48.1"
        vehicle.longitude = "11.5"
        vehicle.odometer = 50000
        vehicle.climatisation_state = "heating"
        vehicle.climatisation_target_temperature = "22"
        vehicle.engine_state = "running"
        vehicle.battery_level_12v = 95
        ts = MagicMock()
        ts.isoformat.return_value = "2024-01-15T10:00:00Z"
        vehicle.last_update_time = ts

        status = AudiProvider._parse_status(vehicle)
        assert_normalized_status(status)
        assert status["battery_percent"] == 70
        assert status["is_charging"] is True
        assert status["is_plugged_in"] is True
        assert status["doors_locked"] is True
        assert status["climate_on"] is True
        assert status["engine_on"] is True
        assert status["doors"]["front_right"] == 1
        assert status["ev_range_miles"] is not None
        assert status["fuel_range_miles"] is not None
        assert status["total_range_miles"] is not None

    def test_parse_status_minimal(self):
        from providers.audi.adapter import AudiProvider

        vehicle = MagicMock(spec=[])
        status = AudiProvider._parse_status(vehicle)
        assert_normalized_status(status)

    def test_parse_status_ev_only_range(self):
        from providers.audi.adapter import AudiProvider

        vehicle = MagicMock()
        vehicle.state_of_charge = 50
        vehicle.charging_state = None
        vehicle.plug_state = None
        vehicle.remaining_charging_time = None
        vehicle.electric_range = 100
        vehicle.fuel_range = None
        vehicle.charge_limit = None
        vehicle.doors_trunk_status = None
        vehicle.door_front_left = None
        vehicle.door_front_right = None
        vehicle.door_rear_left = None
        vehicle.door_rear_right = None
        vehicle.trunk_open = None
        vehicle.hood_open = None
        vehicle.latitude = None
        vehicle.longitude = None
        vehicle.odometer = None
        vehicle.climatisation_state = None
        vehicle.climatisation_target_temperature = None
        vehicle.engine_state = None
        vehicle.battery_level_12v = None
        vehicle.last_update_time = "2024-01-01"

        status = AudiProvider._parse_status(vehicle)
        assert status["total_range_miles"] == status["ev_range_miles"]
        assert status["last_synced"] == "2024-01-01"

    def test_parse_status_fuel_only_range(self):
        from providers.audi.adapter import AudiProvider

        vehicle = MagicMock()
        vehicle.state_of_charge = None
        vehicle.charging_state = None
        vehicle.plug_state = None
        vehicle.remaining_charging_time = None
        vehicle.electric_range = None
        vehicle.fuel_range = 200
        vehicle.charge_limit = None
        vehicle.doors_trunk_status = None
        vehicle.door_front_left = None
        vehicle.door_front_right = None
        vehicle.door_rear_left = None
        vehicle.door_rear_right = None
        vehicle.trunk_open = None
        vehicle.hood_open = None
        vehicle.latitude = None
        vehicle.longitude = None
        vehicle.odometer = None
        vehicle.climatisation_state = None
        vehicle.climatisation_target_temperature = None
        vehicle.engine_state = None
        vehicle.battery_level_12v = None
        vehicle.last_update_time = None

        status = AudiProvider._parse_status(vehicle)
        assert status["fuel_range_miles"] is not None
        assert status["total_range_miles"] == status["fuel_range_miles"]
        assert status["ev_range_miles"] is None

    def test_parse_status_full_deep(self):
        from providers.audi.adapter import AudiProvider

        v = MagicMock()
        v.state_of_charge = 80
        v.charging_state = "charging"
        v.plug_state = "connected"
        v.remaining_charging_time = "45"
        v.electric_range = 200
        v.fuel_range = 300
        v.charge_limit = 90
        v.doors_trunk_status = "locked"
        v.door_front_left = True
        v.door_front_right = False
        v.door_rear_left = False
        v.door_rear_right = False
        v.trunk_open = True
        v.hood_open = False
        v.latitude = "37.5"
        v.longitude = "-122.3"
        v.odometer = 50000
        v.climatisation_state = "heating"
        v.climatisation_target_temperature = 22
        v.engine_state = "running"
        v.battery_level_12v = 95
        v.last_update_time = datetime(2025, 1, 1, tzinfo=timezone.utc)

        result = AudiProvider._parse_status(v)
        assert result["is_charging"] is True
        assert result["climate_on"] is True
        assert result["engine_on"] is True
        assert result["doors"]["front_left"] == 1

    def test_parse_status_invalid_values(self):
        from providers.audi.adapter import AudiProvider

        v = MagicMock()
        v.state_of_charge = None
        v.charging_state = None
        v.plug_state = None
        v.remaining_charging_time = "bad"
        v.electric_range = "bad"
        v.fuel_range = "bad"
        v.charge_limit = None
        v.doors_trunk_status = None
        v.door_front_left = None
        v.door_front_right = None
        v.door_rear_left = None
        v.door_rear_right = None
        v.trunk_open = None
        v.hood_open = None
        v.latitude = "bad"
        v.longitude = "bad"
        v.odometer = "bad"
        v.climatisation_state = None
        v.climatisation_target_temperature = "bad"
        v.engine_state = None
        v.battery_level_12v = None
        v.last_update_time = "2025-01-01"

        result = AudiProvider._parse_status(v)
        assert result["charge_remaining_minutes"] is None
        assert result["ev_range_miles"] is None

    def test_safe_door_helper(self):
        from providers.audi.adapter import _safe_door

        v = MagicMock()
        v.test_attr = True
        assert _safe_door(v, "test_attr") == 1
        v.test_attr = False
        assert _safe_door(v, "test_attr") == 0
        v.test_attr = None
        assert _safe_door(v, "test_attr") == 0
        v.test_attr = "open"
        assert _safe_door(v, "test_attr") == 1
        v.test_attr = "closed"
        assert _safe_door(v, "test_attr") == 0
        v.test_attr = 1
        assert _safe_door(v, "test_attr") == 1
        v.test_attr = 0
        assert _safe_door(v, "test_attr") == 0

    def test_safe_attr_helper(self):
        from providers.audi.adapter import _safe_attr

        v = SimpleNamespace(test=42, none_attr=None)
        assert _safe_attr(v, "test") == 42
        assert _safe_attr(v, "nonexistent", "default") == "default"
        assert _safe_attr(v, "none_attr", "fallback") == "fallback"

    async def test_safe_attr_exception(self):
        from providers.audi.adapter import _safe_attr

        class BadObj:
            @property
            def failing(self):
                raise RuntimeError("boom")

        obj = BadObj()
        result = _safe_attr(obj, "failing", "fallback")
        assert result == "fallback"


# ── Adapter: Error Handling ─────────────────────────────────────


class TestAudiAdapterErrorHandling:
    """VehicleApiError passthrough, exception wrapping."""

    async def test_get_vehicle_status_generic_error(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        obj._api = MagicMock()
        obj._api.vehicles = {VID: MagicMock()}

        with patch.object(AudiProvider, '_parse_status', side_effect=TypeError("bad")):
            with pytest.raises(VehicleApiError, match="Audi failed to get vehicle status"):
                await obj.get_vehicle_status(VID)

    async def test_get_vehicle_status_passthrough(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        obj._api = MagicMock()
        obj._api.vehicles = {}

        with pytest.raises(VehicleApiError, match="not found"):
            await obj.get_vehicle_status("UNKNOWN")


# ── Adapter: Full Auth/Discovery/Command Coverage ─────────────


class TestAudiAdapterFullCommands:
    """Cover authenticate, ensure_api, get_vehicles, refresh_session, invalidate, close."""

    async def test_authenticate_success(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._api = None
        obj._authenticated = False
        obj._login_error = None

        mock_mod = MagicMock()
        mock_api = MagicMock()
        mock_api.async_update = AsyncMock()
        mock_api.vehicles = {}
        mock_mod.AudiConnect.return_value = mock_api
        with patch.dict(sys.modules, {"audiconnectpy": mock_mod}):
            result = await obj.authenticate()
            assert result is True

    async def test_authenticate_error(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._api = None
        obj._authenticated = False
        obj._login_error = None

        mock_mod = MagicMock()
        mock_api = MagicMock()
        mock_api.async_update = AsyncMock(side_effect=RuntimeError("bad"))
        mock_mod.AudiConnect.return_value = mock_api
        with patch.dict(sys.modules, {"audiconnectpy": mock_mod}):
            with pytest.raises(AuthError, match="Audi authentication failed"):
                await obj._do_authenticate()

    async def test_refresh_session_success(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = False
        obj._login_error = None
        mock_api = MagicMock()
        mock_api.async_update = AsyncMock()
        obj._api = mock_api

        result = await obj.refresh_session()
        assert result is True
        assert obj._authenticated is True

    async def test_refresh_session_failure(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_api = MagicMock()
        mock_api.async_update = AsyncMock(side_effect=RuntimeError("fail"))
        obj._api = mock_api

        result = await obj.refresh_session()
        assert result is False

    def test_invalidate(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._authenticated = True
        obj._login_error = "old"
        obj._api = MagicMock()
        obj.invalidate()
        assert obj._authenticated is False
        assert obj._api is None

    async def test_close(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._authenticated = True
        obj._login_error = None
        await obj.close()

    async def test_get_vehicles_success(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_api = MagicMock()
        mock_v = MagicMock()
        mock_v.title = "My Audi"
        mock_v.model = "Q4"
        mock_v.model_year = "2024"
        mock_api.vehicles = {"VIN1": mock_v}
        mock_api.async_update = AsyncMock()
        obj._api = mock_api

        vehicles = await obj.get_vehicles()
        assert len(vehicles) == 1

    async def test_get_vehicles_empty_triggers_update(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_api = MagicMock()
        mock_api.vehicles = {}
        mock_api.async_update = AsyncMock()
        obj._api = mock_api

        vehicles = await obj.get_vehicles()
        assert vehicles == []
        mock_api.async_update.assert_awaited()

    async def test_get_vehicles_error(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_api = MagicMock()
        mock_api.vehicles = {}
        mock_api.async_update = AsyncMock(side_effect=RuntimeError("fail"))
        obj._api = mock_api

        with pytest.raises(VehicleApiError, match="Audi failed to fetch"):
            await obj.get_vehicles()

    async def test_find_vehicle_not_found(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_api = MagicMock()
        mock_api.vehicles = {}
        obj._api = mock_api

        with pytest.raises(VehicleApiError, match="not found"):
            obj._find_vehicle("UNKNOWN")

    async def test_refresh_vehicle_data_success(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_api = MagicMock()
        mock_api.async_update = AsyncMock()
        obj._api = mock_api

        await obj.refresh_vehicle_data(VID)

    async def test_lock_generic_error(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_lock = AsyncMock(side_effect=RuntimeError("fail"))
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        with pytest.raises(VehicleApiError, match="lock failed"):
            await obj.lock(VID)

    async def test_unlock_async(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_unlock = AsyncMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.unlock(VID)

    async def test_unlock_generic_error(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_unlock = AsyncMock(side_effect=RuntimeError("fail"))
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        with pytest.raises(VehicleApiError, match="unlock failed"):
            await obj.unlock(VID)

    async def test_start_climate_async(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_climater_on = AsyncMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.start_climate(VID, temp=72)

    async def test_start_climate_generic_error(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_climater_on = AsyncMock(side_effect=RuntimeError("fail"))
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        with pytest.raises(VehicleApiError, match="start climate failed"):
            await obj.start_climate(VID, temp=72)

    async def test_stop_climate_async(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_climater_off = AsyncMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.stop_climate(VID)

    async def test_stop_climate_sync_fallback(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock(spec=["climater_off"])
        mock_v.climater_off = MagicMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.stop_climate(VID)

    async def test_stop_climate_generic_error(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_climater_off = AsyncMock(side_effect=RuntimeError("fail"))
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        with pytest.raises(VehicleApiError, match="stop climate failed"):
            await obj.stop_climate(VID)

    async def test_start_charge_async(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_charger_on = AsyncMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.start_charge(VID)

    async def test_start_charge_generic_error(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_charger_on = AsyncMock(side_effect=RuntimeError("fail"))
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        with pytest.raises(VehicleApiError, match="start charge failed"):
            await obj.start_charge(VID)

    async def test_stop_charge_async(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_charger_off = AsyncMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.stop_charge(VID)

    async def test_stop_charge_generic_error(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_charger_off = AsyncMock(side_effect=RuntimeError("fail"))
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        with pytest.raises(VehicleApiError, match="stop charge failed"):
            await obj.stop_charge(VID)

    async def test_set_charge_limits_async(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_set_charge_limit = AsyncMock()
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_set_charge_limits_generic_error(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._authenticated = True
        obj._login_error = None
        mock_v = MagicMock()
        mock_v.async_set_charge_limit = AsyncMock(side_effect=RuntimeError("fail"))
        obj._api = MagicMock()
        obj._api.vehicles = {VID: mock_v}

        with pytest.raises(VehicleApiError, match="set charge limits failed"):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_ensure_api_creates_api(self):
        from providers.audi.adapter import AudiProvider

        obj = AudiProvider.__new__(AudiProvider)
        obj._username = "u"
        obj._password = "p"
        obj._country = "US"
        obj._spin = ""
        obj._api = None
        obj._authenticated = False
        obj._login_error = None

        mock_mod = MagicMock()
        mock_api = MagicMock()
        mock_mod.AudiConnect.return_value = mock_api
        with patch.dict(sys.modules, {"audiconnectpy": mock_mod}):
            result = obj._ensure_api()
            assert result is mock_api
