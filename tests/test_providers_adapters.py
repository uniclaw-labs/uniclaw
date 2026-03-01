"""Comprehensive tests for all 27 vehicle provider adapters.

Each test class verifies that the provider correctly implements the
VehicleProvider ABC contract by mocking the underlying client/library.
No real API calls are made.

Providers tested:
  Library-backed (11): BMW, Tesla, HyundaiKia, Renault, Subaru,
                       Volkswagen, Mazda, Porsche, Skoda, JLR, Audi
  Custom-client  (16): Ford, OnStar, Mercedes, Volvo, Polestar, Toyota,
                       Nissan, Honda, Stellantis, Rivian, Cupra, Seat,
                       Lucid, BYD, NIO, XPeng
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock

import pytest

from uniclaw.provider import VehicleInfo, VehicleProvider

# ── Expected normalized status keys ────────────────────────────────────

EXPECTED_STATUS_KEYS = {
    "battery_percent",
    "is_charging",
    "is_plugged_in",
    "battery_preconditioning",
    "charge_remaining_minutes",
    "charge_limits",
    "ev_range_miles",
    "fuel_range_miles",
    "total_range_miles",
    "doors_locked",
    "doors",
    "engine_on",
    "climate_on",
    "climate_temp",
    "defrost_on",
    "location",
    "odometer",
    "battery_12v_percent",
    "tire_pressure_warning",
    "low_fuel_light",
    "last_synced",
}

EXPECTED_DOOR_KEYS = {"front_left", "front_right", "back_left", "back_right", "trunk", "hood"}


def _assert_normalized_status(status: dict) -> None:
    """Verify all expected keys are present in the normalized status dict."""
    assert isinstance(status, dict)
    assert EXPECTED_STATUS_KEYS <= set(status.keys()), (
        f"Missing keys: {EXPECTED_STATUS_KEYS - set(status.keys())}"
    )
    assert isinstance(status["doors"], dict)
    assert EXPECTED_DOOR_KEYS <= set(status["doors"].keys()), (
        f"Missing door keys: {EXPECTED_DOOR_KEYS - set(status['doors'].keys())}"
    )
    assert isinstance(status["location"], dict)
    assert "lat" in status["location"]
    assert "lon" in status["location"]
    assert isinstance(status["charge_limits"], dict)
    assert "ac" in status["charge_limits"]
    assert "dc" in status["charge_limits"]


# ╔══════════════════════════════════════════════════════════════════════╗
# ║  LIBRARY-BACKED PROVIDERS                                          ║
# ╚══════════════════════════════════════════════════════════════════════╝


# ── BMW ────────────────────────────────────────────────────────────────


class TestBmwProvider:
    """Tests for the BMW Connected Drive provider."""

    @pytest.fixture
    def provider(self):
        with (
            patch("providers.bmw.adapter.MyBMWAccount") as MockAccount,
            patch("providers.bmw.adapter.Regions") as MockRegions,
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
        _assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "WBA12345678901234"
        mock_vehicle.remote_services = MagicMock()
        mock_vehicle.remote_services.trigger_remote_door_lock = AsyncMock()
        mock_vehicle.remote_services.trigger_remote_door_unlock = AsyncMock()
        mock_vehicle.remote_services.trigger_remote_air_conditioning = AsyncMock()
        mock_vehicle.remote_services.trigger_remote_air_conditioning_stop = AsyncMock()
        mock_vehicle.remote_services.trigger_remote_charge_start = AsyncMock()
        mock_vehicle.remote_services.trigger_remote_charge_stop = AsyncMock()
        provider._account.vehicles = [mock_vehicle]

        await provider.lock("WBA12345678901234")
        mock_vehicle.remote_services.trigger_remote_door_lock.assert_awaited_once()

        await provider.unlock("WBA12345678901234")
        mock_vehicle.remote_services.trigger_remote_door_unlock.assert_awaited_once()

        await provider.start_climate("WBA12345678901234")
        mock_vehicle.remote_services.trigger_remote_air_conditioning.assert_awaited_once()

        await provider.stop_climate("WBA12345678901234")
        mock_vehicle.remote_services.trigger_remote_air_conditioning_stop.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_close(self, provider):
        # BMW close is a no-op (just logs)
        await provider.close()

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


# ── Tesla ──────────────────────────────────────────────────────────────


class TestTeslaProvider:
    """Tests for the Tesla Fleet API provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.tesla.adapter.TeslaFleetApi") as MockApi:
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
        provider._api.vehicle.list = AsyncMock(
            return_value={"response": []}
        )
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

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

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._api.vehicle.vehicle_data = AsyncMock(
            return_value={
                "response": {
                    "charge_state": {"battery_level": 80, "charging_state": "Complete"},
                    "climate_state": {"is_climate_on": False},
                    "vehicle_state": {"locked": True, "df": 0, "pf": 0, "dr": 0, "pr": 0, "ft": 0, "rt": 0},
                    "drive_state": {"latitude": 37.0, "longitude": -122.0},
                }
            }
        )
        status = await provider.get_vehicle_status("12345")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 80

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        provider._api.vehicle.door_lock = AsyncMock()
        provider._api.vehicle.door_unlock = AsyncMock()
        provider._api.vehicle.charge_start = AsyncMock()
        provider._api.vehicle.charge_stop = AsyncMock()

        await provider.lock("12345")
        provider._api.vehicle.door_lock.assert_awaited_once()

        await provider.unlock("12345")
        provider._api.vehicle.door_unlock.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._api.close = AsyncMock()
        await provider.close()
        provider._api.close.assert_awaited_once()

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False
        assert provider._api is None


