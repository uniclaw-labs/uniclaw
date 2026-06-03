"""Tests for the Google Home Action extension."""

import importlib
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio


# ── Sample data helpers (from test_google_home.py) ───────────────


def _sample_status():
    return {
        "battery_percent": 78,
        "ev_range_miles": 215.5,
        "is_charging": False,
        "is_plugged_in": True,
        "doors_locked": True,
        "climate_on": False,
        "climate_temp": 72,
    }


def _sample_vehicle():
    return {
        "id": "v1",
        "name": "Test EV9",
        "model": "EV9",
        "provider": "kia",
        "year": "2024",
    }


def _sample_vehicles():
    return [_sample_vehicle()]


# =========================================================================
# Response builder tests (from test_google_home.py)
# =========================================================================


class TestResponseBuilders:
    """Test the Google Home response template functions directly."""

    def test_sync_response(self):
        from extensions.google_home.src.responses import sync_response

        devices = [{"id": "v1", "type": "action.devices.types.VEHICLE"}]
        result = sync_response("req-1", devices)
        assert result["requestId"] == "req-1"
        assert result["payload"]["agentUserId"] == "uniclaw-user"
        assert result["payload"]["devices"] == devices

    def test_query_response(self):
        from extensions.google_home.src.responses import query_response

        device_states = {"v1": {"online": True, "isLocked": True}}
        result = query_response("req-2", device_states)
        assert result["requestId"] == "req-2"
        assert result["payload"]["devices"]["v1"]["online"] is True
        assert result["payload"]["devices"]["v1"]["isLocked"] is True

    def test_execute_response(self):
        from extensions.google_home.src.responses import execute_response

        commands = [{"ids": ["v1"], "status": "SUCCESS", "states": {"isLocked": True}}]
        result = execute_response("req-3", commands)
        assert result["requestId"] == "req-3"
        assert result["payload"]["commands"] == commands

    def test_disconnect_response(self):
        from extensions.google_home.src.responses import disconnect_response

        result = disconnect_response("req-4")
        assert result["requestId"] == "req-4"
        assert "payload" not in result

    def test_error_response_default(self):
        from extensions.google_home.src.responses import error_response

        result = error_response("req-5")
        assert result["requestId"] == "req-5"
        assert result["payload"]["errorCode"] == "transientError"

    def test_error_response_custom_code(self):
        from extensions.google_home.src.responses import error_response

        result = error_response("req-6", "protocolError")
        assert result["payload"]["errorCode"] == "protocolError"


# =========================================================================
# VehicleApiClient tests (from test_google_home.py)
# =========================================================================


class TestVehicleApiClient:
    """Test the Google Home VehicleApiClient with mocked aiohttp sessions."""

    @pytest.fixture
    def mock_session(self):
        session = MagicMock()
        session.closed = False
        return session

    def _make_response_ctx(self, json_data, status=200):
        resp = AsyncMock()
        resp.status = status
        resp.json = AsyncMock(return_value=json_data)
        resp.raise_for_status = MagicMock()

        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=resp)
        ctx.__aexit__ = AsyncMock(return_value=False)
        return ctx

    def _confirmed_post_responses(self):
        return [
            self._make_response_ctx({"intent_id": "intent-1", "policy": "owner_confirm"}),
            self._make_response_ctx({"confirm_token": "ct-1"}),
            self._make_response_ctx({"status": "ok"}),
        ]

    async def test_list_vehicles(self, mock_session):
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        vehicles_data = {"vehicles": _sample_vehicles()}
        mock_session.get = MagicMock(return_value=self._make_response_ctx(vehicles_data))

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.list_vehicles()
        assert len(result) == 1
        assert result[0]["id"] == "v1"

    async def test_get_status(self, mock_session):
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        mock_session.get = MagicMock(return_value=self._make_response_ctx(_sample_status()))

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.get_status("v1")
        assert result["battery_percent"] == 78
        assert result["doors_locked"] is True

    async def test_lock(self, mock_session):
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(side_effect=self._confirmed_post_responses())

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.lock("v1")
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/lock" in call_args[0][0]

    async def test_unlock(self, mock_session):
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(side_effect=self._confirmed_post_responses())

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.unlock("v1")
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/unlock" in call_args[0][0]

    async def test_start_climate(self, mock_session):
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(side_effect=self._confirmed_post_responses())

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.start_climate("v1", temp=75)
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/climate/start" in call_args[0][0]
        assert call_args[1]["json"]["temp"] == 75

    async def test_stop_climate(self, mock_session):
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(side_effect=self._confirmed_post_responses())

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.stop_climate("v1")
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/climate/stop" in call_args[0][0]

    async def test_start_charge(self, mock_session):
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(side_effect=self._confirmed_post_responses())

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.start_charge("v1")
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/charge/start" in call_args[0][0]

    async def test_stop_charge(self, mock_session):
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(side_effect=self._confirmed_post_responses())

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.stop_charge("v1")
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/charge/stop" in call_args[0][0]

    async def test_ensure_session_creates_new(self):
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        client = VehicleApiClient()
        assert client._session is None

        with patch("extensions.google_home.src.vehicle_api.aiohttp.ClientSession") as mock_cls:
            mock_instance = MagicMock()
            mock_instance.closed = False
            mock_cls.return_value = mock_instance

            session = await client._ensure_session()
            assert session is mock_instance
            mock_cls.assert_called_once()

    async def test_close_session(self):
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        client = VehicleApiClient()
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.close = AsyncMock()
        client._session = mock_session

        await client.close()
        mock_session.close.assert_called_once()


