"""Tests for the Renault provider adapter.

Source: providers/renault/adapter.py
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
def setup_renault_mocks():
    import aiohttp as _real_aiohttp
    install_mock_module("aiohttp")
    install_mock_module("renault_api.renault_client")
    yield
    cleanup_modules("renault_api", "aiohttp", "providers.renault", "src.providers.renault")
    # Restore real aiohttp so subsequent tests can use it
    sys.modules["aiohttp"] = _real_aiohttp


# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestRenaultAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close, keepalive."""

    @pytest.fixture
    def provider(self):
        from providers.renault.adapter import RenaultProvider

        p = RenaultProvider(username="user", password="pass", locale="en_US")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "renault"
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

    def test_submit_otp_noop(self):
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        obj._authenticated = True
        obj._login_error = None
        obj.submit_otp("123")

    async def test_authenticate_with_account_id(self):
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = "acc123"
        provider._authenticated = False
        provider._login_error = None
        provider._vehicles_cache = []

        mock_client = AsyncMock()
        mock_account = AsyncMock()
        mock_vehicles_resp = MagicMock()
        mock_vehicles_resp.vehicleLinks = []
        mock_account.get_vehicles = AsyncMock(return_value=mock_vehicles_resp)
        mock_client.get_api_account = AsyncMock(return_value=mock_account)
        mock_client.session = MagicMock()
        mock_client.session.login = AsyncMock()
        provider._client = mock_client

        result = await provider.authenticate()
        assert result is True
        assert provider._authenticated is True

    async def test_authenticate_no_accounts(self):
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = None
        provider._authenticated = False
        provider._login_error = None
        provider._vehicles_cache = []

        mock_client = AsyncMock()
        mock_person = MagicMock()
        mock_person.accounts = []
        mock_client.get_person = AsyncMock(return_value=mock_person)
        mock_client.session = MagicMock()
        mock_client.session.login = AsyncMock()
        provider._client = mock_client

        with pytest.raises(AuthError, match="No Renault accounts"):
            await provider._do_authenticate()

    async def test_authenticate_generic_exception(self):
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = "acc1"
        provider._authenticated = False
        provider._login_error = None
        provider._vehicles_cache = []

        mock_client = AsyncMock()
        mock_client.session = MagicMock()
        mock_client.session.login = AsyncMock(side_effect=RuntimeError("network"))
        provider._client = mock_client

        with pytest.raises(AuthError, match="Renault authentication failed"):
            await provider._do_authenticate()

    async def test_ensure_client(self):
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        obj._username = "u"
        obj._password = "p"
        obj._locale = "en_US"
        obj._account_id = None
        obj._client = None
        obj._account = None
        obj._vehicles_cache = []
        obj._authenticated = False
        obj._login_error = None

        mock_aiohttp = MagicMock()
        mock_renault_client = MagicMock()
        with patch.dict(sys.modules, {
            "aiohttp": mock_aiohttp,
            "renault_api": MagicMock(),
            "renault_api.renault_client": mock_renault_client,
        }):
            client = await obj._ensure_client()
            assert client is not None
            client2 = await obj._ensure_client()
            assert client2 is client

    async def test_close_with_websession(self):
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        ws = MagicMock()
        ws.closed = False
        ws.close = AsyncMock()
        obj._client = MagicMock()
        obj._client.websession = ws

        await obj.close()
        ws.close.assert_awaited_once()

    async def test_keepalive_loop(self):
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        obj._username = "u"
        obj._password = "p"
        obj._locale = "en_US"
        obj._account_id = "acc1"
        obj._client = MagicMock()
        obj._account = AsyncMock()
        obj._vehicles_cache = [MagicMock()]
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
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._authenticated = True
        provider._login_error = None

        async def _fake_loop():
            pass

        provider._keepalive_loop = _fake_loop
        await provider.start_keepalive()


# ── Adapter: Vehicle Discovery ──────────────────────────────────