# ── HyundaiKia ─────────────────────────────────────────────────────────


class TestHyundaiKiaProvider:
    """Tests for the Hyundai/Kia/Genesis provider."""

    @pytest.fixture
    def provider(self):
        with patch(
            "providers.hyundai_kia.adapter.VehicleManager"
        ) as MockVM:
            mock_vm = MagicMock()
            mock_vm.check_and_refresh_token = MagicMock()
            mock_vm.update_all_vehicles_with_cached_state = MagicMock()
            mock_vm.vehicles = {}
            MockVM.return_value = mock_vm

            from providers.hyundai_kia.adapter import HyundaiKiaProvider

            p = HyundaiKiaProvider(
                username="user", password="pass", brand=1
            )
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "kia"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True
        assert provider._vm is not None

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        # Authenticate first
        await provider.authenticate()

        mock_vehicle = MagicMock()
        mock_vehicle.name = "My Kia"
        mock_vehicle.model = "EV6"
        mock_vehicle.model_year = "2024"
        provider._vm.vehicles = {"vin123": mock_vehicle}

        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "kia"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        await provider.authenticate()

        mock_vehicle = MagicMock()
        mock_vehicle.ev_battery_percentage = 75
        mock_vehicle.ev_battery_is_charging = False
        mock_vehicle.ev_battery_is_plugged_in = False
        mock_vehicle.ev_estimated_current_charge_duration = None
        mock_vehicle.ev_driving_range = 200
        mock_vehicle.fuel_driving_range = None
        mock_vehicle.total_driving_range = 200
        mock_vehicle.ev_charge_limits_ac = 80
        mock_vehicle.ev_charge_limits_dc = 80
        mock_vehicle.is_locked = True
        mock_vehicle.front_left_door_is_open = False
        mock_vehicle.front_right_door_is_open = False
        mock_vehicle.back_left_door_is_open = False
        mock_vehicle.back_right_door_is_open = False
        mock_vehicle.trunk_is_open = False
        mock_vehicle.hood_is_open = False
        mock_vehicle.air_control_is_on = False
        mock_vehicle.air_temperature = None
        mock_vehicle.defrost_is_on = False
        mock_vehicle.location_latitude = 37.0
        mock_vehicle.location_longitude = -122.0
        mock_vehicle.latitude = None
        mock_vehicle.longitude = None
        mock_vehicle.engine_is_running = False
        mock_vehicle.odometer = 10000
        mock_vehicle.car_battery_percentage = 90
        mock_vehicle.tire_pressure_all_warning = False
        mock_vehicle.tire_pressure_rear_left_warning = False
        mock_vehicle.low_fuel_light = False
        mock_vehicle.last_updated_at = "2024-01-01T00:00:00Z"
        mock_vehicle.ev_battery_preconditioning = False
        provider._vm.vehicles = {"vin123": mock_vehicle}

        status = await provider.get_vehicle_status("vin123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 75

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        await provider.authenticate()
        provider._vm.lock = MagicMock()
        provider._vm.unlock = MagicMock()

        await provider.lock("vin123")
        await provider.unlock("vin123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        await provider.authenticate()
        await provider.close()
        assert provider._vm is None

    def test_brand_names(self):
        from providers.hyundai_kia.adapter import HyundaiKiaProvider

        with patch("providers.hyundai_kia.adapter.VehicleManager"):
            p1 = HyundaiKiaProvider(username="u", password="p", brand=1)
            assert p1.provider_type == "kia"
            p2 = HyundaiKiaProvider(username="u", password="p", brand=2)
            assert p2.provider_type == "hyundai"
            p3 = HyundaiKiaProvider(username="u", password="p", brand=3)
            assert p3.provider_type == "genesis"


# ── Renault ────────────────────────────────────────────────────────────


class TestRenaultProvider:
    """Tests for the Renault provider."""

    @pytest.fixture
    def provider(self):
        from providers.renault.adapter import RenaultProvider

        p = RenaultProvider(
            username="user", password="pass", locale="en_US"
        )
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "renault"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        mock_client = MagicMock()
        mock_client.session = MagicMock()
        mock_client.session.login = AsyncMock()

        mock_person = MagicMock()
        mock_account_info = MagicMock()
        mock_account_info.accountId = "acc123"
        mock_person.accounts = [mock_account_info]
        mock_client.get_person = AsyncMock(return_value=mock_person)

        mock_account = MagicMock()
        mock_vehicles_resp = MagicMock()
        mock_vehicles_resp.vehicleLinks = []
        mock_account.get_vehicles = AsyncMock(return_value=mock_vehicles_resp)
        mock_client.get_api_account = AsyncMock(return_value=mock_account)

        provider._client = mock_client

        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        mock_account = MagicMock()
        mock_vehicle_api = MagicMock()
        mock_vehicle_api.get_battery_status = AsyncMock(return_value=None)
        mock_vehicle_api.get_location = AsyncMock(return_value=None)
        mock_vehicle_api.get_cockpit = AsyncMock(return_value=None)
        mock_vehicle_api.get_hvac_status = AsyncMock(return_value=None)
        mock_account.get_api_vehicle = AsyncMock(return_value=mock_vehicle_api)
        provider._account = mock_account

        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        mock_account = MagicMock()
        mock_vehicle_api = MagicMock()
        mock_vehicle_api.set_lock_status = AsyncMock()
        mock_vehicle_api.set_ac_start = AsyncMock()
        mock_vehicle_api.set_ac_stop = AsyncMock()
        mock_vehicle_api.set_charge_start = AsyncMock()
        mock_vehicle_api.set_charge_stop = AsyncMock()
        mock_account.get_api_vehicle = AsyncMock(return_value=mock_vehicle_api)
        provider._account = mock_account

        await provider.lock("VIN123")
        mock_vehicle_api.set_lock_status.assert_awaited_once()

        await provider.unlock("VIN123")
        await provider.start_climate("VIN123")
        await provider.stop_climate("VIN123")
        await provider.start_charge("VIN123")
        await provider.stop_charge("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client = MagicMock()
        mock_ws = MagicMock()
        mock_ws.closed = False
        mock_ws.close = AsyncMock()
        provider._client.websession = mock_ws
        await provider.close()

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False
        assert provider._account is None


# ── Subaru ─────────────────────────────────────────────────────────────


class TestSubaruProvider:
    """Tests for the Subaru STARLINK provider."""

    @pytest.fixture
    def provider(self):
        from providers.subaru.adapter import SubaruProvider

        p = SubaruProvider(
            username="user",
            password="pass",
            device_id="dev123",
            pin="1234",
        )
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "subaru"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        with patch("providers.subaru.adapter.Controller") as MockController:
            mock_ctrl = MagicMock()
            mock_ctrl.connect = AsyncMock()
            mock_ctrl.get_vehicles = MagicMock(return_value=["VIN123"])
            MockController.return_value = mock_ctrl

            result = await provider.authenticate()
            assert result is True
            assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        mock_ctrl = MagicMock()
        mock_ctrl.get_vehicles = MagicMock(return_value=["VIN123"])
        mock_ctrl.get_data = AsyncMock(
            return_value={
                "vehicle_name": "My Subaru",
                "model_name": "Outback",
                "model_year": "2024",
            }
        )
        provider._controller = mock_ctrl

        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "subaru"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        mock_ctrl = MagicMock()
        mock_ctrl.get_data = AsyncMock(
            return_value={
                "ev_status": {},
                "door_lock_status": "LOCKED",
                "latitude": 37.0,
                "longitude": -122.0,
                "odometer": 5000,
            }
        )
        provider._controller = mock_ctrl

        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        mock_ctrl = MagicMock()
        mock_ctrl.lock = AsyncMock()
        mock_ctrl.unlock = AsyncMock()
        mock_ctrl.remote_start = AsyncMock()
        mock_ctrl.remote_stop = AsyncMock()
        mock_ctrl.charge_start = AsyncMock()
        provider._controller = mock_ctrl

        await provider.lock("VIN123")
        mock_ctrl.lock.assert_awaited_once()
        await provider.unlock("VIN123")
        await provider.start_climate("VIN123")
        await provider.stop_climate("VIN123")
        await provider.start_charge("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._controller = MagicMock()
        await provider.close()
        assert provider._controller is None


# ── Volkswagen ─────────────────────────────────────────────────────────


class TestVolkswagenProvider:
    """Tests for the Volkswagen WeConnect provider."""

    @pytest.fixture
    def provider(self):
        from providers.volkswagen.adapter import VolkswagenProvider

        p = VolkswagenProvider(username="user", password="pass")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "volkswagen"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        with patch("providers.volkswagen.adapter.WeConnect") as MockWC:
            mock_wc = MagicMock()
            mock_wc.login = MagicMock()
            mock_wc.update = MagicMock()
            MockWC.return_value = mock_wc

            result = await provider.authenticate()
            assert result is True
            assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        mock_wc = MagicMock()
        mock_vehicle = MagicMock()
        mock_vehicle.nickname = "My VW"
        mock_vehicle.model = "ID.4"
        mock_vehicle.modelYear = "2024"
        mock_wc.vehicles = {"WVWVIN123": mock_vehicle}
        mock_wc.update = MagicMock()
        provider._wc = mock_wc

        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "volkswagen"

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        mock_wc = MagicMock()
        mock_vehicle = MagicMock()
        mock_vehicle.controls = MagicMock()
        mock_vehicle.controls.lockVehicle = MagicMock()
        mock_vehicle.controls.unlockVehicle = MagicMock()
        mock_wc.vehicles = {"VIN123": mock_vehicle}
        mock_wc.update = MagicMock()
        provider._wc = mock_wc

        await provider.lock("VIN123")
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        mock_wc = MagicMock()
        mock_wc.disconnect = MagicMock()
        provider._wc = mock_wc
        await provider.close()
        assert provider._wc is None


# ── Mazda ──────────────────────────────────────────────────────────────


class TestMazdaProvider:
    """Tests for the Mazda Connected Services provider."""

    @pytest.fixture
    def provider(self):
        from providers.mazda.adapter import MazdaProvider

        p = MazdaProvider(email="user@example.com", password="pass")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "mazda"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        with patch("providers.mazda.adapter.pymazda") as MockPymazda:
            mock_client = MagicMock()
            mock_client.get_vehicles = AsyncMock(
                return_value=[{"id": 1, "vin": "VIN123", "nickname": "My Mazda"}]
            )
            MockPymazda.Client.return_value = mock_client

            result = await provider.authenticate()
            assert result is True
            assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client = MagicMock()
        provider._vehicles = [
            {"id": 1, "vin": "VIN123", "nickname": "My Mazda", "carlineName": "CX-5", "modelYear": "2024"}
        ]

        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "mazda"
        assert vehicles[0].id == "1"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        mock_client = MagicMock()
        mock_client.get_vehicle_status = AsyncMock(
            return_value={"alertInfo": {}, "remoteInfo": {}}
        )
        mock_client.get_ev_vehicle_status = AsyncMock(side_effect=Exception("Not EV"))
        provider._client = mock_client

        status = await provider.get_vehicle_status("1")
        _assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        mock_client = MagicMock()
        mock_client.lock_doors = AsyncMock()
        mock_client.unlock_doors = AsyncMock()
        mock_client.start_engine = AsyncMock()
        mock_client.stop_engine = AsyncMock()
        mock_client.start_charging = AsyncMock()
        mock_client.stop_charging = AsyncMock()
        provider._client = mock_client

        await provider.lock("1")
        mock_client.lock_doors.assert_awaited_once_with(1)
        await provider.unlock("1")
        await provider.start_climate("1")
        await provider.stop_climate("1")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        mock_client = MagicMock()
        mock_client.close = AsyncMock()
        provider._client = mock_client
        await provider.close()
        mock_client.close.assert_awaited_once()


# ── Porsche ────────────────────────────────────────────────────────────


class TestPorscheProvider:
    """Tests for the Porsche Connect provider."""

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
        with (
            patch("providers.porsche.adapter.Connection") as MockConn,
            patch("providers.porsche.adapter.Client") as MockClient,
        ):
            mock_client = MagicMock()
            mock_client.getVehicles = AsyncMock(return_value=[{"vin": "VIN123"}])
            MockClient.return_value = mock_client
            MockConn.return_value = MagicMock()

            result = await provider.authenticate()
            assert result is True
            assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client = MagicMock()
        provider._vehicles = [
            {"vin": "VIN123", "modelDescription": "Taycan", "modelYear": "2024"}
        ]

        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "porsche"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        mock_client = MagicMock()
        mock_client.getStoredOverview = AsyncMock(
            return_value={
                "batteryLevel": {"value": 80},
                "chargingStatus": {},
                "mileage": {},
                "doors": {},
            }
        )
        provider._client = mock_client

        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        mock_client = MagicMock()
        mock_client.lock = AsyncMock()
        mock_client.unlock = AsyncMock()
        mock_client.climateOn = AsyncMock()
        mock_client.climateOff = AsyncMock()
        mock_client.directChargingOn = AsyncMock()
        mock_client.directChargingOff = AsyncMock()
        provider._client = mock_client

        await provider.lock("VIN123")
        mock_client.lock.assert_awaited_once()
        await provider.unlock("VIN123")
        await provider.start_climate("VIN123")
        await provider.stop_climate("VIN123")
        await provider.start_charge("VIN123")
        await provider.stop_charge("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        mock_conn = MagicMock()
        mock_conn.close = AsyncMock()
        provider._connection = mock_conn
        await provider.close()
        mock_conn.close.assert_awaited_once()


# ── Skoda ──────────────────────────────────────────────────────────────


class TestSkodaProvider:
    """Tests for the Skoda Connect provider."""

    @pytest.fixture
    def provider(self):
        from providers.skoda.adapter import SkodaProvider

        p = SkodaProvider(username="user", password="pass")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "skoda"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        with (
            patch("providers.skoda.adapter.aiohttp") as mock_aiohttp,
            patch("providers.skoda.adapter.Connection") as MockConn,
        ):
            mock_session = MagicMock()
            mock_aiohttp.ClientSession.return_value = mock_session
            mock_conn = MagicMock()
            mock_conn.doLogin = AsyncMock()
            mock_conn.update = AsyncMock()
            mock_conn.vehicles = []
            MockConn.return_value = mock_conn

            result = await provider.authenticate()
            assert result is True
            assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "VIN123"
        mock_vehicle.nickname = "My Skoda"
        mock_vehicle.model = "Enyaq"
        mock_vehicle.model_year = "2024"
        mock_conn = MagicMock()
        mock_conn.vehicles = [mock_vehicle]
        provider._connection = mock_conn

        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "skoda"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "VIN123"
        mock_vehicle.battery_level = 65
        mock_vehicle.charging = False
        mock_vehicle.external_power = False
        mock_vehicle.electric_range = 200
        mock_vehicle.combustion_range = None
        mock_vehicle.combined_range = 200
        mock_vehicle.door_locked = True
        mock_vehicle.door_left_front_open = False
        mock_vehicle.door_right_front_open = False
        mock_vehicle.door_left_back_open = False
        mock_vehicle.door_right_back_open = False
        mock_vehicle.trunk_open = False
        mock_vehicle.hood_open = False
        mock_vehicle.climatisation_on = False
        mock_vehicle.climatisation_target_temperature = None
        mock_vehicle.position_latitude = 48.0
        mock_vehicle.position_longitude = 16.0
        mock_vehicle.odometer = 15000
        mock_vehicle.battery_preconditioning = None
        mock_vehicle.charge_max_ampere = None
        mock_vehicle.charging_time_left = None
        mock_vehicle.charge_max_ac_setting = 80
        mock_vehicle.charge_max_dc_setting = 80
        mock_vehicle.engine_running = False
        mock_vehicle.window_heater = False
        mock_vehicle.battery_12v = None
        mock_vehicle.tire_pressure_warning = False
        mock_vehicle.fuel_level_low = False
        mock_vehicle.last_connected = "2024-01-01"
        provider._connection = MagicMock()
        provider._connection.vehicles = [mock_vehicle]

        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 65

    @pytest.mark.asyncio
    async def test_close(self, provider):
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.close = AsyncMock()
        provider._session = mock_session
        await provider.close()
        mock_session.close.assert_awaited_once()


# ── JLR (Jaguar / Land Rover) ─────────────────────────────────────────


class TestJlrProvider:
    """Tests for the Jaguar / Land Rover provider."""

    @pytest.fixture
    def provider(self):
        from providers.jlr.adapter import JlrProvider

        p = JlrProvider(username="user", password="pass")
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "jlr"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        with patch("providers.jlr.adapter.Connection") as MockConn:
            MockConn.return_value = MagicMock()
            result = await provider.authenticate()
            assert result is True
            assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        mock_vehicle = MagicMock()
        mock_vehicle.vin = "VIN123"
        mock_vehicle.nickname = "My Jag"
        mock_vehicle.modelDescription = "F-PACE"
        mock_vehicle.model = None
        mock_vehicle.modelYear = "2024"
        mock_vehicle.registrationYear = None
        mock_conn = MagicMock()
        mock_conn.vehicles = [mock_vehicle]
        provider._connection = mock_conn

        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "jlr"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        mock_vehicle = MagicMock()
        mock_vehicle.get_status = MagicMock(
            return_value={"vehicleStatus": {}}
        )
        provider._connection = MagicMock()
        provider._vehicle_cache = {"VIN123": mock_vehicle}

        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        mock_vehicle = MagicMock()
        mock_vehicle.lock = MagicMock()
        mock_vehicle.unlock = MagicMock()
        mock_vehicle.remote_engine_start = MagicMock()
        mock_vehicle.remote_engine_stop = MagicMock()
        mock_vehicle.charging_start = MagicMock()
        mock_vehicle.charging_stop = MagicMock()
        provider._connection = MagicMock()
        provider._vehicle_cache = {"VIN123": mock_vehicle}

        await provider.lock("VIN123")
        await provider.unlock("VIN123")
        await provider.start_climate("VIN123")
        await provider.stop_climate("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        await provider.close()
        assert provider._connection is None


# ── Audi ───────────────────────────────────────────────────────────────


class TestAudiProvider:
    """Tests for the Audi Connect provider."""

    @pytest.fixture
    def provider(self):
        from providers.audi.adapter import AudiProvider

        p = AudiProvider(
            username="user", password="pass", country="US"
        )
        yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "audi"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        with patch("providers.audi.adapter.AudiConnect") as MockAC:
            mock_api = MagicMock()
            mock_api.async_update = AsyncMock()
            mock_api.vehicles = {}
            MockAC.return_value = mock_api

            result = await provider.authenticate()
            assert result is True
            assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        mock_api = MagicMock()
        mock_vehicle = MagicMock()
        mock_vehicle.title = "My Audi"
        mock_vehicle.model = "e-tron"
        mock_vehicle.model_year = "2024"
        mock_api.vehicles = {"VIN123": mock_vehicle}
        mock_api.async_update = AsyncMock()
        provider._api = mock_api

        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "audi"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        mock_vehicle = MagicMock()
        mock_vehicle.state_of_charge = 70
        mock_vehicle.charging_state = "charging"
        mock_vehicle.plug_state = "connected"
        mock_vehicle.remaining_charging_time = 120
        mock_vehicle.electric_range = 200
        mock_vehicle.fuel_range = None
        mock_vehicle.charge_limit = 80
        mock_vehicle.doors_trunk_status = "locked"
        mock_vehicle.door_front_left = False
        mock_vehicle.door_front_right = False
        mock_vehicle.door_rear_left = False
        mock_vehicle.door_rear_right = False
        mock_vehicle.trunk_open = False
        mock_vehicle.hood_open = False
        mock_vehicle.latitude = 48.1
        mock_vehicle.longitude = 11.5
        mock_vehicle.odometer = 25000
        mock_vehicle.climatisation_state = "off"
        mock_vehicle.climatisation_target_temperature = None
        mock_vehicle.engine_state = None
        mock_vehicle.battery_level_12v = None
        mock_vehicle.last_update_time = "2024-01-01T00:00:00"
        mock_api = MagicMock()
        mock_api.vehicles = {"VIN123": mock_vehicle}
        provider._api = mock_api

        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 70
        assert status["is_charging"] is True

    @pytest.mark.asyncio
    async def test_close(self, provider):
        await provider.close()

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider.invalidate()
        assert provider.authenticated is False
        assert provider._api is None


# ╔══════════════════════════════════════════════════════════════════════╗
# ║  CUSTOM-CLIENT PROVIDERS                                           ║
# ╚══════════════════════════════════════════════════════════════════════╝


# ── Ford ───────────────────────────────────────────────────────────────


class TestFordProvider:
    """Tests for the Ford (FordPass) provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.ford.adapter.FordPassClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.ford.adapter import FordProvider

            p = FordProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "ford"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_authenticate_failure(self, provider):
        from uniclaw.errors import AuthError

        provider._client.authenticate = AsyncMock(side_effect=AuthError("bad creds"))
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error is not None

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "VIN123", "nickName": "My Ford", "modelName": "Mustang Mach-E", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "ford"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "vehiclestatus": {
                    "battery": {},
                    "doorStatus": {},
                    "gps": {},
                }
            }
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        provider._client.start_climate = AsyncMock()
        provider._client.stop_climate = AsyncMock()
        provider._client.start_charge = AsyncMock()
        provider._client.stop_charge = AsyncMock()

        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")
        await provider.start_climate("VIN123")
        await provider.stop_climate("VIN123")
        await provider.start_charge("VIN123")
        await provider.stop_charge("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()
        provider._client.close.assert_awaited_once()


# ── OnStar ─────────────────────────────────────────────────────────────


class TestOnStarProvider:
    """Tests for the OnStar (Chevrolet/GM) provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.onstar.adapter.OnStarClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.onstar.adapter import OnStarProvider

            p = OnStarProvider(username="user", password="pass", pin="1234")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "onstar"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# ── Mercedes ───────────────────────────────────────────────────────────


class TestMercedesProvider:
    """Tests for the Mercedes provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.mercedes.adapter.MercedesClient") as MockClient:
            mock_client = MagicMock()
            mock_client._refresh_token = "refresh_tok"
            mock_client._access_token = "access_tok"
            mock_client.is_token_valid = True
            MockClient.return_value = mock_client

            from providers.mercedes.adapter import MercedesProvider

            p = MercedesProvider(
                client_id="cid",
                client_secret="csec",
                access_token="access_tok",
                refresh_token="refresh_tok",
            )
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "mercedes"

    def test_initial_state(self, provider):
        # Mercedes starts authenticated if access_token is provided
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.refresh_auth = AsyncMock(return_value=True)
        result = await provider.authenticate()
        assert result is True

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# ── Volvo ──────────────────────────────────────────────────────────────


class TestVolvoProvider:
    """Tests for the Volvo provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.volvo.adapter.VolvoClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.volvo.adapter import VolvoProvider

            p = VolvoProvider(
                username="user",
                password="pass",
                vcc_api_key="api_key",
            )
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "volvo"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# ── Polestar ───────────────────────────────────────────────────────────


class TestPolestarProvider:
    """Tests for the Polestar provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.polestar.adapter.PolestarClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.polestar.adapter import PolestarProvider

            p = PolestarProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "polestar"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {
                    "vin": "VIN123",
                    "content": {"model": {"name": "Polestar 2"}},
                    "modelYear": "2024",
                }
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "polestar"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "battery": {
                    "batteryChargeLevelPercentage": 85,
                    "chargingStatus": "IDLE",
                    "chargerConnectionStatus": "DISCONNECTED",
                },
                "odometer": {"odometerMeters": 20000},
            }
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 85

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        provider._client.start_climatization = AsyncMock()
        provider._client.stop_climatization = AsyncMock()
        provider._client.start_charging = AsyncMock()
        provider._client.stop_charging = AsyncMock()

        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")
        await provider.start_climate("VIN123")
        await provider.stop_climate("VIN123")
        await provider.start_charge("VIN123")
        await provider.stop_charge("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()
        provider._client.close.assert_awaited_once()


# ── Toyota ─────────────────────────────────────────────────────────────


class TestToyotaProvider:
    """Tests for the Toyota provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.toyota.adapter.ToyotaClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.toyota.adapter import ToyotaProvider

            p = ToyotaProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "toyota"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "VIN123", "nickName": "My Toyota", "modelName": "RAV4 Prime", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "toyota"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._client.get_full_status = AsyncMock(
            return_value={
                "status": {
                    "vehicleStatus": {
                        "electricVehicle": {"batteryLevel": 60},
                        "doors": {},
                        "lockStatus": "LOCKED",
                    }
                },
                "location": {"latitude": 35.0, "longitude": 135.0},
                "health": {},
            }
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        provider._client.start_climate = AsyncMock()
        provider._client.stop_climate = AsyncMock()
        provider._client.start_charge = AsyncMock()
        provider._client.stop_charge = AsyncMock()

        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")
        await provider.start_climate("VIN123")
        await provider.stop_climate("VIN123")
        await provider.start_charge("VIN123")
        await provider.stop_charge("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()
        provider._client.close.assert_awaited_once()


# ── Nissan ─────────────────────────────────────────────────────────────


class TestNissanProvider:
    """Tests for the Nissan Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.nissan.adapter.NissanClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.nissan.adapter import NissanProvider

            p = NissanProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "nissan"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.login = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider._client.custom_sessionid = "sess123"
        provider.invalidate()
        assert provider.authenticated is False


# ── Honda ──────────────────────────────────────────────────────────────


class TestHondaProvider:
    """Tests for the Honda Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.honda.adapter.HondaClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.honda.adapter import HondaProvider

            p = HondaProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "honda"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.login = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# ── Stellantis ─────────────────────────────────────────────────────────


class TestStellantisProvider:
    """Tests for the Stellantis Connected Vehicle provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.stellantis.adapter.StellantisClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.stellantis.adapter import StellantisProvider

            p = StellantisProvider(
                username="user", password="pass", brand="peugeot"
            )
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "stellantis"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.login = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# ── Rivian ─────────────────────────────────────────────────────────────


class TestRivianProvider:
    """Tests for the Rivian provider (with OTP support)."""

    @pytest.fixture
    def provider(self):
        with patch("providers.rivian.adapter.RivianClient") as MockClient:
            mock_client = MagicMock()
            mock_client.otp_needed = False
            mock_client.otp_destination = None
            MockClient.return_value = mock_client

            from providers.rivian.adapter import RivianProvider

            p = RivianProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "rivian"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate_no_otp(self, provider):
        provider._client.login = AsyncMock()
        provider._client.otp_needed = False
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_otp_flow(self, provider):
        """Test that OTP pending state is correctly managed."""
        provider._client.login = AsyncMock()
        provider._client.otp_needed = True
        provider._client.otp_destination = "***1234"
        provider._client.verify_otp = AsyncMock()

        # Start auth in background
        async def auth_with_otp():
            return await provider.authenticate()

        task = asyncio.create_task(auth_with_otp())

        # Give the task time to start and enter OTP wait
        await asyncio.sleep(0.05)

        assert provider.otp_pending is True
        assert provider.otp_destination == "***1234"

        # Submit OTP
        provider.submit_otp("123456")

        result = await task
        assert result is True
        assert provider.authenticated is True
        assert provider.otp_pending is False
        provider._client.verify_otp.assert_awaited_once_with("123456")

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"id": "id123", "vin": "VIN123", "name": "My R1T", "model": "R1T", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "rivian"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_state = AsyncMock(
            return_value={
                "batteryLevel": {"value": 78, "updatedAt": "2024-01-01"},
                "batteryLimit": {"value": 80},
                "chargerState": {"value": "DISCONNECTED"},
                "chargerStatus": {"value": "READY"},
                "distanceToEmpty": {"value": 250.0},
                "doorFrontLeftClosed": {"value": True},
                "doorFrontRightClosed": {"value": True},
                "doorRearLeftClosed": {"value": True},
                "doorRearRightClosed": {"value": True},
                "closureTailgateClosed": {"value": True},
                "closureFrunkClosed": {"value": True},
                "doorFrontLeftLocked": {"value": True},
                "doorFrontRightLocked": {"value": True},
                "doorRearLeftLocked": {"value": True},
                "doorRearRightLocked": {"value": True},
                "gnssLocation": {"latitude": 40.0, "longitude": -73.0},
                "odometer": {"value": 15000.0},
                "cabinPreconditioningStatus": {"value": "OFF"},
                "powerState": {"value": "sleep"},
            }
        )
        status = await provider.get_vehicle_status("id123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 78
        assert status["doors_locked"] is True

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        provider._client.start_climate = AsyncMock()
        provider._client.stop_climate = AsyncMock()
        provider._client.start_charge = AsyncMock()
        provider._client.stop_charge = AsyncMock()

        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")
        await provider.start_climate("VIN123")
        await provider.stop_climate("VIN123")
        await provider.start_charge("VIN123")
        await provider.stop_charge("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()
        provider._client.close.assert_awaited_once()

    def test_get_auth_status(self, provider):
        status = provider.get_auth_status()
        assert "authenticated" in status
        assert "otp_pending" in status
        assert "otp_destination" in status
        assert "login_error" in status


# ── Cupra ──────────────────────────────────────────────────────────────


class TestCupraProvider:
    """Tests for the CUPRA / SEAT Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.cupra.adapter.CupraClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.cupra.adapter import CupraProvider

            p = CupraProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "cupra"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.login = AsyncMock()
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# ── Seat ───────────────────────────────────────────────────────────────


class TestSeatProvider:
    """Tests for the SEAT Connect provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.seat.adapter.SeatClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.seat.adapter import SeatProvider

            p = SeatProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "seat"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock(return_value=True)
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_authenticate_returns_false(self, provider):
        provider._client.authenticate = AsyncMock(return_value=False)
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error is not None

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# ── Lucid ──────────────────────────────────────────────────────────────


class TestLucidProvider:
    """Tests for the Lucid Motors provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.lucid.adapter.LucidClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.lucid.adapter import LucidProvider

            p = LucidProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "lucid"

    def test_initial_state(self, provider):
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock(return_value=True)
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_authenticate_returns_false(self, provider):
        provider._client.authenticate = AsyncMock(return_value=False)
        result = await provider.authenticate()
        assert result is False

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# ── BYD ────────────────────────────────────────────────────────────────


class TestBydProvider:
    """Tests for the BYD provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.byd.adapter.BydClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.byd.adapter import BydProvider

            p = BydProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "byd"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock(return_value=True)
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# ── NIO ────────────────────────────────────────────────────────────────


class TestNioProvider:
    """Tests for the NIO provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.nio.adapter.NioClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.nio.adapter import NioProvider

            p = NioProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "nio"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock(return_value=True)
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()


# ── XPeng ──────────────────────────────────────────────────────────────


class TestXpengProvider:
    """Tests for the XPeng provider."""

    @pytest.fixture
    def provider(self):
        with patch("providers.xpeng.adapter.XpengClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client

            from providers.xpeng.adapter import XpengProvider

            p = XpengProvider(username="user", password="pass")
            p._client = mock_client
            yield p

    def test_provider_type(self, provider):
        assert provider.provider_type == "xpeng"

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False

    @pytest.mark.asyncio
    async def test_authenticate(self, provider):
        provider._client.authenticate = AsyncMock(return_value=True)
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_authenticate_returns_false(self, provider):
        provider._client.authenticate = AsyncMock(return_value=False)
        result = await provider.authenticate()
        assert result is False
        assert provider.login_error is not None

    @pytest.mark.asyncio
    async def test_get_vehicles(self, provider):
        provider._authenticated = True
        provider._client.get_vehicles = AsyncMock(
            return_value=[
                {"vin": "VIN123", "nickname": "My XPeng", "model": "P7", "modelYear": "2024"}
            ]
        )
        vehicles = await provider.get_vehicles()
        assert len(vehicles) == 1
        assert vehicles[0].provider_type == "xpeng"

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self, provider):
        provider._authenticated = True
        provider._client.get_vehicle_status = AsyncMock(
            return_value={
                "soc": 90,
                "charging": {"status": "idle"},
                "doors": {"locked": True},
                "climate": {"active": False},
                "powerState": "off",
                "odometer": 5000,
            }
        )
        provider._client.get_battery_status = AsyncMock(
            return_value={"soc": 90, "range": 400}
        )
        provider._client.get_vehicle_location = AsyncMock(
            return_value={"latitude": 31.2, "longitude": 121.5}
        )
        status = await provider.get_vehicle_status("VIN123")
        _assert_normalized_status(status)
        assert status["battery_percent"] == 90

    @pytest.mark.asyncio
    async def test_commands(self, provider):
        provider._authenticated = True
        provider._client.lock = AsyncMock()
        provider._client.unlock = AsyncMock()
        provider._client.start_climate = AsyncMock()
        provider._client.stop_climate = AsyncMock()
        provider._client.start_charge = AsyncMock()
        provider._client.stop_charge = AsyncMock()

        await provider.lock("VIN123")
        provider._client.lock.assert_awaited_once()
        await provider.unlock("VIN123")
        await provider.start_climate("VIN123")
        await provider.stop_climate("VIN123")
        await provider.start_charge("VIN123")
        await provider.stop_charge("VIN123")

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._client.close = AsyncMock()
        await provider.close()
        provider._client.close.assert_awaited_once()

    def test_get_auth_status(self, provider):
        status = provider.get_auth_status()
        assert "authenticated" in status
        assert "otp_pending" in status
        assert status["otp_pending"] is False
