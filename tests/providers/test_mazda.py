"""Tests for the Mazda provider adapter.

Source: providers/mazda/adapter.py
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
def setup_mazda_mocks():
    install_mock_module("pymazda")
    yield
    cleanup_modules("pymazda", "providers.mazda", "src.providers.mazda")


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestMazdaAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

    @pytest.fixture
    def provider(self):
        mock_pymazda = MagicMock()
        mock_client_instance = MagicMock()
        mock_pymazda.Client.return_value = mock_client_instance
        sys.modules.setdefault("pymazda", mock_pymazda)

        from providers.mazda.adapter import MazdaProvider

        p = MazdaProvider(email="user@example.com", password="pass")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "mazda"
        assert isinstance(provider, VehicleProvider)

    def test_initial_state(self, provider):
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
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = True
        obj._login_error = None
        obj.submit_otp("123456")

    async def test_authenticate_import_error(self):
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._email = "u"
        obj._password = "p"
        obj._region = "MNAO"
        obj._client = None
        obj._authenticated = False
        obj._login_error = None
        obj._vehicles = []

        with patch.dict(sys.modules, {"pymazda": None}):
            with pytest.raises(VehicleApiError, match="not installed"):
                await obj.authenticate()

    async def test_authenticate_general_error(self):
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._email = "u"
        obj._password = "p"
        obj._region = "MNAO"
        obj._client = None
        obj._authenticated = False
        obj._login_error = None
        obj._vehicles = []

        mock_pymazda = MagicMock()
        mock_client = AsyncMock()
        mock_client.get_vehicles = AsyncMock(side_effect=RuntimeError("bad creds"))
        mock_pymazda.Client.return_value = mock_client

        with patch.dict(sys.modules, {"pymazda": mock_pymazda}):
            with pytest.raises(AuthError, match="Mazda authentication failed"):
                await obj._do_authenticate()

    async def test_refresh_session(self):
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._email = "u"
        obj._password = "p"
        obj._region = "MNAO"
        obj._authenticated = True
        obj._login_error = None
        obj._vehicles = []
        obj._client = AsyncMock()
        obj._client.close = AsyncMock()

        mock_pymazda = MagicMock()
        new_client = AsyncMock()
        new_client.get_vehicles = AsyncMock(return_value=[])
        mock_pymazda.Client.return_value = new_client
        with patch.dict(sys.modules, {"pymazda": mock_pymazda}):
            result = await obj.refresh_session()
            assert result is True

    async def test_refresh_session_close_exception(self):
        from providers.mazda.adapter import MazdaProvider

        provider = MazdaProvider.__new__(MazdaProvider)
        provider._email = "u"
        provider._password = "p"
        provider._region = "MNAO"
        provider._authenticated = True
        provider._login_error = None
        provider._vehicles = [{"id": "123"}]
        provider._client = AsyncMock()
        provider._client.close = AsyncMock(side_effect=RuntimeError("close err"))

        with patch.object(type(provider), 'authenticate', new_callable=AsyncMock, side_effect=RuntimeError("auth fail")):
            result = await provider.refresh_session()
            assert result is False

    async def test_close(self):
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._client = AsyncMock()
        obj._client.close = AsyncMock()

        await obj.close()
        assert obj._authenticated is False
        assert obj._client is None

    async def test_close_with_error(self):
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._client = AsyncMock()
        obj._client.close = AsyncMock(side_effect=RuntimeError("fail"))

        await obj.close()
        assert obj._authenticated is False

    async def test_keepalive_loop(self):
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = True
        obj._login_error = None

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
        from providers.mazda.adapter import MazdaProvider

        provider = MazdaProvider.__new__(MazdaProvider)
        provider._authenticated = True
        provider._login_error = None
        provider._client = AsyncMock()

        async def _fake_loop():
            pass

        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()


# ── Adapter: Commands ───────────────────────────────────────────


class TestMazdaAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge, set_charge_limits."""

    def _make_provider(self):
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._email = "u"
        obj._password = "p"
        obj._region = "MNAO"
        obj._authenticated = True
        obj._login_error = None
        obj._vehicles = [{"id": "123"}]
        obj._client = AsyncMock()
        return obj

    async def test_lock_success(self):
        obj = self._make_provider()
        obj._client.lock_doors = AsyncMock()
        await obj.lock("123")

    async def test_lock_error(self):
        obj = self._make_provider()
        obj._client.lock_doors = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to lock"):
            await obj.lock("123")

    async def test_unlock_success(self):
        obj = self._make_provider()
        obj._client.unlock_doors = AsyncMock()
        await obj.unlock("123")

    async def test_unlock_error(self):
        obj = self._make_provider()
        obj._client.unlock_doors = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to unlock"):
            await obj.unlock("123")

    async def test_start_climate_success(self):
        obj = self._make_provider()
        obj._client.start_engine = AsyncMock()
        await obj.start_climate("123", temp=72)

    async def test_start_climate_error(self):
        obj = self._make_provider()
        obj._client.start_engine = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to start climate"):
            await obj.start_climate("123")

    async def test_stop_climate_success(self):
        obj = self._make_provider()
        obj._client.stop_engine = AsyncMock()
        await obj.stop_climate("123")

    async def test_stop_climate_error(self):
        obj = self._make_provider()
        obj._client.stop_engine = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to stop climate"):
            await obj.stop_climate("123")

    async def test_start_charge_success(self):
        obj = self._make_provider()
        obj._client.start_charging = AsyncMock()
        await obj.start_charge("123")

    async def test_start_charge_error(self):
        obj = self._make_provider()
        obj._client.start_charging = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to start charging"):
            await obj.start_charge("123")

    async def test_stop_charge_success(self):
        obj = self._make_provider()
        obj._client.stop_charging = AsyncMock()
        await obj.stop_charge("123")

    async def test_stop_charge_error(self):
        obj = self._make_provider()
        obj._client.stop_charging = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to stop charging"):
            await obj.stop_charge("123")

    async def test_set_charge_limits_noop(self):
        obj = self._make_provider()
        await obj.set_charge_limits("123", ac=80, dc=90)

    async def test_refresh_vehicle_data_success(self):
        obj = self._make_provider()
        obj._client.get_vehicle_status = AsyncMock(return_value={})
        await obj.refresh_vehicle_data("123")

    async def test_refresh_vehicle_data_error(self):
        obj = self._make_provider()
        obj._client.get_vehicle_status = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to refresh"):
            await obj.refresh_vehicle_data("123")

    async def test_check_action_status(self):
        obj = self._make_provider()
        result = await obj.check_action_status("123")
        assert result is True


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestMazdaAdapterStatusParsing:
    """_parse_status() correctness."""

    def test_parse_status_fully_populated(self):
        from providers.mazda.adapter import MazdaProvider

        status_data = {
            "alertInfo": {
                "TirePressureWarning": {"Warning": True},
                "FuelWarning": True,
            },
            "remoteInfo": {
                "PositionInfo": {"Position": {"Latitude": 34.0, "Longitude": -118.0}},
                "ResidualFuel": {"RemainFuelLit": 30, "RemainFuelRange": 400},
                "Door": {
                    "DrLockSts": False,
                    "DrFrontLeft": True,
                    "DrFrontRight": False,
                    "DrRearLeft": False,
                    "DrRearRight": False,
                    "Trunk": False,
                    "Hood": False,
                },
                "Running": {"EngineStatus": True},
                "OdoDisp": 50000,
                "HVACInfo": {"InCarTemp": "72", "FrontDefroster": True},
                "BatteryInfo": {"SOC": 95},
                "OccurrenceDate": "2024-01-15",
            },
        }
        ev_status = {
            "chargeInfo": {
                "batteryLevelPercentage": 80,
                "charging": True,
                "pluggedIn": True,
                "basicChargeTimeMinutes": 90,
                "drivingRangeKm": 200,
                "chargeRateAcLimit": 32,
                "chargeRateDcLimit": 50,
            },
            "hvacInfo": {"interiorTemperatureCelsius": 22},
        }

        result = MazdaProvider._parse_status(status_data, ev_status)
        assert_normalized_status(result)
        assert result["battery_percent"] == 80
        assert result["is_charging"] is True
        assert result["doors"]["front_left"] == 1
        assert result["doors_locked"] is True
        assert result["engine_on"] is True
        assert result["tire_pressure_warning"] is True
        assert result["low_fuel_light"] is True

    def test_parse_status_no_ev(self):
        from providers.mazda.adapter import MazdaProvider

        status_data = {
            "alertInfo": {},
            "remoteInfo": {
                "ResidualFuel": {"RemainFuelRange": 400},
            },
        }
        result = MazdaProvider._parse_status(status_data, None)
        assert_normalized_status(result)
        assert result["battery_percent"] is None
        assert result["fuel_range_miles"] is not None
        assert result["total_range_miles"] == result["fuel_range_miles"]

    def test_parse_status_empty(self):
        from providers.mazda.adapter import MazdaProvider

        result = MazdaProvider._parse_status({}, None)
        assert_normalized_status(result)

    def test_parse_status_ev_and_fuel_range(self):
        from providers.mazda.adapter import MazdaProvider

        status_data = {
            "remoteInfo": {
                "ResidualFuel": {"RemainFuelRange": 400},
            },
        }
        ev_status = {
            "chargeInfo": {
                "drivingRangeKm": 200,
            },
        }
        result = MazdaProvider._parse_status(status_data, ev_status)
        assert result["ev_range_miles"] is not None
        assert result["fuel_range_miles"] is not None
        assert result["total_range_miles"] is not None
        assert result["total_range_miles"] == result["ev_range_miles"] + result["fuel_range_miles"]

    def test_deep_get_helper(self):
        from providers.mazda.adapter import _deep_get

        assert _deep_get(None, "a") is None
        assert _deep_get({"a": 1}, 123) is None
        assert _deep_get({"a": {"b": 2}}, "a.b") == 2
        assert _deep_get({"a": 1}, "a.b", "def") == "def"

    def test_bool_to_int_helper(self):
        from providers.mazda.adapter import _bool_to_int

        assert _bool_to_int(None) == 0
        assert _bool_to_int(True) == 1
        assert _bool_to_int(False) == 0