# =========================================================================
# Trait handler tests (from test_google_home.py)
# =========================================================================


class TestTraitHandlers:
    """Test the Google Home trait handler functions."""

    def test_vehicle_to_device(self):
        from extensions.google_home.src.traits import vehicle_to_device

        vehicle = _sample_vehicle()
        device = vehicle_to_device(vehicle)

        assert device["id"] == "v1"
        assert device["type"] == "action.devices.types.VEHICLE"
        assert "action.devices.traits.LockUnlock" in device["traits"]
        assert "action.devices.traits.TemperatureSetting" in device["traits"]
        assert "action.devices.traits.EnergyStorage" in device["traits"]
        assert "action.devices.traits.OnOff" in device["traits"]
        assert device["name"]["name"] == "Test EV9"
        expected_default = [f"{vehicle['provider'].capitalize()} {vehicle['model']}"]
        assert device["name"]["defaultNames"] == expected_default
        assert "Test EV9" in device["name"]["nicknames"]
        assert device["willReportState"] is False
        assert device["deviceInfo"]["manufacturer"] == "Kia"
        assert device["deviceInfo"]["model"] == "EV9 2024"
        assert device["attributes"]["thermostatTemperatureUnit"] == "F"
        assert device["attributes"]["isRechargeable"] is True

    def test_vehicle_to_device_minimal(self):
        from extensions.google_home.src.traits import vehicle_to_device

        vehicle = {"id": "v2"}
        device = vehicle_to_device(vehicle)

        assert device["id"] == "v2"
        assert device["name"]["name"] == "Car"
        assert device["deviceInfo"]["manufacturer"] == "Unknown"

    async def test_handle_query_success(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.get_status = AsyncMock(return_value=_sample_status())

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_query("v1")

        assert result["online"] is True
        assert result["status"] == "SUCCESS"
        # LockUnlock
        assert result["isLocked"] is True
        assert result["isJammed"] is False
        # EnergyStorage
        assert result["descriptiveCapacityRemaining"] == "MEDIUM"
        assert result["capacityRemaining"][0]["rawValue"] == 78
        assert result["capacityRemaining"][0]["unit"] == "PERCENTAGE"
        assert result["capacityRemaining"][1]["rawValue"] == 215.5
        assert result["capacityRemaining"][1]["unit"] == "MILES"
        assert result["isCharging"] is False
        assert result["isPluggedIn"] is True
        # TemperatureSetting
        assert result["thermostatMode"] == "off"
        assert result["on"] is False
        # Vehicle API returns 72 deg F, trait handler converts both to Celsius
        expected_c = round((72 - 32) * 5 / 9, 1)
        assert result["thermostatTemperatureAmbient"] == expected_c
        assert result["thermostatTemperatureSetpoint"] == expected_c
        mock_api.get_status.assert_called_once_with("v1")

    async def test_handle_query_high_battery(self):
        from extensions.google_home.src import traits

        status = _sample_status()
        status["battery_percent"] = 95
        mock_api = AsyncMock()
        mock_api.get_status = AsyncMock(return_value=status)

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_query("v1")

        assert result["descriptiveCapacityRemaining"] == "FULL"

    async def test_handle_query_low_battery(self):
        from extensions.google_home.src import traits

        status = _sample_status()
        status["battery_percent"] = 15
        mock_api = AsyncMock()
        mock_api.get_status = AsyncMock(return_value=status)

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_query("v1")

        assert result["descriptiveCapacityRemaining"] == "LOW"

    async def test_handle_query_climate_on(self):
        from extensions.google_home.src import traits

        status = _sample_status()
        status["climate_on"] = True
        mock_api = AsyncMock()
        mock_api.get_status = AsyncMock(return_value=status)

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_query("v1")

        assert result["on"] is True
        assert result["thermostatMode"] == "on"

    async def test_handle_query_error(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.get_status = AsyncMock(side_effect=Exception("Connection refused"))

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_query("v1")

        assert result["online"] is False
        assert result["status"] == "ERROR"
        assert result["errorCode"] == "transientError"

    # ── handle_execute tests ──────────────────────────────────────

    async def test_handle_execute_lock(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.lock = AsyncMock(return_value={"status": "ok"})

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1", "action.devices.commands.LockUnlock", {"lock": True}
            )

        assert result["status"] == "SUCCESS"
        assert result["states"]["isLocked"] is True
        mock_api.lock.assert_called_once_with("v1")

    async def test_handle_execute_unlock(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.unlock = AsyncMock(return_value={"status": "ok"})

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1", "action.devices.commands.LockUnlock", {"lock": False}
            )

        assert result["status"] == "SUCCESS"
        assert result["states"]["isLocked"] is False
        mock_api.unlock.assert_called_once_with("v1")

    async def test_handle_execute_onoff_on(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.start_climate = AsyncMock(return_value={"status": "ok"})

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1", "action.devices.commands.OnOff", {"on": True}
            )

        assert result["status"] == "SUCCESS"
        assert result["states"]["on"] is True
        mock_api.start_climate.assert_called_once_with("v1")

    async def test_handle_execute_onoff_off(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.stop_climate = AsyncMock(return_value={"status": "ok"})

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1", "action.devices.commands.OnOff", {"on": False}
            )

        assert result["status"] == "SUCCESS"
        assert result["states"]["on"] is False
        mock_api.stop_climate.assert_called_once_with("v1")

    async def test_handle_execute_thermostat_setpoint(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.start_climate = AsyncMock(return_value={"status": "ok"})

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1",
                "action.devices.commands.ThermostatTemperatureSetpoint",
                {"thermostatTemperatureSetpoint": 22},
            )

        assert result["status"] == "SUCCESS"
        assert result["states"]["thermostatTemperatureSetpoint"] == 22
        assert result["states"]["thermostatMode"] == "on"
        assert result["states"]["on"] is True
        # 22C -> 71.6F -> int 71
        mock_api.start_climate.assert_called_once_with("v1", temp=71)

    async def test_handle_execute_thermostat_set_mode_off(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.stop_climate = AsyncMock(return_value={"status": "ok"})

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1",
                "action.devices.commands.ThermostatSetMode",
                {"thermostatMode": "off"},
            )

        assert result["status"] == "SUCCESS"
        assert result["states"]["thermostatMode"] == "off"
        assert result["states"]["on"] is False
        mock_api.stop_climate.assert_called_once_with("v1")

    async def test_handle_execute_thermostat_set_mode_heat(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.start_climate = AsyncMock(return_value={"status": "ok"})

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1",
                "action.devices.commands.ThermostatSetMode",
                {"thermostatMode": "heat"},
            )

        assert result["status"] == "SUCCESS"
        assert result["states"]["thermostatMode"] == "heat"
        assert result["states"]["on"] is True
        mock_api.start_climate.assert_called_once_with("v1")

    async def test_handle_execute_charge_start(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.start_charge = AsyncMock(return_value={"status": "ok"})

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1", "action.devices.commands.Charge", {"charge": True}
            )

        assert result["status"] == "SUCCESS"
        assert result["states"]["isCharging"] is True
        mock_api.start_charge.assert_called_once_with("v1")

    async def test_handle_execute_charge_stop(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.stop_charge = AsyncMock(return_value={"status": "ok"})

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1", "action.devices.commands.Charge", {"charge": False}
            )

        assert result["status"] == "SUCCESS"
        assert result["states"]["isCharging"] is False
        mock_api.stop_charge.assert_called_once_with("v1")

    async def test_handle_execute_unsupported_command(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1", "action.devices.commands.SomeUnsupportedCommand", {}
            )

        assert result["status"] == "ERROR"
        assert result["errorCode"] == "functionNotSupported"

    async def test_handle_execute_api_error(self):
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.lock = AsyncMock(side_effect=Exception("Connection error"))

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1", "action.devices.commands.LockUnlock", {"lock": True}
            )

        assert result["status"] == "ERROR"
        assert result["errorCode"] == "transientError"


# =========================================================================
# FastAPI fulfillment endpoint tests (from test_google_home.py)
# =========================================================================


class TestGoogleHomeFulfillment:
    """Test the Google Home fulfillment endpoint by posting Smart Home request JSON."""

    @pytest.fixture
    async def gh_client(self):
        """Create an HTTP test client for the Google Home app.

        Sets DEV_MODE=true so the /fulfillment/dev endpoint is registered
        (skips OAuth token verification, suitable for testing).
        """
        old_dev_mode = os.environ.get("DEV_MODE")
        os.environ["DEV_MODE"] = "true"
        try:
            import extensions.google_home.src.main as gh_main_mod

            importlib.reload(gh_main_mod)
            app = gh_main_mod.app

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                yield client
        finally:
            if old_dev_mode is None:
                os.environ.pop("DEV_MODE", None)
            else:
                os.environ["DEV_MODE"] = old_dev_mode

    async def test_health_endpoint(self, gh_client):
        resp = await gh_client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["service"] == "google-home-action"

    async def test_sync_intent(self, gh_client):
        """SYNC intent should call list_vehicles and return devices."""
        from extensions.google_home.src import main as gh_main

        mock_api = AsyncMock()
        mock_api.list_vehicles = AsyncMock(return_value=_sample_vehicles())

        with patch.object(gh_main, "api_client", mock_api):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-sync-1",
                    "inputs": [{"intent": "action.devices.SYNC"}],
                },
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["requestId"] == "req-sync-1"
        assert data["payload"]["agentUserId"] == "uniclaw-user"
        devices = data["payload"]["devices"]
        assert len(devices) == 1
        assert devices[0]["id"] == "v1"
        assert devices[0]["type"] == "action.devices.types.VEHICLE"
        assert "action.devices.traits.LockUnlock" in devices[0]["traits"]
        mock_api.list_vehicles.assert_called_once()

    async def test_sync_intent_api_error(self, gh_client):
        """SYNC intent should return error response on API failure."""
        from extensions.google_home.src import main as gh_main

        mock_api = AsyncMock()
        mock_api.list_vehicles = AsyncMock(side_effect=Exception("API down"))

        with patch.object(gh_main, "api_client", mock_api):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-sync-err",
                    "inputs": [{"intent": "action.devices.SYNC"}],
                },
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["requestId"] == "req-sync-err"
        assert data["payload"]["errorCode"] == "transientError"

    async def test_query_intent(self, gh_client):
        """QUERY intent should call get_status and return device states."""
        from extensions.google_home.src import main as gh_main
        from extensions.google_home.src import traits

        mock_main_api = AsyncMock()
        mock_traits_api = AsyncMock()
        mock_traits_api.get_status = AsyncMock(return_value=_sample_status())

        with (
            patch.object(gh_main, "api_client", mock_main_api),
            patch.object(traits, "api_client", mock_traits_api),
        ):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-query-1",
                    "inputs": [
                        {
                            "intent": "action.devices.QUERY",
                            "payload": {
                                "devices": [{"id": "v1"}],
                            },
                        }
                    ],
                },
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["requestId"] == "req-query-1"
        device_state = data["payload"]["devices"]["v1"]
        assert device_state["online"] is True
        assert device_state["isLocked"] is True
        assert device_state["isCharging"] is False
        assert device_state["isPluggedIn"] is True
        assert device_state["thermostatMode"] == "off"
        assert device_state["on"] is False
        # Verify battery capacity
        capacity = device_state["capacityRemaining"]
        assert capacity[0]["rawValue"] == 78
        assert capacity[0]["unit"] == "PERCENTAGE"
        mock_traits_api.get_status.assert_called_once_with("v1")

    async def test_query_intent_multiple_devices(self, gh_client):
        """QUERY intent should handle multiple devices."""
        from extensions.google_home.src import main as gh_main
        from extensions.google_home.src import traits

        status_v1 = _sample_status()
        status_v2 = _sample_status()
        status_v2["battery_percent"] = 45
        status_v2["doors_locked"] = False

        mock_traits_api = AsyncMock()
        mock_traits_api.get_status = AsyncMock(side_effect=[status_v1, status_v2])

        with (
            patch.object(gh_main, "api_client", AsyncMock()),
            patch.object(traits, "api_client", mock_traits_api),
        ):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-query-2",
                    "inputs": [
                        {
                            "intent": "action.devices.QUERY",
                            "payload": {
                                "devices": [{"id": "v1"}, {"id": "v2"}],
                            },
                        }
                    ],
                },
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["payload"]["devices"]["v1"]["isLocked"] is True
        assert data["payload"]["devices"]["v2"]["isLocked"] is False

    async def test_execute_intent_lock(self, gh_client):
        """EXECUTE intent with LockUnlock command should lock the vehicle."""
        from extensions.google_home.src import main as gh_main
        from extensions.google_home.src import traits

        mock_traits_api = AsyncMock()
        mock_traits_api.lock = AsyncMock(return_value={"status": "ok"})

        with (
            patch.object(gh_main, "api_client", AsyncMock()),
            patch.object(traits, "api_client", mock_traits_api),
        ):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-exec-1",
                    "inputs": [
                        {
                            "intent": "action.devices.EXECUTE",
                            "payload": {
                                "commands": [
                                    {
                                        "devices": [{"id": "v1"}],
                                        "execution": [
                                            {
                                                "command": "action.devices.commands.LockUnlock",
                                                "params": {"lock": True},
                                            }
                                        ],
                                    }
                                ],
                            },
                        }
                    ],
                },
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["requestId"] == "req-exec-1"
        commands = data["payload"]["commands"]
        assert len(commands) == 1
        assert commands[0]["status"] == "SUCCESS"
        assert commands[0]["ids"] == ["v1"]
        assert commands[0]["states"]["isLocked"] is True
        mock_traits_api.lock.assert_called_once_with("v1")

    async def test_execute_intent_unlock(self, gh_client):
        """EXECUTE intent with LockUnlock (lock=false) should unlock the vehicle."""
        from extensions.google_home.src import main as gh_main
        from extensions.google_home.src import traits

        mock_traits_api = AsyncMock()
        mock_traits_api.unlock = AsyncMock(return_value={"status": "ok"})

        with (
            patch.object(gh_main, "api_client", AsyncMock()),
            patch.object(traits, "api_client", mock_traits_api),
        ):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-exec-2",
                    "inputs": [
                        {
                            "intent": "action.devices.EXECUTE",
                            "payload": {
                                "commands": [
                                    {
                                        "devices": [{"id": "v1"}],
                                        "execution": [
                                            {
                                                "command": "action.devices.commands.LockUnlock",
                                                "params": {"lock": False},
                                            }
                                        ],
                                    }
                                ],
                            },
                        }
                    ],
                },
            )

        assert resp.status_code == 200
        commands = resp.json()["payload"]["commands"]
        assert commands[0]["status"] == "SUCCESS"
        assert commands[0]["states"]["isLocked"] is False
        mock_traits_api.unlock.assert_called_once_with("v1")

    async def test_execute_intent_climate_on(self, gh_client):
        """EXECUTE intent with OnOff (on=true) should start climate."""
        from extensions.google_home.src import main as gh_main
        from extensions.google_home.src import traits

        mock_traits_api = AsyncMock()
        mock_traits_api.start_climate = AsyncMock(return_value={"status": "ok"})

        with (
            patch.object(gh_main, "api_client", AsyncMock()),
            patch.object(traits, "api_client", mock_traits_api),
        ):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-exec-3",
                    "inputs": [
                        {
                            "intent": "action.devices.EXECUTE",
                            "payload": {
                                "commands": [
                                    {
                                        "devices": [{"id": "v1"}],
                                        "execution": [
                                            {
                                                "command": "action.devices.commands.OnOff",
                                                "params": {"on": True},
                                            }
                                        ],
                                    }
                                ],
                            },
                        }
                    ],
                },
            )

        assert resp.status_code == 200
        commands = resp.json()["payload"]["commands"]
        assert commands[0]["status"] == "SUCCESS"
        assert commands[0]["states"]["on"] is True
        mock_traits_api.start_climate.assert_called_once_with("v1")

    async def test_execute_intent_thermostat_setpoint(self, gh_client):
        """EXECUTE intent with ThermostatTemperatureSetpoint should set temp."""
        from extensions.google_home.src import main as gh_main
        from extensions.google_home.src import traits

        mock_traits_api = AsyncMock()
        mock_traits_api.start_climate = AsyncMock(return_value={"status": "ok"})

        with (
            patch.object(gh_main, "api_client", AsyncMock()),
            patch.object(traits, "api_client", mock_traits_api),
        ):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-exec-4",
                    "inputs": [
                        {
                            "intent": "action.devices.EXECUTE",
                            "payload": {
                                "commands": [
                                    {
                                        "devices": [{"id": "v1"}],
                                        "execution": [
                                            {
                                                "command": "action.devices.commands.ThermostatTemperatureSetpoint",
                                                "params": {"thermostatTemperatureSetpoint": 25},
                                            }
                                        ],
                                    }
                                ],
                            },
                        }
                    ],
                },
            )

        assert resp.status_code == 200
        commands = resp.json()["payload"]["commands"]
        assert commands[0]["status"] == "SUCCESS"
        assert commands[0]["states"]["thermostatTemperatureSetpoint"] == 25
        assert commands[0]["states"]["on"] is True
        # 25C -> 77F
        mock_traits_api.start_climate.assert_called_once_with("v1", temp=77)

    async def test_execute_intent_thermostat_set_mode(self, gh_client):
        """EXECUTE intent with ThermostatSetMode should set the mode."""
        from extensions.google_home.src import main as gh_main
        from extensions.google_home.src import traits

        mock_traits_api = AsyncMock()
        mock_traits_api.stop_climate = AsyncMock(return_value={"status": "ok"})

        with (
            patch.object(gh_main, "api_client", AsyncMock()),
            patch.object(traits, "api_client", mock_traits_api),
        ):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-exec-5",
                    "inputs": [
                        {
                            "intent": "action.devices.EXECUTE",
                            "payload": {
                                "commands": [
                                    {
                                        "devices": [{"id": "v1"}],
                                        "execution": [
                                            {
                                                "command": "action.devices.commands.ThermostatSetMode",
                                                "params": {"thermostatMode": "off"},
                                            }
                                        ],
                                    }
                                ],
                            },
                        }
                    ],
                },
            )

        assert resp.status_code == 200
        commands = resp.json()["payload"]["commands"]
        assert commands[0]["status"] == "SUCCESS"
        assert commands[0]["states"]["thermostatMode"] == "off"
        assert commands[0]["states"]["on"] is False
        mock_traits_api.stop_climate.assert_called_once_with("v1")

    async def test_execute_intent_charge(self, gh_client):
        """EXECUTE intent with Charge command should start charging."""
        from extensions.google_home.src import main as gh_main
        from extensions.google_home.src import traits

        mock_traits_api = AsyncMock()
        mock_traits_api.start_charge = AsyncMock(return_value={"status": "ok"})

        with (
            patch.object(gh_main, "api_client", AsyncMock()),
            patch.object(traits, "api_client", mock_traits_api),
        ):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-exec-6",
                    "inputs": [
                        {
                            "intent": "action.devices.EXECUTE",
                            "payload": {
                                "commands": [
                                    {
                                        "devices": [{"id": "v1"}],
                                        "execution": [
                                            {
                                                "command": "action.devices.commands.Charge",
                                                "params": {"charge": True},
                                            }
                                        ],
                                    }
                                ],
                            },
                        }
                    ],
                },
            )

        assert resp.status_code == 200
        commands = resp.json()["payload"]["commands"]
        assert commands[0]["status"] == "SUCCESS"
        assert commands[0]["states"]["isCharging"] is True
        mock_traits_api.start_charge.assert_called_once_with("v1")

    async def test_disconnect_intent(self, gh_client):
        """DISCONNECT intent should return an empty response."""
        resp = await gh_client.post(
            "/fulfillment/dev",
            json={
                "requestId": "req-disc-1",
                "inputs": [{"intent": "action.devices.DISCONNECT"}],
            },
        )

        assert resp.status_code == 200
        data = resp.json()
        assert data["requestId"] == "req-disc-1"
        # Disconnect response has no payload
        assert "payload" not in data

    async def test_unknown_intent(self, gh_client):
        """Unknown intent should return a protocolError."""
        resp = await gh_client.post(
            "/fulfillment/dev",
            json={
                "requestId": "req-unknown-1",
                "inputs": [{"intent": "action.devices.SOME_UNKNOWN"}],
            },
        )

        assert resp.status_code == 200
        data = resp.json()
        assert data["requestId"] == "req-unknown-1"
        assert data["payload"]["errorCode"] == "protocolError"

    async def test_empty_inputs(self, gh_client):
        """Empty inputs array should return a transientError."""
        resp = await gh_client.post(
            "/fulfillment/dev",
            json={
                "requestId": "req-empty-1",
                "inputs": [],
            },
        )

        assert resp.status_code == 200
        data = resp.json()
        assert data["requestId"] == "req-empty-1"
        assert data["payload"]["errorCode"] == "transientError"

    async def test_execute_intent_multiple_devices(self, gh_client):
        """EXECUTE intent should handle commands targeting multiple devices."""
        from extensions.google_home.src import main as gh_main
        from extensions.google_home.src import traits

        mock_traits_api = AsyncMock()
        mock_traits_api.lock = AsyncMock(return_value={"status": "ok"})

        with (
            patch.object(gh_main, "api_client", AsyncMock()),
            patch.object(traits, "api_client", mock_traits_api),
        ):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-exec-multi",
                    "inputs": [
                        {
                            "intent": "action.devices.EXECUTE",
                            "payload": {
                                "commands": [
                                    {
                                        "devices": [{"id": "v1"}, {"id": "v2"}],
                                        "execution": [
                                            {
                                                "command": "action.devices.commands.LockUnlock",
                                                "params": {"lock": True},
                                            }
                                        ],
                                    }
                                ],
                            },
                        }
                    ],
                },
            )

        assert resp.status_code == 200
        commands = resp.json()["payload"]["commands"]
        # Handler creates separate result entries per device
        assert len(commands) == 2
        assert commands[0]["ids"] == ["v1"]
        assert commands[0]["status"] == "SUCCESS"
        assert commands[1]["ids"] == ["v2"]
        assert commands[1]["status"] == "SUCCESS"
        assert mock_traits_api.lock.call_count == 2

    async def test_execute_intent_error_from_api(self, gh_client):
        """EXECUTE intent should return ERROR status when API call fails."""
        from extensions.google_home.src import main as gh_main
        from extensions.google_home.src import traits

        mock_traits_api = AsyncMock()
        mock_traits_api.lock = AsyncMock(side_effect=Exception("Network error"))

        with (
            patch.object(gh_main, "api_client", AsyncMock()),
            patch.object(traits, "api_client", mock_traits_api),
        ):
            resp = await gh_client.post(
                "/fulfillment/dev",
                json={
                    "requestId": "req-exec-err",
                    "inputs": [
                        {
                            "intent": "action.devices.EXECUTE",
                            "payload": {
                                "commands": [
                                    {
                                        "devices": [{"id": "v1"}],
                                        "execution": [
                                            {
                                                "command": "action.devices.commands.LockUnlock",
                                                "params": {"lock": True},
                                            }
                                        ],
                                    }
                                ],
                            },
                        }
                    ],
                },
            )

        assert resp.status_code == 200
        commands = resp.json()["payload"]["commands"]
        assert commands[0]["status"] == "ERROR"
        assert commands[0]["errorCode"] == "transientError"
        assert "v1" in commands[0]["ids"]


