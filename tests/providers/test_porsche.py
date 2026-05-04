"""Tests for the Porsche provider adapter.

Source: providers/porsche/adapter.py
"""

import asyncio
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.providers.conftest import (
    EXPECTED_STATUS_KEYS,
    assert_normalized_status,
    cleanup_modules,
    install_mock_module,
)
from uniclaw.errors import AuthError, VehicleApiError

VID = "TEST_VIN_123"


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestPorscheAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

    @pytest.fixture
    def provider(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider(username="user", password="pass")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "porsche"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        mock_conn_mod = MagicMock()
        mock_client_mod = MagicMock()
        mock_client = MagicMock()
        mock_client.getVehicles = AsyncMock(return_value=[{"vin": "VIN123"}])
        mock_client_mod.Client.return_value = mock_client
        mock_conn_mod.Connection.return_value = MagicMock()
        with patch.dict(
            "sys.modules",
            {
                "pyporscheconnectapi.connection": mock_conn_mod,
                "pyporscheconnectapi.client": mock_client_mod,
            },
        ):
            result = await provider.authenticate()
            assert result is True
            assert provider.authenticated is True

    def test_get_auth_status(self, provider):
        status = provider.get_auth_status()
        assert "authenticated" in status
        assert "otp_pending" in status

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False

    def test_properties(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        p._vehicles = []
        assert p.otp_pending is False
        assert p.otp_destination is None
        assert p.login_error is None

    def test_submit_otp(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._authenticated = True
        p._login_error = None
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._vehicles = []
        p.submit_otp("123")

    @pytest.mark.asyncio
    async def test_authenticate_general_error(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = None
        p._client = None
        p._authenticated = False
        p._login_error = None
        p._vehicles = []
        mock_conn_cls = MagicMock()
        mock_client_cls = MagicMock()
        mock_client_instance = AsyncMock()
        mock_client_instance.getVehicles = AsyncMock(side_effect=RuntimeError("auth fail"))
        mock_client_cls.return_value = mock_client_instance
        with (
            patch.dict(
                sys.modules,
                {
                    "pyporscheconnectapi": MagicMock(),
                    "pyporscheconnectapi.connection": MagicMock(Connection=mock_conn_cls),
                    "pyporscheconnectapi.client": MagicMock(Client=mock_client_cls),
                },
            ),
            pytest.raises(AuthError, match="Porsche authentication failed"),
        ):
            await p._do_authenticate()

    @pytest.mark.asyncio
    async def test_refresh_session_close_error(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        p._vehicles = []
        p._connection.close = AsyncMock(side_effect=RuntimeError("x"))
        p.authenticate = AsyncMock(return_value=True)
        result = await p.refresh_session()
        assert result is True

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        p._vehicles = []
        p._connection.close = AsyncMock()
        p.authenticate = AsyncMock(side_effect=RuntimeError("fail"))
        result = await p.refresh_session()
        assert result is False

    @pytest.mark.asyncio
    async def test_close(self, provider):
        mock_conn = MagicMock()
        mock_conn.close = AsyncMock()
        provider._connection = mock_conn
        await provider.close()
        mock_conn.close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_close_connection_error(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        p._vehicles = []
        p._connection.close = AsyncMock(side_effect=RuntimeError("x"))
        await p.close()
        assert p._authenticated is False

    @pytest.mark.asyncio
    async def test_keepalive_loop(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        p._vehicles = []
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

    @pytest.mark.asyncio
    async def test_start_keepalive(self):
        install_mock_module("pyporscheconnectapi.connection")
        install_mock_module("pyporscheconnectapi.client")
        from providers.porsche.adapter import PorscheProvider

        provider = PorscheProvider.__new__(PorscheProvider)
        provider._username = "u"
        provider._password = "p"
        provider._authenticated = True
        provider._login_error = None
        provider._connection = MagicMock()
        provider._client = MagicMock()
        provider._vehicles = []

        async def _fake_loop():
            pass

        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()
        cleanup_modules("pyporscheconnectapi", "providers.porsche")

    @pytest.mark.asyncio
    async def test_check_action_status(self):
        from providers.porsche.adapter import PorscheProvider

        provider = PorscheProvider.__new__(PorscheProvider)
        provider._username = "u"
        provider._password = "p"
        provider._authenticated = True
        provider._login_error = None
        provider._connection = MagicMock()
        provider._client = MagicMock()
        provider._vehicles = []
        result = await provider.check_action_status("PORVIN1")
        assert result is True


# ── Adapter: Vehicle Discovery ──────────────────────────────────


class TestPorscheAdapterVehicleDiscovery:
    """get_vehicles() parsing."""

    @pytest.fixture
    def provider(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider(username="user", password="pass")
        yield p

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client = MagicMock()
        provider._vehicles = [{"vin": "VIN123", "modelDescription": "Taycan", "modelYear": "2024"}]
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "porsche"

    @pytest.mark.asyncio
    async def test_get_vehicles_not_authenticated(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._authenticated = False
        p._login_error = None
        p._vehicles = []
        with pytest.raises(AuthError):
            await p.get_vehicles()


# ── Adapter: Commands ───────────────────────────────────────────


class TestPorscheAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge."""

    @pytest.fixture
    def provider(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider(username="user", password="pass")
        p._authenticated = True
        mock_client = MagicMock()
        mock_client.lock = AsyncMock()
        mock_client.unlock = AsyncMock()
        mock_client.climateOn = AsyncMock()
        mock_client.climateOff = AsyncMock()
        mock_client.directChargingOn = AsyncMock()
        mock_client.directChargingOff = AsyncMock()
        p._client = mock_client
        yield p

    @pytest.mark.asyncio
    async def test_lock(self, provider):
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_unlock(self, provider):
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_start_climate(self, provider):
        await provider.start_climate("VIN123")

    @pytest.mark.asyncio
    async def test_stop_climate(self, provider):
        await provider.stop_climate("VIN123")

    @pytest.mark.asyncio
    async def test_start_charge(self, provider):
        await provider.start_charge("VIN123")

    @pytest.mark.asyncio
    async def test_stop_charge(self, provider):
        await provider.stop_charge("VIN123")

    @pytest.mark.asyncio
    async def test_lock_not_authenticated(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._authenticated = False
        p._login_error = None
        p._vehicles = []
        with pytest.raises(AuthError):
            await p.lock(VID)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "method,client_method,match",
        [
            ("get_vehicle_status", "getStoredOverview", "Failed to get vehicle status"),
            ("refresh_vehicle_data", "getCurrentOverview", "Failed to refresh vehicle data"),
            ("lock", "lock", "Failed to lock vehicle"),
            ("unlock", "unlock", "Failed to unlock vehicle"),
            ("stop_climate", "climateOff", "Failed to stop climate"),
            ("start_charge", "directChargingOn", "Failed to start charging"),
            ("stop_charge", "directChargingOff", "Failed to stop charging"),
        ],
    )
    async def test_command_error_wrapping(self, method, client_method, match):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        p._vehicles = [{"vin": VID}]
        setattr(p._client, client_method, AsyncMock(side_effect=RuntimeError("x")))
        with pytest.raises(VehicleApiError, match=match):
            await getattr(p, method)(VID)

    @pytest.mark.asyncio
    async def test_start_climate_error(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        p._vehicles = [{"vin": VID}]
        p._client.climateOn = AsyncMock(side_effect=RuntimeError("x"))
        with pytest.raises(VehicleApiError, match="Failed to start climate"):
            await p.start_climate(VID, temp=72)

    @pytest.mark.asyncio
    async def test_set_charge_limits_error(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        p._vehicles = [{"vin": VID}]
        p._client.setChargingProfile = AsyncMock(side_effect=RuntimeError("x"))
        with pytest.raises(VehicleApiError, match="Failed to set charge limits"):
            await p.set_charge_limits(VID, ac=80, dc=90)


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestPorscheAdapterStatusParsing:
    """_parse_status() with full data, empty data, edge cases."""

    def test_parse_status_fully_populated(self):
        from providers.porsche.adapter import PorscheProvider

        overview = {
            "batteryLevel": {"value": 80},
            "chargingStatus": {
                "chargingState": "CHARGING",
                "plugState": "CONNECTED",
                "remainingChargingTime": 90,
                "chargingTargetSoc": 80,
                "dcChargingTargetSoc": 90,
            },
            "mileage": {"value": 25000},
            "parkingPosition": {"latitude": 48.1, "longitude": 11.5},
            "doors": {
                "frontLeft": 0,
                "frontRight": 0,
                "backLeft": 0,
                "backRight": 0,
                "trunk": 1,
                "hood": 0,
            },
            "climatiserOn": True,
            "climatiserTargetTemperature": 22,
            "defrostActive": True,
            "overallLockStatus": "LOCKED",
            "engineRunning": True,
            "remainingRanges": {
                "electricalRange": {"distance": {"value": 200}},
                "conventionalRange": {"distance": {"value": 300}},
            },
            "batteryPreconditioning": True,
            "battery12v": {"percent": 95},
            "tirePressure": {"warning": True},
            "fuelLevel": {"low": True},
            "lastUpdated": "2024-01-15T10:00:00Z",
        }
        status = PorscheProvider._parse_status(overview)
        assert set(status.keys()) >= EXPECTED_STATUS_KEYS
        assert status["battery_percent"] == 80
        assert status["is_charging"] is True

    def test_parse_status_minimal(self):
        from providers.porsche.adapter import PorscheProvider

        status = PorscheProvider._parse_status({})
        assert set(status.keys()) >= EXPECTED_STATUS_KEYS

    def test_parse_status_ev_only_range(self):
        from providers.porsche.adapter import PorscheProvider

        overview = {"remainingRanges": {"electricalRange": {"distance": {"value": 200}}}}
        status = PorscheProvider._parse_status(overview)
        assert status["ev_range_miles"] is not None
        assert status["fuel_range_miles"] is None
        assert status["total_range_miles"] == status["ev_range_miles"]

    def test_parse_status_fuel_only_range(self):
        from providers.porsche.adapter import PorscheProvider

        overview = {"remainingRanges": {"conventionalRange": {"distance": {"value": 500}}}}
        status = PorscheProvider._parse_status(overview)
        assert status["fuel_range_miles"] is not None
        assert status["ev_range_miles"] is None
        assert status["total_range_miles"] == status["fuel_range_miles"]

    def test_deep_get_helper(self):
        from providers.porsche.adapter import _deep_get

        assert _deep_get(None, "a.b") is None
        assert _deep_get({"a": {"b": 1}}, "a.b") == 1
        assert _deep_get({"a": 1}, "a.b.c", "default") == "default"
        assert _deep_get({"a": 1}, 123) is None
        assert _deep_get({"a": None}, "a", "default") == "default"

    @pytest.mark.asyncio
    async def test_get_vehicle_status_not_authenticated(self):
        from providers.porsche.adapter import PorscheProvider

        obj = PorscheProvider.__new__(PorscheProvider)
        obj._authenticated = False
        obj._client = None
        obj._login_error = None

        with pytest.raises(AuthError):
            await obj.get_vehicle_status(VID)

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self):
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider(username="user", password="pass")
        p._authenticated = True
        mock_client = MagicMock()
        mock_client.getStoredOverview = AsyncMock(
            return_value={
                "batteryLevel": {"value": 80},
                "chargingStatus": {},
                "mileage": {},
                "doors": {},
            }
        )
        p._client = mock_client
        status = await p.get_vehicle_status("VIN123")
        assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_error(self):
        from providers.porsche.adapter import PorscheProvider

        obj = PorscheProvider.__new__(PorscheProvider)
        obj._authenticated = True
        obj._login_error = None
        obj._client = AsyncMock()
        obj._client.getCurrentOverview = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Failed to refresh"):
            await obj.refresh_vehicle_data(VID)

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_success(self):
        install_mock_module("pyporscheconnectapi.connection")
        install_mock_module("pyporscheconnectapi.client")
        from providers.porsche.adapter import PorscheProvider

        provider = PorscheProvider.__new__(PorscheProvider)
        provider._username = "u"
        provider._password = "p"
        provider._authenticated = True
        provider._login_error = None
        provider._connection = MagicMock()
        provider._client = MagicMock()
        provider._vehicles = []
        provider._client.getCurrentOverview = AsyncMock(return_value={})
        await provider.refresh_vehicle_data("PORVIN1")
        cleanup_modules("pyporscheconnectapi", "providers.porsche")

    def test_porsche_status_keys(self):
        from providers.porsche.adapter import PorscheProvider

        result = PorscheProvider._parse_status({})
        assert EXPECTED_STATUS_KEYS.issubset(set(result.keys()))


# ── Adapter: Gap-Fill Tests ────────────────────────────────────


class TestPorscheAdapterGapFill:
    """Additional tests to cover remaining missed lines."""

    @pytest.mark.asyncio
    async def test_authenticate_import_error(self):
        """Cover lines 72-74: ImportError path."""
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = None
        p._client = None
        p._authenticated = False
        p._login_error = None
        p._vehicles = []

        with (
            patch.dict(
                sys.modules,
                {
                    "pyporscheconnectapi.connection": None,
                },
            ),
            pytest.raises(VehicleApiError, match="not installed"),
        ):
            await p.authenticate()

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_not_authenticated(self):
        """Cover line 152: auth guard."""
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._authenticated = False
        p._client = None
        p._login_error = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await p.refresh_vehicle_data(VID)

    @pytest.mark.asyncio
    async def test_unlock_not_authenticated(self):
        """Cover line 174: auth guard."""
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._authenticated = False
        p._client = None
        p._login_error = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await p.unlock(VID)

    @pytest.mark.asyncio
    async def test_start_climate_not_authenticated(self):
        """Cover line 197: auth guard."""
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._authenticated = False
        p._client = None
        p._login_error = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await p.start_climate(VID)

    @pytest.mark.asyncio
    async def test_stop_climate_not_authenticated(self):
        """Cover line 215: auth guard."""
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._authenticated = False
        p._client = None
        p._login_error = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await p.stop_climate(VID)

    @pytest.mark.asyncio
    async def test_start_charge_not_authenticated(self):
        """Cover line 226: auth guard."""
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._authenticated = False
        p._client = None
        p._login_error = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await p.start_charge(VID)

    @pytest.mark.asyncio
    async def test_stop_charge_not_authenticated(self):
        """Cover line 237: auth guard."""
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._authenticated = False
        p._client = None
        p._login_error = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await p.stop_charge(VID)

    @pytest.mark.asyncio
    async def test_set_charge_limits_not_authenticated(self):
        """Cover line 250: auth guard."""
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._authenticated = False
        p._client = None
        p._login_error = None

        with pytest.raises(AuthError, match="Not authenticated"):
            await p.set_charge_limits(VID, ac=80, dc=90)

    @pytest.mark.asyncio
    async def test_set_charge_limits_success(self):
        """Cover line 258: success log."""
        from providers.porsche.adapter import PorscheProvider

        p = PorscheProvider.__new__(PorscheProvider)
        p._username = "u"
        p._password = "p"
        p._connection = MagicMock()
        p._client = AsyncMock()
        p._authenticated = True
        p._login_error = None
        p._vehicles = []
        p._client.setChargingProfile = AsyncMock()
        await p.set_charge_limits(VID, ac=80, dc=90)
        p._client.setChargingProfile.assert_awaited_once()