# ── Adapter: Error Handling ─────────────────────────────────────


class TestMazdaAdapterErrorHandling:
    """VehicleApiError passthrough, exception wrapping."""

    async def test_get_vehicle_status_full_flow(self):
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._email = "u"
        obj._password = "p"
        obj._region = "MNAO"
        obj._authenticated = True
        obj._login_error = None
        obj._vehicles = [{"id": "123"}]
        obj._client = AsyncMock()
        obj._client.get_vehicle_status = AsyncMock(return_value={"remoteInfo": {}})
        obj._client.get_ev_vehicle_status = AsyncMock(return_value={"chargeInfo": {}})

        result = await obj.get_vehicle_status("123")
        assert_normalized_status(result)

    async def test_get_vehicle_status_ev_fails(self):
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._email = "u"
        obj._password = "p"
        obj._region = "MNAO"
        obj._authenticated = True
        obj._login_error = None
        obj._vehicles = [{"id": "123"}]
        obj._client = AsyncMock()
        obj._client.get_vehicle_status = AsyncMock(return_value={})
        obj._client.get_ev_vehicle_status = AsyncMock(side_effect=RuntimeError("Not EV"))

        result = await obj.get_vehicle_status("123")
        assert_normalized_status(result)

    async def test_get_vehicle_status_not_authenticated(self):
        from providers.mazda.adapter import MazdaProvider

        provider = MazdaProvider.__new__(MazdaProvider)
        provider._email = "u"
        provider._password = "p"
        provider._region = "MNAO"
        provider._authenticated = False
        provider._login_error = None
        provider._vehicles = [{"id": "123"}]
        provider._client = AsyncMock()

        with pytest.raises(AuthError):
            await provider.get_vehicle_status("123")

    async def test_get_vehicle_status_generic_error(self):
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._client = AsyncMock()
        obj._client.get_vehicle_status = AsyncMock(side_effect=RuntimeError("fail"))

        with pytest.raises(VehicleApiError, match="Failed to get vehicle status"):
            await obj.get_vehicle_status("123")


