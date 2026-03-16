"""Tests for the TeslaPy provider adapter (personal accounts).

Source: providers/tesla/teslapy_adapter.py
"""

import sys
from unittest.mock import AsyncMock, MagicMock, patch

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
    async def test_authenticate_failure_raises_auth_error(self, provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.fetch_token = MagicMock(side_effect=Exception("OAuth2 failed"))
            MockTesla.return_value = mock_api

            with pytest.raises(AuthError, match="TeslaPy authentication failed"):
                await provider._do_authenticate()

            assert provider.authenticated is False
            assert provider.login_error is not None

    @pytest.mark.asyncio
    async def test_authenticate_not_installed_raises_auth_error(self, provider):
        with patch.dict("sys.modules", {"teslapy": None}):
            with pytest.raises(AuthError, match="TeslaPy not installed"):
                provider._ensure_api()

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
            mock_vehicle_1.get = MagicMock(side_effect=lambda k, default=None: {
                "id": "vehicle-1",
                "display_name": "My Model 3",
                "model": "Model 3",
                "model_year": 2023,
            }.get(k, default))

            mock_vehicle_2 = MagicMock()
            mock_vehicle_2.get = MagicMock(side_effect=lambda k, default=None: {
                "id": "vehicle-2",
                "display_name": "My Model Y",
                "model": "Model Y",
                "model_year": 2024,
            }.get(k, default))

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
            mock_vehicle.command.assert_called_once_with("door_lock")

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
            mock_vehicle.command.assert_called_once_with("door_unlock")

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
            assert calls[0][0] == ("set_temps",)
            assert calls[0][1] == {"driver_temp": 72, "passenger_temp": 72}
            assert calls[1][0] == ("auto_conditioning_start",)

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
            mock_vehicle.command.assert_called_once_with("auto_conditioning_stop")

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
            mock_vehicle.command.assert_called_once_with("charge_start")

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
            mock_vehicle.command.assert_called_once_with("charge_stop")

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
            mock_vehicle.command.assert_called_once_with("set_charge_limit", percent=80)

    @pytest.mark.asyncio
    async def test_command_on_nonexistent_vehicle_raises_error(self, authenticated_provider):
        with patch("teslapy.Tesla") as MockTesla:
            mock_api = MagicMock()
            mock_api.vehicle_list = MagicMock(return_value=[])
            MockTesla.return_value = mock_api
            authenticated_provider._api = mock_api

            with pytest.raises(VehicleApiError, match="Vehicle .* not found"):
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
            assert status["location"]["latitude"] == 37.7749
            assert status["engine"]["running"] is False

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
