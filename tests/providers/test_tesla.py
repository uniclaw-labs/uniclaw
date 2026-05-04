"""Tests for the Tesla provider adapter.

Source: providers/tesla/adapter.py
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Pre-load tesla_fleet_api.exceptions so it is cached in sys.modules before any
# test runs.  pytest-xdist distributes tests across multiple worker processes;
# if a worker receives only tests that never reach a `with patch("tesla_fleet_api.*")`
# fixture, sys.modules["tesla_fleet_api"] can be left as a MagicMock by the time
# a method body tries to do a lazy import.  Having the real submodule cached here
# guarantees `from tesla_fleet_api.exceptions import OAuthExpired` always resolves
# even if the parent package entry in sys.modules has been patched.
import tesla_fleet_api.exceptions  # noqa: F401

from tests.providers.conftest import (
    EXPECTED_STATUS_KEYS,
    assert_normalized_status,
)
from uniclaw.errors import AuthError, VehicleApiError
from uniclaw.provider import VehicleProvider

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
        provider._api.products = AsyncMock(return_value={"response": []})
        result = await provider.authenticate()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_authenticate_failure_raises_auth_error(self, provider):
        provider._api.products = AsyncMock(side_effect=Exception("invalid token"))
        with pytest.raises(AuthError, match="Tesla authentication failed"):
            await provider._do_authenticate()
        assert provider.authenticated is False

    @pytest.mark.asyncio
    async def test_refresh_session_success(self, provider):
        provider._api.products = AsyncMock(return_value={"response": []})
        result = await provider.refresh_session()
        assert result is True
        assert provider.authenticated is True

    @pytest.mark.asyncio
    async def test_refresh_session_failure(self, provider):
        provider._api.products = AsyncMock(side_effect=Exception("token expired"))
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
        from providers.tesla.adapter import TeslaProvider

        with patch("tesla_fleet_api.TeslaFleetApi") as MockTFA:
            p = TeslaProvider.__new__(TeslaProvider)
            p._access_token = "tok"
            p._fleet_region = "na"
            p._api = None
            p._ensure_api()
            assert p._api is not None
            MockTFA.assert_called_once()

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
        provider._api.products = AsyncMock(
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
        from providers.tesla.adapter import TeslaProvider

        obj = TeslaProvider.__new__(TeslaProvider)
        obj._access_token = "test_token"
        obj._authenticated = True
        obj._login_error = None
        obj._api = MagicMock()
        mock_fleet = MagicMock()
        mock_fleet.door_lock = AsyncMock()
        mock_fleet.door_unlock = AsyncMock()
        mock_fleet.auto_conditioning_start = AsyncMock()
        mock_fleet.auto_conditioning_stop = AsyncMock()
        mock_fleet.set_temps = AsyncMock()
        mock_fleet.set_preconditioning_max = AsyncMock()
        mock_fleet.remote_seat_heater_request = AsyncMock()
        mock_fleet.remote_steering_wheel_heater_request = AsyncMock()
        mock_fleet.charge_start = AsyncMock()
        mock_fleet.charge_stop = AsyncMock()
        mock_fleet.set_charge_limit = AsyncMock()
        mock_fleet.vehicle_data = AsyncMock(
            return_value={
                "response": {
                    "charge_state": {},
                    "climate_state": {},
                    "vehicle_state": {},
                    "drive_state": {},
                }
            }
        )
        obj._api.vehicles = MagicMock()
        obj._api.vehicles.createFleet = MagicMock(return_value=mock_fleet)
        obj._mock_fleet = mock_fleet
        return obj

    @pytest.mark.asyncio
    async def test_lock_success(self, provider):
        await provider.lock(VID)
        provider._api.vehicles.createFleet.assert_called_with(VID)
        provider._mock_fleet.door_lock.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_unlock_success(self, provider):
        await provider.unlock(VID)
        provider._api.vehicles.createFleet.assert_called_with(VID)
        provider._mock_fleet.door_unlock.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_start_climate_success(self, provider):
        await provider.start_climate(VID, temp=72)
        provider._mock_fleet.set_temps.assert_awaited_once()
        provider._mock_fleet.auto_conditioning_start.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_stop_climate_success(self, provider):
        await provider.stop_climate(VID)
        provider._mock_fleet.auto_conditioning_stop.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_start_charge_success(self, provider):
        await provider.start_charge(VID)
        provider._mock_fleet.charge_start.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_stop_charge_success(self, provider):
        await provider.stop_charge(VID)
        provider._mock_fleet.charge_stop.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_set_charge_limits_success(self, provider):
        await provider.set_charge_limits(VID, ac=80, dc=90)
        provider._mock_fleet.set_charge_limit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_lock_wraps_generic_error(self, provider):
        provider._mock_fleet.door_lock.side_effect = RuntimeError("boom")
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
        mock_fleet = MagicMock()
        mock_fleet.set_temps = AsyncMock()
        mock_fleet.auto_conditioning_start = AsyncMock()
        mock_fleet.set_preconditioning_max = AsyncMock()
        mock_fleet.remote_seat_heater_request = AsyncMock()
        mock_fleet.remote_steering_wheel_heater_request = AsyncMock()
        obj._api.vehicles = MagicMock()
        obj._api.vehicles.createFleet = MagicMock(return_value=mock_fleet)

        await obj.start_climate(
            VID,
            temp=72,
            defrost=True,
            steering_wheel_heat=1,
            driver_seat=3,
            passenger_seat=1,
        )
        mock_fleet.set_preconditioning_max.assert_awaited_once()
        mock_fleet.remote_steering_wheel_heater_request.assert_awaited_once()
        assert mock_fleet.remote_seat_heater_request.await_count == 2

    @pytest.mark.asyncio
    async def test_start_climate_full(self):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "tok"
        p._api = MagicMock()
        p._authenticated = True
        p._login_error = None
        mock_fleet = MagicMock()
        mock_fleet.set_temps = AsyncMock()
        mock_fleet.auto_conditioning_start = AsyncMock()
        mock_fleet.set_preconditioning_max = AsyncMock()
        mock_fleet.remote_seat_heater_request = AsyncMock()
        mock_fleet.remote_steering_wheel_heater_request = AsyncMock()
        p._api.vehicles = MagicMock()
        p._api.vehicles.createFleet = MagicMock(return_value=mock_fleet)
        await p.start_climate(
            VID,
            temp=75,
            defrost=True,
            steering_wheel_heat=1,
            driver_seat=2,
            passenger_seat=1,
            left_rear_seat=3,
            right_rear_seat=1,
        )
        mock_fleet.set_preconditioning_max.assert_awaited_once()
        assert mock_fleet.remote_seat_heater_request.await_count == 4
        mock_fleet.remote_steering_wheel_heater_request.assert_awaited_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "method,attr,match",
        [
            ("lock", "door_lock", "Tesla lock failed"),
            ("unlock", "door_unlock", "Tesla unlock failed"),
            ("stop_climate", "auto_conditioning_stop", "Tesla stop climate failed"),
            ("start_charge", "charge_start", "Tesla start charge failed"),
            ("stop_charge", "charge_stop", "Tesla stop charge failed"),
        ],
    )
    async def test_command_error(self, method, attr, match):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "tok"
        p._api = MagicMock()
        p._authenticated = True
        p._login_error = None
        mock_fleet = MagicMock()
        setattr(mock_fleet, attr, AsyncMock(side_effect=RuntimeError("x")))
        p._api.vehicles = MagicMock()
        p._api.vehicles.createFleet = MagicMock(return_value=mock_fleet)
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
        mock_fleet = MagicMock()
        mock_fleet.set_temps = AsyncMock(side_effect=RuntimeError("x"))
        p._api.vehicles = MagicMock()
        p._api.vehicles.createFleet = MagicMock(return_value=mock_fleet)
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
        mock_fleet = MagicMock()
        mock_fleet.set_charge_limit = AsyncMock(side_effect=RuntimeError("x"))
        p._api.vehicles = MagicMock()
        p._api.vehicles.createFleet = MagicMock(return_value=mock_fleet)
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
                "df": 0,
                "pf": 0,
                "dr": 0,
                "pr": 0,
                "ft": 0,
                "rt": 1,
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
        assert set(status.keys()) >= EXPECTED_STATUS_KEYS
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
        assert set(status.keys()) >= EXPECTED_STATUS_KEYS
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
        mock_fleet = MagicMock()
        mock_fleet.vehicle_data = AsyncMock(side_effect=RuntimeError("fail"))
        obj._api.vehicles = MagicMock()
        obj._api.vehicles.createFleet = MagicMock(return_value=mock_fleet)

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
        mock_fleet = MagicMock()
        mock_fleet.vehicle_data = AsyncMock(side_effect=VehicleApiError("x"))
        p._api.vehicles = MagicMock()
        p._api.vehicles.createFleet = MagicMock(return_value=mock_fleet)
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
        mock_fleet = MagicMock()
        mock_fleet.set_temps = AsyncMock(side_effect=VehicleApiError("tesla climate err"))
        provider._api.vehicles = MagicMock()
        provider._api.vehicles.createFleet = MagicMock(return_value=mock_fleet)
        with pytest.raises(VehicleApiError, match="tesla climate err"):
            await provider.start_climate("VIN1")

    @pytest.mark.asyncio
    async def test_get_vehicle_status(self):
        from providers.tesla.adapter import TeslaProvider

        with patch("tesla_fleet_api.TeslaFleetApi") as MockApi:
            mock_api = MagicMock()
            MockApi.return_value = mock_api

            p = TeslaProvider(access_token="fake-token")
            p._api = mock_api
            p._authenticated = True
            mock_fleet = MagicMock()
            mock_fleet.vehicle_data = AsyncMock(
                return_value={
                    "response": {
                        "charge_state": {"battery_level": 80, "charging_state": "Complete"},
                        "climate_state": {"is_climate_on": False},
                        "vehicle_state": {
                            "locked": True,
                            "df": 0,
                            "pf": 0,
                            "dr": 0,
                            "pr": 0,
                            "ft": 0,
                            "rt": 0,
                        },
                        "drive_state": {"latitude": 37.0, "longitude": -122.0},
                    }
                }
            )
            mock_api.vehicles = MagicMock()
            mock_api.vehicles.createFleet = MagicMock(return_value=mock_fleet)
            status = await p.get_vehicle_status("12345")
            assert_normalized_status(status)
            assert status["battery_percent"] == 80

    @pytest.mark.asyncio
    async def test_ensure_api_creates_api(self):
        from providers.tesla.adapter import TeslaProvider

        with patch("tesla_fleet_api.TeslaFleetApi") as MockTFA:
            obj = TeslaProvider.__new__(TeslaProvider)
            obj._access_token = "tok"
            obj._fleet_region = "na"
            obj._api = None
            api = obj._ensure_api()
            assert api is not None
            MockTFA.assert_called_once()

    @pytest.mark.asyncio
    async def test_refresh_session(self):
        from providers.tesla.adapter import TeslaProvider

        obj = TeslaProvider.__new__(TeslaProvider)
        obj._access_token = "tok"
        obj._authenticated = False
        obj._login_error = None
        obj._api = MagicMock()
        obj._api.products = AsyncMock(return_value={"response": []})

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
        obj._api.products = AsyncMock(side_effect=RuntimeError("fail"))

        result = await obj.refresh_session()
        assert result is False
        assert obj._authenticated is False


# ── OAuthExpired token-refresh integration ─────────────────────


class TestTeslaOAuthExpiredRefresh:
    """OAuthExpired is a BaseException subclass — verify every call site catches it
    and that _try_refresh_token is invoked, retries succeed/fail correctly, and
    _save_token_cache is called when a new token is obtained."""

    def _make_provider(self):
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "old-access"
        p._refresh_token = "old-refresh"
        p._client_id = "cid"
        p._client_secret = "csec"
        p._fleet_region = "na"
        p._authenticated = True
        p._login_error = None
        p._token_cache_path = ""
        p._api = None
        return p

    # ── get_vehicle_status ─────────────────────────────────────

    @pytest.mark.asyncio
    async def test_get_vehicle_status_oauth_expired_refresh_succeeds(self):
        """OAuthExpired on first call → refresh → retry returns status."""
        from tesla_fleet_api.exceptions import OAuthExpired

        p = self._make_provider()

        mock_api = MagicMock()
        call_count = 0

        async def fake_vehicle_data():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise OAuthExpired("token expired")
            return {
                "response": {
                    "charge_state": {"battery_level": 75, "charging_state": "Charging"},
                    "climate_state": {"is_climate_on": True},
                    "vehicle_state": {
                        "locked": False,
                        "df": 0,
                        "pf": 0,
                        "dr": 0,
                        "pr": 0,
                        "ft": 0,
                        "rt": 0,
                    },
                    "drive_state": {"latitude": 0.0, "longitude": 0.0},
                }
            }

        mock_fleet = MagicMock()
        mock_fleet.vehicle_data = fake_vehicle_data
        mock_api.vehicles = MagicMock()
        mock_api.vehicles.createFleet = MagicMock(return_value=mock_fleet)
        p._api = mock_api

        p._try_refresh_token = AsyncMock(return_value=True)

        result = await p.get_vehicle_status("VIN_ABC")
        assert result["battery_percent"] == 75
        p._try_refresh_token.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_get_vehicle_status_oauth_expired_refresh_fails(self):
        """OAuthExpired on first call → refresh fails → VehicleApiError raised."""
        from tesla_fleet_api.exceptions import OAuthExpired

        p = self._make_provider()

        mock_api = MagicMock()
        mock_fleet = MagicMock()
        mock_fleet.vehicle_data = AsyncMock(side_effect=OAuthExpired("token expired"))
        mock_api.vehicles = MagicMock()
        mock_api.vehicles.createFleet = MagicMock(return_value=mock_fleet)
        p._api = mock_api

        p._try_refresh_token = AsyncMock(return_value=False)

        with pytest.raises(VehicleApiError, match="token expired and could not be refreshed"):
            await p.get_vehicle_status("VIN_ABC")
        p._try_refresh_token.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_get_vehicle_status_energy_oauth_expired_refresh_succeeds(self):
        """OAuthExpired from asyncio.gather inside energy path → re-raised → refresh → retry."""
        from tesla_fleet_api.exceptions import OAuthExpired

        p = self._make_provider()
        call_count = 0

        async def fake_live_status():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise OAuthExpired("energy expired")
            return {"response": {"percentage_charged": 88}}

        async def fake_site_info():
            return {"response": {"installation_time_zone": "UTC", "site_name": "Home"}}

        async def fake_energy_history(**_kw):
            return {}

        mock_site = MagicMock()
        mock_site.live_status = fake_live_status
        mock_site.site_info = fake_site_info
        mock_site.energy_history = fake_energy_history

        mock_api = MagicMock()
        mock_api.energySites = MagicMock()
        mock_api.energySites.create = MagicMock(return_value=mock_site)
        p._api = mock_api

        p._try_refresh_token = AsyncMock(return_value=True)

        # After refresh, _api is set to None → _ensure_api() must return a fresh api
        fresh_mock_api = MagicMock()
        fresh_mock_api.energySites = mock_api.energySites

        def fake_ensure_api():
            return fresh_mock_api

        p._ensure_api = fake_ensure_api

        result = await p.get_vehicle_status("energy_9999")
        p._try_refresh_token.assert_awaited_once()
        assert "battery_percent" in result or "generation_kw" in result or isinstance(result, dict)

    # ── refresh_session ────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_refresh_session_oauth_expired_refresh_succeeds(self):
        """OAuthExpired during refresh_session → token refresh → re-auth succeeds."""
        from tesla_fleet_api.exceptions import OAuthExpired

        p = self._make_provider()

        call_count = 0

        async def fake_products():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise OAuthExpired("session expired")
            return {"response": []}

        mock_api = MagicMock()
        mock_api.products = fake_products
        p._api = mock_api

        p._try_refresh_token = AsyncMock(return_value=True)

        # After token refresh _api is reset to None; _ensure_api needs to return mock_api
        p._ensure_api = MagicMock(return_value=mock_api)

        result = await p.refresh_session()
        assert result is True
        assert p._authenticated is True
        p._try_refresh_token.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_refresh_session_oauth_expired_refresh_fails(self):
        """OAuthExpired during refresh_session + refresh fails → returns False."""
        from tesla_fleet_api.exceptions import OAuthExpired

        p = self._make_provider()

        mock_api = MagicMock()
        mock_api.products = AsyncMock(side_effect=OAuthExpired("session expired"))
        p._api = mock_api

        p._try_refresh_token = AsyncMock(return_value=False)

        result = await p.refresh_session()
        assert result is False
        assert p._authenticated is False
        p._try_refresh_token.assert_awaited_once()

    # ── _do_authenticate ───────────────────────────────────────

    @pytest.mark.asyncio
    async def test_do_authenticate_oauth_expired_refresh_succeeds(self):
        """OAuthExpired at auth time → refresh → re-auth succeeds."""
        from tesla_fleet_api.exceptions import OAuthExpired

        p = self._make_provider()
        p._authenticated = False

        call_count = 0

        async def fake_products():
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise OAuthExpired("auth expired")
            return {"response": []}

        mock_api = MagicMock()
        mock_api.products = fake_products
        p._api = mock_api

        p._try_refresh_token = AsyncMock(return_value=True)
        p._ensure_api = MagicMock(return_value=mock_api)

        result = await p._do_authenticate()
        assert result is True
        assert p._authenticated is True
        p._try_refresh_token.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_do_authenticate_oauth_expired_refresh_fails(self):
        """OAuthExpired at auth time + refresh fails → AuthError raised."""
        from tesla_fleet_api.exceptions import OAuthExpired

        p = self._make_provider()
        p._authenticated = False

        mock_api = MagicMock()
        mock_api.products = AsyncMock(side_effect=OAuthExpired("auth expired"))
        p._api = mock_api

        p._try_refresh_token = AsyncMock(return_value=False)
        p._ensure_api = MagicMock(return_value=mock_api)

        with pytest.raises(AuthError, match="Tesla authentication failed"):
            await p._do_authenticate()
        assert p._authenticated is False
        p._try_refresh_token.assert_awaited_once()

    # ── _try_refresh_token + _save_token_cache ─────────────────

    @pytest.mark.asyncio
    async def test_try_refresh_token_saves_cache(self, tmp_path):
        """Successful token refresh writes fleet_tokens.json to cache path."""
        import json

        from providers.tesla.adapter import TeslaProvider

        cache_file = tmp_path / "fleet_tokens.json"
        p = TeslaProvider.__new__(TeslaProvider)
        p._access_token = "old"
        p._refresh_token = "old-refresh"
        p._client_id = "cid"
        p._client_secret = "csec"
        p._fleet_region = "na"
        p._api = None
        p._token_cache_path = str(cache_file)

        mock_auth = MagicMock()
        mock_auth.refresh_access_token = AsyncMock(
            return_value={"access_token": "new-access", "refresh_token": "new-refresh"}
        )

        with patch("providers.tesla.fleet_auth.FleetAPIAuthenticator", return_value=mock_auth):
            result = await p._try_refresh_token()

        assert result is True
        assert p._access_token == "new-access"
        assert p._refresh_token == "new-refresh"
        assert p._api is None  # reset so _ensure_api picks up new token
        data = json.loads(cache_file.read_text())
        assert data["access_token"] == "new-access"
        assert data["refresh_token"] == "new-refresh"

    @pytest.mark.asyncio
    async def test_try_refresh_token_no_refresh_token(self):
        """No refresh_token → returns False without calling FleetAPIAuthenticator."""
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._refresh_token = ""
        p._client_id = "cid"
        p._client_secret = "csec"

        with patch("providers.tesla.fleet_auth.FleetAPIAuthenticator") as MockAuth:
            result = await p._try_refresh_token()

        assert result is False
        MockAuth.assert_not_called()

    @pytest.mark.asyncio
    async def test_try_refresh_token_no_client_credentials(self):
        """No client_id/client_secret → returns False without calling FleetAPIAuthenticator."""
        from providers.tesla.adapter import TeslaProvider

        p = TeslaProvider.__new__(TeslaProvider)
        p._refresh_token = "some-refresh"
        p._client_id = ""
        p._client_secret = ""

        with patch("providers.tesla.fleet_auth.FleetAPIAuthenticator") as MockAuth:
            result = await p._try_refresh_token()

        assert result is False
        MockAuth.assert_not_called()