class TestRenaultAdapterVehicleDiscovery:
    """get_vehicles() parsing."""

    async def test_get_vehicles_not_authenticated(self):
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        obj._account = None

        with pytest.raises(VehicleApiError, match="not authenticated"):
            await obj.get_vehicles()

    async def test_get_vehicles_success(self):
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        obj._authenticated = True
        obj._login_error = None

        mock_account = MagicMock()
        mock_vehicle_link = MagicMock()
        mock_vehicle_link.vin = "VIN123"
        mock_vehicle_link.vehicleDetails = MagicMock()
        mock_vehicle_link.vehicleDetails.model = MagicMock()
        mock_vehicle_link.vehicleDetails.model.label = "Zoe"
        mock_vehicles_resp = MagicMock()
        mock_vehicles_resp.vehicleLinks = [mock_vehicle_link]
        mock_account.get_vehicles = AsyncMock(return_value=mock_vehicles_resp)
        obj._account = mock_account

        vehicles = await obj.get_vehicles()
        assert len(vehicles) >= 1
        assert vehicles[0].provider_type == "renault"

    async def test_get_vehicles_with_details(self):
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        obj._authenticated = True
        obj._login_error = None

        mock_account = MagicMock()
        mock_link = MagicMock()
        mock_link.vin = "VIN123"
        details = MagicMock()
        details.model = {"label": "Zoe"}
        details.registrationDate = "2024-01-01"
        details.brand = {"label": "Renault"}
        mock_link.vehicleDetails = details

        vehicles_resp = MagicMock()
        vehicles_resp.vehicleLinks = [mock_link]
        mock_account.get_vehicles = AsyncMock(return_value=vehicles_resp)
        obj._account = mock_account

        vehicles = await obj.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].model == "Zoe"

    async def test_get_vehicles_model_str(self):
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = "acc1"
        provider._authenticated = True
        provider._login_error = None
        provider._vehicles_cache = []

        mock_vehicle_resp = MagicMock()
        mock_link = MagicMock()
        mock_link.vin = "RENVIN1"
        details = MagicMock()
        details.model = "Zoe"  # plain string
        details.registrationDate = "2024-01-15"
        details.brand = MagicMock()
        details.brand.label = "Renault"
        mock_link.vehicleDetails = details
        mock_vehicle_resp.vehicleLinks = [mock_link]
        provider._account = MagicMock()
        provider._account.get_vehicles = AsyncMock(return_value=mock_vehicle_resp)

        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1

    async def test_get_vehicles_brand_str(self):
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = "acc1"
        provider._authenticated = True
        provider._login_error = None
        provider._vehicles_cache = []

        mock_vehicle_resp = MagicMock()
        mock_link = MagicMock()
        mock_link.vin = "RENVIN2"
        details = MagicMock(spec=[])
        details.model = {"label": "Clio"}
        details.registrationDate = "2023"
        details.brand = "Renault"
        mock_link.vehicleDetails = details
        mock_vehicle_resp.vehicleLinks = [mock_link]
        provider._account = MagicMock()
        provider._account.get_vehicles = AsyncMock(return_value=mock_vehicle_resp)

        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1

    async def test_get_vehicles_exception_wrapping(self):
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = "acc1"
        provider._authenticated = True
        provider._login_error = None
        provider._vehicles_cache = []
        provider._account = MagicMock()
        provider._account.get_vehicles = AsyncMock(side_effect=RuntimeError("fetch fail"))

        with pytest.raises(VehicleApiError, match="Renault failed to fetch"):
            await provider.get_vehicles()


# ── Adapter: Commands ───────────────────────────────────────────


class TestRenaultAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start/stop_charge, set_charge_limits."""

    def _make_provider(self):
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        obj._username = "u"
        obj._password = "p"
        obj._locale = "en_US"
        obj._account_id = "acc1"
        obj._client = MagicMock()
        obj._account = AsyncMock()
        obj._vehicles_cache = [MagicMock()]
        obj._authenticated = True
        obj._login_error = None
        return obj

    async def test_lock_error(self):
        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_lock_status = AsyncMock(side_effect=RuntimeError("x"))
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        with pytest.raises(VehicleApiError, match="Renault lock failed"):
            await obj.lock(VID)

    async def test_unlock_error(self):
        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_lock_status = AsyncMock(side_effect=RuntimeError("x"))
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        with pytest.raises(VehicleApiError, match="Renault unlock failed"):
            await obj.unlock(VID)

    async def test_start_climate_error(self):
        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_ac_start = AsyncMock(side_effect=RuntimeError("x"))
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        with pytest.raises(VehicleApiError, match="Renault start climate failed"):
            await obj.start_climate(VID, temp=72)

    async def test_stop_climate_error(self):
        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_ac_stop = AsyncMock(side_effect=RuntimeError("x"))
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        with pytest.raises(VehicleApiError, match="Renault stop climate failed"):
            await obj.stop_climate(VID)

    async def test_start_charge_error(self):
        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_charge_start = AsyncMock(side_effect=RuntimeError("x"))
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        with pytest.raises(VehicleApiError, match="Renault start charge failed"):
            await obj.start_charge(VID)

    async def test_stop_charge_error(self):
        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_charge_stop = AsyncMock(side_effect=RuntimeError("x"))
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        with pytest.raises(VehicleApiError, match="Renault stop charge failed"):
            await obj.stop_charge(VID)

    async def test_set_charge_limits_error(self):
        obj = self._make_provider()
        obj._account.get_api_vehicle = AsyncMock(side_effect=RuntimeError("fail"))
        with pytest.raises(VehicleApiError, match="Renault set charge limits failed"):
            await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_refresh_vehicle_data(self):
        obj = self._make_provider()
        await obj.refresh_vehicle_data(VID)

    async def test_get_vehicle_api_not_authenticated(self):
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._authenticated = True
        provider._login_error = None
        provider._account = None
        with pytest.raises(VehicleApiError, match="not authenticated"):
            await provider._get_vehicle_api("VIN1")


# ── Adapter: Status Parsing ─────────────────────────────────────


class TestRenaultAdapterStatusParsing:
    """_parse_status() correctness."""

    def test_parse_status_fully_populated(self):
        from providers.renault.adapter import RenaultProvider

        battery = MagicMock()
        battery.batteryLevel = 80
        battery.plugStatus = 1
        battery.chargingStatus = 1.0
        battery.chargingRemainingTime = 90
        battery.batteryAutonomy = 200
        battery.timestamp = "2024-01-15T10:00:00Z"

        location = MagicMock()
        location.gpsLatitude = 48.8
        location.gpsLongitude = 2.3

        cockpit = MagicMock()
        cockpit.totalMileage = 50000

        hvac = MagicMock()
        hvac.hvacStatus = "on"
        hvac.externalTemperature = 22

        status = RenaultProvider._parse_status(battery, location, cockpit, hvac)
        assert_normalized_status(status)
        assert status["battery_percent"] == 80
        assert status["is_charging"] is True
        assert status["is_plugged_in"] is True
        assert status["climate_on"] is True
        assert status["odometer"] is not None

    def test_parse_status_minimal(self):
        from providers.renault.adapter import RenaultProvider

        status = RenaultProvider._parse_status(None, None, None, None)
        assert_normalized_status(status)
        assert status["battery_percent"] is None

    def test_parse_status_partial(self):
        from providers.renault.adapter import RenaultProvider

        battery = MagicMock()
        battery.batteryLevel = 50
        battery.plugStatus = 0
        battery.chargingStatus = 0
        battery.chargingRemainingTime = None
        battery.batteryAutonomy = None
        battery.timestamp = None

        status = RenaultProvider._parse_status(battery, None, None, None)
        assert status["is_plugged_in"] is False
        assert status["is_charging"] is False

    def test_parse_status_none_objects(self):
        from providers.renault.adapter import RenaultProvider

        result = RenaultProvider._parse_status(None, None, None, None)
        assert result["battery_percent"] is None
        assert result["climate_on"] is False

    async def test_fetch_and_parse_with_failures(self):
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        obj._username = "u"
        obj._password = "p"
        obj._locale = "en_US"
        obj._account_id = "acct"
        obj._client = MagicMock()
        obj._account = MagicMock()
        obj._vehicles_cache = []
        obj._authenticated = True
        obj._login_error = None

        mock_vehicle = AsyncMock()
        mock_vehicle.get_battery_status = AsyncMock(side_effect=RuntimeError("fail"))
        mock_vehicle.get_location = AsyncMock(side_effect=RuntimeError("fail"))
        mock_vehicle.get_cockpit = AsyncMock(side_effect=RuntimeError("fail"))
        mock_vehicle.get_hvac_status = AsyncMock(side_effect=RuntimeError("fail"))

        result = await obj._fetch_and_parse_status(mock_vehicle)
        assert_normalized_status(result)


# ── Adapter: Error Handling ─────────────────────────────────────


class TestRenaultAdapterErrorHandling:
    """VehicleApiError passthrough, exception wrapping."""

    async def test_get_vehicle_status_passthrough(self):
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = "acc1"
        provider._authenticated = True
        provider._login_error = None
        provider._vehicles_cache = []
        provider._account = MagicMock()
        provider._account.get_api_vehicle = AsyncMock(
            side_effect=VehicleApiError("status err")
        )

        with pytest.raises(VehicleApiError, match="status err"):
            await provider.get_vehicle_status("VIN1")

    async def test_get_vehicle_status_error(self):
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        obj._username = "u"
        obj._password = "p"
        obj._locale = "en_US"
        obj._account_id = "acct"
        obj._client = MagicMock()
        obj._account = MagicMock()
        obj._account.get_api_vehicle = AsyncMock(side_effect=RuntimeError("fail"))
        obj._vehicles_cache = []
        obj._authenticated = True
        obj._login_error = None

        with pytest.raises(VehicleApiError, match="Renault failed"):
            await obj.get_vehicle_status(VID)


# ── Adapter: Gap-Fill Tests ────────────────────────────────────


class TestRenaultAdapterGapFill:
    """Additional tests to cover remaining missed lines."""

    async def test_authenticate_auto_discover_success(self):
        """Cover lines 84-85: account auto-discovery path."""
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = None
        provider._authenticated = False
        provider._login_error = None
        provider._vehicles_cache = []

        mock_client = AsyncMock()
        mock_account_obj = MagicMock()
        mock_account_obj.accountId = "acc_auto"
        mock_person = MagicMock()
        mock_person.accounts = [mock_account_obj]
        mock_client.get_person = AsyncMock(return_value=mock_person)
        mock_account = AsyncMock()
        mock_vehicles_resp = MagicMock()
        mock_vehicles_resp.vehicleLinks = []
        mock_account.get_vehicles = AsyncMock(return_value=mock_vehicles_resp)
        mock_client.get_api_account = AsyncMock(return_value=mock_account)
        mock_client.session = MagicMock()
        mock_client.session.login = AsyncMock()
        provider._client = mock_client

        result = await provider.authenticate()
        assert result is True
        assert provider._account_id == "acc_auto"

    async def test_refresh_session_success(self):
        """Cover lines 110-120: refresh_session success path."""
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = "acc1"
        provider._authenticated = True
        provider._login_error = None
        provider._vehicles_cache = []

        mock_client = MagicMock()
        mock_client.session = MagicMock()
        mock_client.session.login = AsyncMock()
        provider._client = mock_client

        result = await provider.refresh_session()
        assert result is True

    async def test_refresh_session_failure(self):
        """Cover lines 116-120: refresh_session failure path."""
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = "acc1"
        provider._authenticated = True
        provider._login_error = None
        provider._vehicles_cache = []

        mock_client = MagicMock()
        mock_client.session = MagicMock()
        mock_client.session.login = AsyncMock(side_effect=RuntimeError("network"))
        provider._client = mock_client

        result = await provider.refresh_session()
        assert result is False
        assert provider._authenticated is False

    def test_invalidate(self):
        """Cover lines 122-126: invalidate clears all fields."""
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = "acc1"
        provider._authenticated = True
        provider._login_error = "old error"
        provider._account = MagicMock()
        provider._vehicles_cache = [MagicMock()]

        provider.invalidate()
        assert provider._authenticated is False
        assert provider._login_error is None
        assert provider._account is None
        assert provider._vehicles_cache == []

    async def test_get_vehicle_status_success(self):
        """Cover line 200: _fetch_and_parse_status path."""
        from providers.renault.adapter import RenaultProvider

        provider = RenaultProvider.__new__(RenaultProvider)
        provider._username = "u"
        provider._password = "p"
        provider._locale = "en_US"
        provider._account_id = "acc1"
        provider._authenticated = True
        provider._login_error = None
        provider._vehicles_cache = []

        mock_vehicle = AsyncMock()
        mock_battery = MagicMock()
        mock_battery.batteryLevel = 50
        mock_battery.plugStatus = None
        mock_battery.chargingStatus = None
        mock_battery.chargingRemainingTime = None
        mock_battery.batteryAutonomy = None
        mock_battery.timestamp = None
        mock_vehicle.get_battery_status = AsyncMock(return_value=mock_battery)
        mock_vehicle.get_location = AsyncMock(return_value=MagicMock(gpsLatitude=48.0, gpsLongitude=2.0))
        mock_vehicle.get_cockpit = AsyncMock(return_value=MagicMock(totalMileage=10000))
        mock_vehicle.get_hvac_status = AsyncMock(return_value=MagicMock(hvacStatus="on", externalTemperature=20))

        provider._account = MagicMock()
        provider._account.get_api_vehicle = AsyncMock(return_value=mock_vehicle)

        result = await provider.get_vehicle_status(VID)
        assert_normalized_status(result)
        assert result["battery_percent"] == 50

    async def test_lock_success(self):
        """Cover line 339: lock success log."""
        from providers.renault.adapter import RenaultProvider

        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_lock_status = AsyncMock()
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        await obj.lock(VID)

    async def test_unlock_success(self):
        """Cover line 347: unlock success log."""
        from providers.renault.adapter import RenaultProvider

        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_lock_status = AsyncMock()
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        await obj.unlock(VID)

    async def test_start_climate_success(self):
        """Cover line 369: start_climate success log."""
        from providers.renault.adapter import RenaultProvider

        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_ac_start = AsyncMock()
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        await obj.start_climate(VID, temp=72)

    async def test_stop_climate_success(self):
        """Cover line 381: stop_climate success log."""
        from providers.renault.adapter import RenaultProvider

        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_ac_stop = AsyncMock()
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        await obj.stop_climate(VID)

    async def test_start_charge_success(self):
        """Cover line 389: start_charge success log."""
        from providers.renault.adapter import RenaultProvider

        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_charge_start = AsyncMock()
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        await obj.start_charge(VID)

    async def test_stop_charge_success(self):
        """Cover line 397: stop_charge success log."""
        from providers.renault.adapter import RenaultProvider

        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_charge_stop = AsyncMock()
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        await obj.stop_charge(VID)

    async def test_set_charge_limits_success(self):
        """Cover lines 406-407: set_charge_limits success log."""
        from providers.renault.adapter import RenaultProvider

        obj = self._make_provider()
        vehicle_api = AsyncMock()
        vehicle_api.set_charge_mode = AsyncMock()
        obj._get_vehicle_api = AsyncMock(return_value=vehicle_api)
        await obj.set_charge_limits(VID, ac=80, dc=90)

    async def test_check_action_status(self):
        """Cover line 418: check_action_status returns True."""
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        obj._authenticated = True
        obj._login_error = None
        result = await obj.check_action_status(VID)
        assert result is True

    def _make_provider(self):
        from providers.renault.adapter import RenaultProvider

        obj = RenaultProvider.__new__(RenaultProvider)
        obj._username = "u"
        obj._password = "p"
        obj._locale = "en_US"
        obj._account_id = "acc1"
        obj._client = MagicMock()
        obj._account = AsyncMock()
        obj._vehicles_cache = [MagicMock()]
        obj._authenticated = True
        obj._login_error = None
        return obj