# ── Adapter: Gap-Fill Tests ────────────────────────────────────


class TestMazdaAdapterGapFill:
    """Additional tests to cover remaining missed lines."""

    async def test_get_vehicles_success(self):
        """Cover lines 118-139: get_vehicles parsing."""
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._email = "u"
        obj._password = "p"
        obj._region = "MNAO"
        obj._authenticated = True
        obj._login_error = None
        obj._vehicles = [
            {
                "id": "123",
                "vin": "MAZDAVIN1",
                "nickname": "My Mazda",
                "carlineName": "CX-5",
                "modelYear": "2024",
                "modelCode": "CX5",
            },
            {
                "id": "456",
                "vin": "MAZDAVIN2",
                "carlineName": "",
                "modelYear": "2023",
                "modelCode": "M3",
            },
        ]
        obj._client = AsyncMock()

        vehicles = await obj.get_vehicles()
        assert len(vehicles) == 2
        assert vehicles[0].id == "123"
        assert vehicles[0].name == "My Mazda"
        assert vehicles[1].name == "Mazda M3"

    async def test_get_vehicles_not_authenticated(self):
        """Cover line 118-119: auth guard."""
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._client = None
        obj._vehicles = []

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.get_vehicles()

    async def test_get_vehicle_status_passthrough(self):
        """Cover line 162: VehicleApiError passthrough."""
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._client = AsyncMock()
        obj._client.get_vehicle_status = AsyncMock(
            side_effect=VehicleApiError("status err")
        )

        with pytest.raises(VehicleApiError, match="status err"):
            await obj.get_vehicle_status("123")

    async def test_refresh_vehicle_data_not_authenticated(self):
        """Cover line 171: auth guard."""
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._client = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.refresh_vehicle_data("123")

    async def test_lock_not_authenticated(self):
        """Cover line 185: auth guard."""
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._client = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.lock("123")

    async def test_unlock_not_authenticated(self):
        """Cover line 196: auth guard."""
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._client = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.unlock("123")

    async def test_start_climate_not_authenticated(self):
        """Cover line 219: auth guard."""
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._client = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.start_climate("123")

    async def test_stop_climate_not_authenticated(self):
        """Cover line 235: auth guard."""
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._client = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.stop_climate("123")

    async def test_start_charge_not_authenticated(self):
        """Cover line 246: auth guard."""
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._client = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.start_charge("123")

    async def test_stop_charge_not_authenticated(self):
        """Cover line 257: auth guard."""
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._client = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.stop_charge("123")

    async def test_set_charge_limits_not_authenticated(self):
        """Cover line 270: auth guard."""
        from providers.mazda.adapter import MazdaProvider

        obj = MazdaProvider.__new__(MazdaProvider)
        obj._authenticated = False
        obj._login_error = None
        obj._client = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await obj.set_charge_limits("123", ac=80, dc=90)

    def test_parse_status_ev_only_range(self):
        """Cover line 369: ev_range_miles only total."""
        from providers.mazda.adapter import MazdaProvider

        status_data = {"remoteInfo": {}}
        ev_status = {
            "chargeInfo": {
                "drivingRangeKm": 200,
            },
        }
        result = MazdaProvider._parse_status(status_data, ev_status)
        assert result["ev_range_miles"] is not None
        assert result["fuel_range_miles"] is None
        assert result["total_range_miles"] == result["ev_range_miles"]
