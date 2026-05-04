"""Tests for the TeslaPy provider adapter (personal accounts).

Source: providers/tesla/teslapy_adapter.py
"""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.provider import VehicleInfo, VehicleProvider

# ── Adapter: Lifecycle ──────────────────────────────────────────


class TestTeslaPyAdapterLifecycle:
    """authenticate, refresh_session, invalidate, close."""

    @pytest.fixture
    def provider(self):
        from providers.tesla.teslapy_adapter import TeslaPyProvider

        return TeslaPyProvider(
            username="test@example.com",
            password="test-password",
        )

    def test_provider_type(self, provider):
        assert provider.provider_type == "tesla_personal"
        assert isinstance(provider, VehicleProvider)

    def test_initial_state(self, provider):
        assert provider.authenticated is False
        assert provider.otp_pending is False
        assert provider.otp_destination is None
        assert provider.login_error is None

    @pytest.mark.asyncio
    async def test_authenticate_success(self, provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.fetch_token = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[])
            MockTesla.return_value = mock_api

            result = await provider._do_authenticate()
            assert result is True
            assert provider.authenticated is True
            assert provider.login_error is None

    @pytest.mark.asyncio
    async def test_authenticate_powerwall_only_success(self, provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.fetch_token = MagicMock()
            mock_api.vehicle_list = MagicMock(side_effect=Exception("No vehicle access"))
            mock_api.battery_list = MagicMock(return_value=[MagicMock()])
            MockTesla.return_value = mock_api

            result = await provider._do_authenticate()
            assert result is True
            assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_authenticate_failure_raises_auth_error(self, provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.fetch_token = MagicMock(side_effect=Exception("OAuth2 failed"))
            MockTesla.return_value = mock_api

            with pytest.raises(AuthError, match="Tesla authentication failed"):
                await provider._do_authenticate()

            assert provider.authenticated is False
            assert provider.login_error is not None

    @pytest.mark.asyncio
    async def test_authenticate_not_installed_raises_auth_error(self, provider):
        with patch.dict("sys.modules", {"teslapy": None}):
            with pytest.raises(AuthError, match="TeslaPy not installed"):
                provider._ensure_api()

    def test_ensure_api_uses_user_cache_file(self, provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            MockTesla.return_value = mock_api

            provider._ensure_api()

            expected_cache = str(Path.home() / ".teslapy" / "test@example.com.json")
            MockTesla.assert_called_once_with("test@example.com", cache_file=expected_cache)

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[])
            MockTesla.return_value = mock_api
            provider._api = mock_api
            provider._authenticated = True

            result = await provider.refresh_session()
            assert result is True
            assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.vehicle_list = MagicMock(side_effect=Exception("API error"))
            MockTesla.return_value = mock_api
            provider._api = mock_api
            provider._authenticated = True

            result = await provider.refresh_session()
            assert result is False
            assert provider.authenticated is False

    def test_invalidate(self, provider):
        provider._authenticated = True
        provider._login_error = "Some error"
        provider._api = MagicMock()

        provider.invalidate()

        assert provider.authenticated is False
        assert provider._login_error is None
        assert provider._api is None

    def test_submit_otp(self, provider):
        # TeslaPy uses OAuth2 — no OTP
        provider.submit_otp("123456")  # Should not raise

    @pytest.mark.asyncio
    async def test_close(self, provider):
        provider._api = MagicMock()
        await provider.close()
        assert provider._api is None

    def test_get_auth_status(self, provider):
        provider._authenticated = True
        provider._login_error = None

        status = provider.get_auth_status()

        assert status["authenticated"] is True
        assert status["otp_pending"] is False
        assert status["otp_destination"] is None
        assert status["login_error"] is None


# ── Vehicle Discovery ───────────────────────────────────────────


class TestTeslaPyAdapterVehicleDiscovery:
    """get_vehicles."""

    @pytest.fixture
    def authenticated_provider(self):
        from providers.tesla.teslapy_adapter import TeslaPyProvider

        provider = TeslaPyProvider(
            username="test@example.com",
            password="test-password",
        )
        provider._authenticated = True
        return provider

    @pytest.mark.asyncio
    async def test_get_vehicles_success(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_vehicle_1 = MagicMock()
            mock_vehicle_1.get = MagicMock(
                side_effect=lambda k, default=None: {
                    "id": "vehicle-1",
                    "display_name": "My Model 3",
                    "model": "Model 3",
                    "model_year": 2023,
                }.get(k, default)
            )

            mock_vehicle_2 = MagicMock()
            mock_vehicle_2.get = MagicMock(
                side_effect=lambda k, default=None: {
                    "id": "vehicle-2",
                    "display_name": "My Model Y",
                    "model": "Model Y",
                    "model_year": 2024,
                }.get(k, default)
            )

            mock_api.vehicle_list = MagicMock(return_value=[mock_vehicle_1, mock_vehicle_2])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            vehicles = await authenticated_provider.get_vehicles()

            assert len(vehicles) == 2
            assert isinstance(vehicles[0], VehicleInfo)
            assert vehicles[0].id == "vehicle-1"
            assert vehicles[0].name == "My Model 3"
            assert vehicles[0].model == "Model 3"
            assert vehicles[0].year == "2023"
            assert vehicles[0].provider_type == "tesla_personal"

            assert vehicles[1].id == "vehicle-2"
            assert vehicles[1].name == "My Model Y"
            assert vehicles[1].model == "Model Y"
            assert vehicles[1].year == "2024"

    @pytest.mark.asyncio
    async def test_get_vehicles_empty(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            vehicles = await authenticated_provider.get_vehicles()

            assert vehicles == []

    @pytest.mark.asyncio
    async def test_get_vehicles_includes_powerwall_sites(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[])

            mock_powerwall = MagicMock()
            mock_powerwall.get = MagicMock(
                side_effect=lambda k, default=None: {
                    "id": "98765",
                    "site_name": "Home Energy",
                    "installation_time": "2024-01-15T00:00:00Z",
                }.get(k, default)
            )
            mock_api.battery_list = MagicMock(return_value=[mock_powerwall])

            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            vehicles = await authenticated_provider.get_vehicles()

            assert len(vehicles) == 1
            assert vehicles[0].id == "tesla_pw_98765"
            assert vehicles[0].name == "Home Energy"
            assert vehicles[0].model == "Powerwall"
            assert vehicles[0].year == "2024"

    @pytest.mark.asyncio
    async def test_get_vehicles_not_authenticated(self, authenticated_provider):
        authenticated_provider._authenticated = False

        with pytest.raises(AuthError, match="Not authenticated with Tesla"):
            await authenticated_provider.get_vehicles()


# ── Vehicle Commands ────────────────────────────────────────────


class TestTeslaPyAdapterCommands:
    """lock, unlock, start_climate, stop_climate, start_charge, stop_charge."""

    @pytest.fixture
    def authenticated_provider(self):
        from providers.tesla.teslapy_adapter import TeslaPyProvider

        provider = TeslaPyProvider(
            username="test@example.com",
            password="test-password",
        )
        provider._authenticated = True
        return provider

    def _create_mock_vehicle(self, vehicle_id="vehicle-1"):
        """Create a mock vehicle with the given ID."""
        mock_vehicle = MagicMock()
        mock_vehicle.get = MagicMock(
            side_effect=lambda k, default=None: {
                "id": vehicle_id,
                "display_name": "Test Vehicle",
                "model": "Model 3",
                "model_year": 2023,
            }.get(k, default)
        )
        return mock_vehicle

    @pytest.mark.asyncio
    async def test_lock_success(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_vehicle = self._create_mock_vehicle()
            mock_vehicle.command = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[mock_vehicle])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            await authenticated_provider.lock("vehicle-1")
            mock_vehicle.command.assert_called_once_with("LOCK")

    @pytest.mark.asyncio
    async def test_unlock_success(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_vehicle = self._create_mock_vehicle()
            mock_vehicle.command = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[mock_vehicle])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            await authenticated_provider.unlock("vehicle-1")
            mock_vehicle.command.assert_called_once_with("UNLOCK")

    @pytest.mark.asyncio
    async def test_start_climate_success(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_vehicle = self._create_mock_vehicle()
            mock_vehicle.command = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[mock_vehicle])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            await authenticated_provider.start_climate("vehicle-1", temp=72)
            assert mock_vehicle.command.call_count == 2
            calls = mock_vehicle.command.call_args_list
            assert calls[0][0] == ("CHANGE_CLIMATE_TEMPERATURE_SETTING",)
            assert calls[0][1] == {"driver_temp": 72, "passenger_temp": 72}
            assert calls[1][0] == ("CLIMATE_ON",)

    @pytest.mark.asyncio
    async def test_stop_climate_success(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_vehicle = self._create_mock_vehicle()
            mock_vehicle.command = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[mock_vehicle])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            await authenticated_provider.stop_climate("vehicle-1")
            mock_vehicle.command.assert_called_once_with("CLIMATE_OFF")

    @pytest.mark.asyncio
    async def test_start_charge_success(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_vehicle = self._create_mock_vehicle()
            mock_vehicle.command = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[mock_vehicle])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            await authenticated_provider.start_charge("vehicle-1")
            mock_vehicle.command.assert_called_once_with("START_CHARGE")

    @pytest.mark.asyncio
    async def test_stop_charge_success(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_vehicle = self._create_mock_vehicle()
            mock_vehicle.command = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[mock_vehicle])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            await authenticated_provider.stop_charge("vehicle-1")
            mock_vehicle.command.assert_called_once_with("STOP_CHARGE")

    @pytest.mark.asyncio
    async def test_set_charge_limits_success(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_vehicle = self._create_mock_vehicle()
            mock_vehicle.command = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[mock_vehicle])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            await authenticated_provider.set_charge_limits("vehicle-1", ac=80, dc=100)
            mock_vehicle.command.assert_called_once_with("CHANGE_CHARGE_LIMIT", percent=80)

    @pytest.mark.asyncio
    async def test_command_on_nonexistent_vehicle_raises_error(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            with pytest.raises(VehicleApiError, match=r"Vehicle .* not found"):
                await authenticated_provider.lock("nonexistent-id")


# ── Vehicle Status ──────────────────────────────────────────────


class TestTeslaPyAdapterStatus:
    """get_vehicle_status, refresh_vehicle_data, check_action_status."""

    @pytest.fixture
    def authenticated_provider(self):
        from providers.tesla.teslapy_adapter import TeslaPyProvider

        provider = TeslaPyProvider(
            username="test@example.com",
            password="test-password",
        )
        provider._authenticated = True
        return provider

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_vehicle = MagicMock()
            mock_vehicle.get = MagicMock(
                side_effect=lambda k, default=None: {
                    "id": "vehicle-1",
                    "display_name": "Test Vehicle",
                    "model": "Model 3",
                    "model_year": 2023,
                }.get(k, default)
            )
            mock_vehicle.sync_wake_up = MagicMock()
            mock_vehicle.data_request = MagicMock(
                side_effect=lambda req: {
                    "charge_state": {
                        "battery_level": 85,
                        "charging_state": "Charging",
                    },
                    "vehicle_state": {
                        "df": True,  # door front
                        "odometer": 25000,
                    },
                    "drive_state": {
                        "latitude": 37.7749,
                        "longitude": -122.4194,
                    },
                    "climate_state": {
                        "inside_temp": 72,
                        "is_climate_on": True,
                    },
                }.get(req, {})
            )
            mock_api.vehicle_list = MagicMock(return_value=[mock_vehicle])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            status = await authenticated_provider.get_vehicle_status("vehicle-1")

            assert status["battery_percent"] == 85
            assert status["charging"] is True
            assert status["climate"]["temperature"] == 72
            assert status["climate"]["status"] == "cooling"
            assert status["location"]["lat"] == 37.7749
            assert status["engine"]["running"] is False

    @pytest.mark.asyncio
    async def test_get_vehicle_status_success_without_data_request(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_vehicle = MagicMock()
            mock_vehicle.get = MagicMock(
                side_effect=lambda k, default=None: {
                    "id": "vehicle-1",
                    "display_name": "Test Vehicle",
                    "model": "Model 3",
                    "model_year": 2023,
                }.get(k, default)
            )
            mock_vehicle.sync_wake_up = MagicMock()
            del mock_vehicle.data_request
            mock_vehicle.get_vehicle_data = MagicMock(
                return_value={
                    "response": {
                        "charge_state": {
                            "battery_level": 84,
                            "charging_state": "Disconnected",
                            "conn_charge_cable": "No cable",
                        },
                        "vehicle_state": {
                            "locked": True,
                            "odometer": 12345,
                        },
                        "drive_state": {
                            "latitude": 40.7128,
                            "longitude": -74.0060,
                            "shift_state": None,
                        },
                        "climate_state": {
                            "inside_temp": 68,
                            "is_climate_on": False,
                        },
                    }
                }
            )
            mock_api.vehicle_list = MagicMock(return_value=[mock_vehicle])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            status = await authenticated_provider.get_vehicle_status("vehicle-1")

            assert status["battery_percent"] == 84
            assert status["charging"] is False
            assert status["connected"] is False
            assert status["climate"]["temperature"] == 68
            assert status["climate"]["status"] == "off"
            assert status["location"]["lat"] == 40.7128
            assert status["doors_locked"] is True

    @pytest.mark.asyncio
    async def test_refresh_vehicle_data_success(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_vehicle = MagicMock()
            mock_vehicle.get = MagicMock(
                side_effect=lambda k, default=None: {"id": "vehicle-1"}.get(k, default)
            )
            mock_vehicle.sync_wake_up = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[mock_vehicle])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            await authenticated_provider.refresh_vehicle_data("vehicle-1")
            mock_vehicle.sync_wake_up.assert_called_once()

    @pytest.mark.asyncio
    async def test_check_action_status_returns_true(self, authenticated_provider):
        result = await authenticated_provider.check_action_status("vehicle-1")
        assert result is True

    @pytest.mark.asyncio
    async def test_get_powerwall_status_success(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[])

            mock_powerwall = MagicMock()
            mock_powerwall.get = MagicMock(
                side_effect=lambda k, default=None: {
                    "id": "98765",
                    "site_name": "Home Energy",
                }.get(k, default)
            )
            mock_powerwall.battery_data = MagicMock(
                return_value={
                    "percentage_charged": 64,
                    "site_latitude": 37.77,
                    "site_longitude": -122.41,
                    "load_power": 4.0,
                    "solar_power": 2.5,
                    "battery_power": 1.0,
                    "grid_power": 0.5,
                    "default_real_mode": "self_consumption",
                    "storm_mode_active": True,
                    "solar_generated_kwh_today": 18.4,
                    "home_consumed_kwh_today": 21.1,
                    "grid_imported_kwh_today": 2.2,
                    "grid_exported_kwh_today": 1.0,
                    "solar_generated_kwh_week": 104.0,
                    "home_consumed_kwh_week": 132.6,
                    "solar_generated_kwh_month": 420.5,
                    "home_consumed_kwh_month": 510.0,
                    "timestamp": "2026-03-03T00:00:00Z",
                }
            )
            mock_api.battery_list = MagicMock(return_value=[mock_powerwall])

            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            status = await authenticated_provider.get_vehicle_status("tesla_pw_98765")

            assert status["battery_percent"] == 64
            assert status["is_plugged_in"] is True
            assert status["location"]["lat"] == 37.77
            assert status["location"]["lon"] == -122.41
            assert status["power"]["home_load_kw"] == 4.0
            assert status["power"]["solar_kw"] == 2.5
            assert status["power"]["battery_kw"] == 1.0
            assert status["power"]["grid_kw"] == 0.5
            assert status["power"]["battery_flow"] == "discharging"
            assert status["power"]["grid_flow"] == "importing"
            assert status["impact"]["operation_mode"] == "self_consumption"
            assert status["impact"]["storm_mode_active"] is True
            assert status["impact"]["self_powered_percent_estimate"] == pytest.approx(87.5)
            assert status["energy"]["periods"]["today"]["generated_kwh"] == pytest.approx(18.4)
            assert status["energy"]["periods"]["today"]["home_used_kwh"] == pytest.approx(21.1)
            assert status["energy"]["periods"]["today"]["grid_imported_kwh"] == pytest.approx(2.2)
            assert status["energy"]["periods"]["today"]["grid_exported_kwh"] == pytest.approx(1.0)
            assert status["energy"]["periods"]["week"]["generated_kwh"] == pytest.approx(104.0)
            assert status["energy"]["periods"]["month"]["generated_kwh"] == pytest.approx(420.5)

    @pytest.mark.asyncio
    async def test_get_powerwall_status_converts_watts_and_wh(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[])

            mock_powerwall = MagicMock()
            mock_powerwall.get = MagicMock(
                side_effect=lambda k, default=None: {
                    "id": "98765",
                    "site_name": "Home Energy",
                }.get(k, default)
            )
            mock_powerwall.battery_data = MagicMock(
                return_value={
                    "percentage_charged": 64,
                    "site_latitude": 37.77,
                    "site_longitude": -122.41,
                    "load_power": 1970.0,
                    "solar_power": 0.0,
                    "battery_power": 489.0,
                    "grid_power": 0.0,
                    "solar_generated_kwh_today": 36501.0,
                    "grid_imported_kwh_today": 1937.0,
                    "battery_discharged_kwh_today": 9662.0,
                    "solar_generated_kwh_week": 62930.0,
                    "grid_imported_kwh_week": 2396.0,
                    "battery_discharged_kwh_week": 18473.0,
                    "solar_generated_kwh_month": 91969.0,
                    "grid_imported_kwh_month": 4040.0,
                    "battery_discharged_kwh_month": 32481.0,
                    "timestamp": "2026-03-03T00:00:00Z",
                }
            )
            mock_api.battery_list = MagicMock(return_value=[mock_powerwall])

            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            status = await authenticated_provider.get_vehicle_status("tesla_pw_98765")

            assert status["power"]["home_load_kw"] == pytest.approx(1.97)
            assert status["power"]["battery_kw"] == pytest.approx(0.489)
            assert status["energy"]["periods"]["today"]["generated_kwh"] == pytest.approx(36.501)
            assert status["energy"]["periods"]["today"]["grid_imported_kwh"] == pytest.approx(1.937)
            assert status["energy"]["periods"]["today"]["battery_discharged_kwh"] == pytest.approx(
                9.662
            )
            assert status["energy"]["periods"]["today"]["home_used_kwh"] is None