# =========================================================================
# Google Home additions (from test_remaining_gaps.py)
# =========================================================================


class TestGoogleHomeVerifyToken:
    """Test the _verify_google_token() function directly."""

    def test_no_token_configured_returns_503(self):
        from fastapi import HTTPException

        with patch("extensions.google_home.src.main.GOOGLE_HOME_TOKEN", ""):
            from extensions.google_home.src.main import _verify_google_token

            request = MagicMock()
            request.headers = {}

            with pytest.raises(HTTPException) as exc_info:
                _verify_google_token(request)
            assert exc_info.value.status_code == 503
            assert "not configured" in exc_info.value.detail

    def test_missing_bearer_returns_401(self):
        from fastapi import HTTPException

        with patch("extensions.google_home.src.main.GOOGLE_HOME_TOKEN", "valid-token"):
            from extensions.google_home.src.main import _verify_google_token

            request = MagicMock()
            request.headers = {"authorization": "Basic abc123"}

            with pytest.raises(HTTPException) as exc_info:
                _verify_google_token(request)
            assert exc_info.value.status_code == 401
            assert "Missing bearer" in exc_info.value.detail

    def test_wrong_token_returns_401(self):
        from fastapi import HTTPException

        with patch("extensions.google_home.src.main.GOOGLE_HOME_TOKEN", "correct-token"):
            from extensions.google_home.src.main import _verify_google_token

            request = MagicMock()
            request.headers = {"authorization": "Bearer wrong-token"}

            with pytest.raises(HTTPException) as exc_info:
                _verify_google_token(request)
            assert exc_info.value.status_code == 401
            assert "Invalid bearer" in exc_info.value.detail

    def test_correct_token_passes(self):
        with patch("extensions.google_home.src.main.GOOGLE_HOME_TOKEN", "correct-token"):
            from extensions.google_home.src.main import _verify_google_token

            request = MagicMock()
            request.headers = {"authorization": "Bearer correct-token"}

            # Should not raise
            _verify_google_token(request)

    def test_no_authorization_header_returns_401(self):
        from fastapi import HTTPException

        with patch("extensions.google_home.src.main.GOOGLE_HOME_TOKEN", "valid-token"):
            from extensions.google_home.src.main import _verify_google_token

            request = MagicMock()
            request.headers = {}

            with pytest.raises(HTTPException) as exc_info:
                _verify_google_token(request)
            assert exc_info.value.status_code == 401


class TestGoogleHomeSanitizeId:
    """Test the _sanitize_id() helper function."""

    def test_strips_newlines(self):
        from extensions.google_home.src.main import _sanitize_id

        assert _sanitize_id("hello\nworld") == "helloworld"

    def test_strips_carriage_returns(self):
        from extensions.google_home.src.main import _sanitize_id

        assert _sanitize_id("hello\r\nworld") == "helloworld"

    def test_truncates_to_64_chars(self):
        from extensions.google_home.src.main import _sanitize_id

        long_id = "a" * 100
        result = _sanitize_id(long_id)
        assert len(result) == 64
        assert result == "a" * 64

    def test_short_id_unchanged(self):
        from extensions.google_home.src.main import _sanitize_id

        assert _sanitize_id("vehicle-123") == "vehicle-123"

    def test_combined_newlines_and_long(self):
        from extensions.google_home.src.main import _sanitize_id

        value = "a" * 30 + "\n" + "b" * 30 + "\r" + "c" * 30
        result = _sanitize_id(value)
        assert "\n" not in result
        assert "\r" not in result
        assert len(result) == 64


class TestGoogleHomeFulfillmentAuth:
    """Test the authenticated /fulfillment endpoint (not /fulfillment/dev)."""

    @pytest.fixture
    async def gh_auth_client(self):
        """Create a GH test client with GOOGLE_HOME_TOKEN set (no DEV_MODE)."""
        old_dev_mode = os.environ.get("DEV_MODE")
        old_token = os.environ.get("GOOGLE_HOME_TOKEN")
        os.environ["DEV_MODE"] = "true"  # needed to register /fulfillment/dev
        os.environ["GOOGLE_HOME_TOKEN"] = "test-gh-token"

        # Clear cached modules for a clean import
        for k in [k for k in sys.modules if k.startswith("extensions.google_home")]:
            del sys.modules[k]

        try:
            import extensions.google_home.src.main as gh_main_mod

            importlib.reload(gh_main_mod)
            app = gh_main_mod.app

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                yield client, gh_main_mod
        finally:
            if old_dev_mode is None:
                os.environ.pop("DEV_MODE", None)
            else:
                os.environ["DEV_MODE"] = old_dev_mode
            if old_token is None:
                os.environ.pop("GOOGLE_HOME_TOKEN", None)
            else:
                os.environ["GOOGLE_HOME_TOKEN"] = old_token
            for k in [k for k in sys.modules if k.startswith("extensions.google_home")]:
                del sys.modules[k]

    async def test_fulfillment_with_valid_bearer_token(self, gh_auth_client):
        """Authenticated /fulfillment endpoint should accept a valid bearer token."""
        client, gh_main = gh_auth_client

        mock_api = AsyncMock()
        mock_api.list_vehicles = AsyncMock(return_value=[])

        with (
            patch.object(gh_main, "api_client", mock_api),
            patch.object(gh_main, "GOOGLE_HOME_TOKEN", "test-gh-token"),
        ):
            resp = await client.post(
                "/fulfillment",
                json={
                    "requestId": "req-auth-1",
                    "inputs": [{"intent": "action.devices.SYNC"}],
                },
                headers={"Authorization": "Bearer test-gh-token"},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["requestId"] == "req-auth-1"

    async def test_fulfillment_without_token_returns_401(self, gh_auth_client):
        """Authenticated /fulfillment endpoint should reject missing token."""
        client, gh_main = gh_auth_client

        with patch.object(gh_main, "GOOGLE_HOME_TOKEN", "test-gh-token"):
            resp = await client.post(
                "/fulfillment",
                json={
                    "requestId": "req-noauth",
                    "inputs": [{"intent": "action.devices.SYNC"}],
                },
            )

        assert resp.status_code == 401

    async def test_fulfillment_with_wrong_token_returns_401(self, gh_auth_client):
        """Authenticated /fulfillment endpoint should reject wrong token."""
        client, gh_main = gh_auth_client

        with patch.object(gh_main, "GOOGLE_HOME_TOKEN", "test-gh-token"):
            resp = await client.post(
                "/fulfillment",
                json={
                    "requestId": "req-badauth",
                    "inputs": [{"intent": "action.devices.SYNC"}],
                },
                headers={"Authorization": "Bearer wrong-token"},
            )

        assert resp.status_code == 401


class TestGoogleHomeTraitsGaps:
    """Test uncovered paths in traits.py."""

    async def test_handle_query_no_battery(self):
        """When status has no battery_percent, battery fields should be absent."""
        from extensions.google_home.src import traits

        status = {
            "doors_locked": True,
            "climate_on": False,
        }
        mock_api = AsyncMock()
        mock_api.get_status = AsyncMock(return_value=status)

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_query("v1")

        assert result["online"] is True
        # Battery fields should not be present
        assert "descriptiveCapacityRemaining" not in result
        assert "capacityRemaining" not in result
        assert "isCharging" not in result
        # Lock fields should still be present
        assert result["isLocked"] is True

    async def test_handle_query_no_climate_temp(self):
        """When climate_temp is missing, thermostat temp fields should be absent."""
        from extensions.google_home.src import traits

        status = {
            "battery_percent": 50,
            "doors_locked": False,
            "climate_on": True,
        }
        mock_api = AsyncMock()
        mock_api.get_status = AsyncMock(return_value=status)

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_query("v1")

        assert result["online"] is True
        assert result["on"] is True
        assert result["thermostatMode"] == "on"
        # No temperature fields since climate_temp is missing
        assert "thermostatTemperatureAmbient" not in result
        assert "thermostatTemperatureSetpoint" not in result

    async def test_handle_query_no_doors_locked(self):
        """When doors_locked is not in status, isLocked should be absent."""
        from extensions.google_home.src import traits

        status = {
            "battery_percent": 60,
            "climate_on": False,
        }
        mock_api = AsyncMock()
        mock_api.get_status = AsyncMock(return_value=status)

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_query("v1")

        assert result["online"] is True
        assert "isLocked" not in result
        assert "isJammed" not in result

    async def test_handle_query_battery_no_ev_range(self):
        """When battery is present but ev_range_miles is absent, only percentage capacity."""
        from extensions.google_home.src import traits

        status = {
            "battery_percent": 40,
            "climate_on": False,
        }
        mock_api = AsyncMock()
        mock_api.get_status = AsyncMock(return_value=status)

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_query("v1")

        assert result["online"] is True
        assert result["descriptiveCapacityRemaining"] == "MEDIUM"
        # Only one capacity entry (PERCENTAGE), no MILES
        assert len(result["capacityRemaining"]) == 1
        assert result["capacityRemaining"][0]["unit"] == "PERCENTAGE"

    async def test_handle_query_climate_temp_invalid(self):
        """When climate_temp is set but not a valid number, gracefully skip."""
        from extensions.google_home.src import traits

        status = {
            "climate_on": True,
            "climate_temp": "invalid",
        }
        mock_api = AsyncMock()
        mock_api.get_status = AsyncMock(return_value=status)

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_query("v1")

        assert result["online"] is True
        assert result["on"] is True
        # thermostat temp fields should NOT be set due to ValueError
        assert "thermostatTemperatureAmbient" not in result

    async def test_handle_execute_charge_stop(self):
        """Charge command with charge=False should call stop_charge."""
        from extensions.google_home.src import traits

        mock_api = AsyncMock()
        mock_api.stop_charge = AsyncMock(return_value={"status": "ok"})

        with patch.object(traits, "api_client", mock_api):
            result = await traits.handle_execute(
                "v1", "action.devices.commands.Charge", {"charge": False}
            )

        assert result["status"] == "SUCCESS"
        assert result["states"]["isCharging"] is False
        mock_api.stop_charge.assert_called_once_with("v1")

    def test_vehicle_to_device_no_year(self):
        """vehicle_to_device when year is missing should not leave trailing space."""
        from extensions.google_home.src.traits import vehicle_to_device

        vehicle = {"id": "v-noyear", "model": "Civic", "provider": "honda"}
        device = vehicle_to_device(vehicle)

        assert device["id"] == "v-noyear"
        assert device["deviceInfo"]["model"] == "Civic"
        assert device["name"]["name"] == "Civic"
        assert device["deviceInfo"]["manufacturer"] == "Honda"

    def test_vehicle_to_device_with_name(self):
        """When vehicle has a name, it should take precedence over model."""
        from extensions.google_home.src.traits import vehicle_to_device

        vehicle = {
            "id": "v-named",
            "name": "My Ride",
            "model": "Ioniq",
            "provider": "hyundai",
            "year": "2025",
        }
        device = vehicle_to_device(vehicle)

        assert device["name"]["name"] == "My Ride"
        assert device["name"]["defaultNames"] == ["Hyundai Ioniq"]
        assert "My Ride" in device["name"]["nicknames"]
        assert "Ioniq" in device["name"]["nicknames"]

    def test_f_to_c_conversion(self):
        """Verify Fahrenheit to Celsius conversion."""
        from extensions.google_home.src.traits import _f_to_c

        assert _f_to_c(32) == 0.0
        assert _f_to_c(212) == 100.0
        assert _f_to_c(72) == round((72 - 32) * 5 / 9, 1)


# =========================================================================
# Google Home extension gaps (from test_final_gaps.py)
# =========================================================================


def _cleanup_modules(*prefixes):
    """Remove all modules whose name starts with any of *prefixes*."""
    to_remove = [k for k in sys.modules if any(k == p or k.startswith(p + ".") for p in prefixes)]
    for k in to_remove:
        del sys.modules[k]


class TestGoogleHomeExtensionGaps:
    """Cover Google Home extension missed lines."""

    async def test_google_home_no_token_warning(self):
        """Lines 24, 51-55 -- GOOGLE_HOME_TOKEN warning when not set and not DEV_MODE."""
        saved_token = os.environ.pop("GOOGLE_HOME_TOKEN", None)
        saved_dev = os.environ.pop("DEV_MODE", None)
        try:
            # Force re-import
            _cleanup_modules("extensions.google_home.src.main")
            mod = importlib.import_module("extensions.google_home.src.main")
            # If we get here, line 24 was covered (warning logged)
            assert mod.GOOGLE_HOME_TOKEN == ""
        finally:
            if saved_token:
                os.environ["GOOGLE_HOME_TOKEN"] = saved_token
            if saved_dev:
                os.environ["DEV_MODE"] = saved_dev
            _cleanup_modules("extensions.google_home.src.main")

    async def test_google_home_vehicle_api_validate_id_invalid(self):
        """Line 64 -- _validate_id raises ValueError for invalid ID."""
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        with pytest.raises(ValueError, match="Invalid vehicle ID"):
            VehicleApiClient._validate_id("")

    async def test_google_home_vehicle_api_validate_id_valid(self):
        """Line 64 -- _validate_id returns ID for valid input."""
        from extensions.google_home.src.vehicle_api import VehicleApiClient

        assert VehicleApiClient._validate_id("test-id_123") == "test-id_123"
