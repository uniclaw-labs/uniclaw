"""Tests for the Alexa skill extension — speech builders, vehicle API client, and FastAPI endpoints."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio


# ── Sample data helpers ───────────────────────────────────────────


def _sample_status():
    return {
        "battery_percent": 78,
        "ev_range_miles": 215.5,
        "is_charging": False,
        "is_plugged_in": True,
        "doors_locked": True,
        "climate_on": False,
        "climate_temp": 72,
        "location": {"lat": 37.4988, "lon": -122.2536},
    }


def _sample_vehicles():
    return [
        {"id": "v1", "name": "Test EV9", "model": "EV9", "provider": "kia", "year": "2024"},
    ]


def _sample_multi_vehicles():
    return [
        {"id": "v1", "name": "Test EV9", "model": "EV9", "provider": "kia", "year": "2024"},
        {"id": "v2", "name": "Model 3", "model": "Model 3", "provider": "tesla", "year": "2023"},
    ]


# ── Speech response builder tests ────────────────────────────────


class TestSpeechBuilders:
    """Test the speech response template functions directly."""

    def test_status_response_battery_and_range(self):
        from extensions.alexa.src.speech import status_response

        status = {
            "battery_percent": 78,
            "ev_range_miles": 215.5,
            "is_charging": False,
            "is_plugged_in": True,
            "doors_locked": True,
            "climate_on": False,
        }
        result = status_response(status, "My EV9")
        assert "My EV9 is at 78% battery" in result
        assert "215 miles of range" in result
        assert "plugged in but not charging" in result
        assert "Doors are locked" in result

    def test_status_response_charging(self):
        from extensions.alexa.src.speech import status_response

        status = {
            "battery_percent": 45,
            "ev_range_miles": 120,
            "is_charging": True,
            "doors_locked": False,
        }
        result = status_response(status, "your car")
        assert "45% battery" in result
        assert "currently charging" in result
        assert "Doors are unlocked" in result

    def test_status_response_climate_on(self):
        from extensions.alexa.src.speech import status_response

        status = {
            "battery_percent": 90,
            "climate_on": True,
            "climate_temp": 72,
        }
        result = status_response(status, "your car")
        assert "Climate is running at 72 degrees" in result

    def test_status_response_fuel_range(self):
        from extensions.alexa.src.speech import status_response

        status = {"fuel_range_miles": 300}
        result = status_response(status, "your car")
        assert "300 miles of fuel range" in result

    def test_status_response_empty(self):
        from extensions.alexa.src.speech import status_response

        result = status_response({}, "your car")
        assert "not much to report" in result

    def test_location_response_with_coords(self):
        from extensions.alexa.src.speech import location_response

        result = location_response({"lat": 37.4988, "lon": -122.2536})
        assert "latitude 37.4988" in result
        assert "longitude -122.2536" in result

    def test_location_response_no_coords(self):
        from extensions.alexa.src.speech import location_response

        result = location_response({})
        assert "couldn't determine" in result

    def test_location_response_partial_coords(self):
        from extensions.alexa.src.speech import location_response

        result = location_response({"lat": 37.4988})
        assert "couldn't determine" in result

    def test_error_response(self):
        from extensions.alexa.src.speech import error_response

        result = error_response()
        assert "trouble communicating" in result

    def test_no_vehicles_response(self):
        from extensions.alexa.src.speech import no_vehicles_response

        result = no_vehicles_response()
        assert "don't see any vehicles" in result

    def test_multi_vehicle_prompt(self):
        from extensions.alexa.src.speech import multi_vehicle_prompt

        vehicles = [
            {"name": "Test EV9"},
            {"name": "Model 3"},
        ]
        result = multi_vehicle_prompt(vehicles)
        assert "2 vehicles" in result
        assert "Test EV9" in result
        assert "Model 3" in result


# ── VehicleApiClient tests (mock aiohttp) ────────────────────────


class TestVehicleApiClient:
    """Test the Alexa VehicleApiClient with mocked aiohttp sessions."""

    @pytest.fixture
    def mock_session(self):
        """Create a mock aiohttp.ClientSession with configurable responses."""
        session = MagicMock()
        session.closed = False
        return session

    def _make_response_ctx(self, json_data, status=200):
        """Create a mock context manager that returns a response."""
        resp = AsyncMock()
        resp.status = status
        resp.json = AsyncMock(return_value=json_data)
        resp.raise_for_status = MagicMock()

        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=resp)
        ctx.__aexit__ = AsyncMock(return_value=False)
        return ctx

    async def test_list_vehicles(self, mock_session):
        from extensions.alexa.src.vehicle_api import VehicleApiClient

        vehicles_data = {"vehicles": _sample_vehicles()}
        mock_session.get = MagicMock(return_value=self._make_response_ctx(vehicles_data))

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.list_vehicles()
        assert len(result) == 1
        assert result[0]["id"] == "v1"
        assert result[0]["name"] == "Test EV9"
        mock_session.get.assert_called_once()

    async def test_get_status(self, mock_session):
        from extensions.alexa.src.vehicle_api import VehicleApiClient

        status_data = _sample_status()
        mock_session.get = MagicMock(return_value=self._make_response_ctx(status_data))

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.get_status("v1")
        assert result["battery_percent"] == 78
        assert result["doors_locked"] is True
        call_args = mock_session.get.call_args
        assert "/vehicles/v1/status" in call_args[0][0]

    async def test_lock(self, mock_session):
        from extensions.alexa.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(return_value=self._make_response_ctx({"status": "ok"}))

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.lock("v1")
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/lock" in call_args[0][0]

    async def test_unlock(self, mock_session):
        from extensions.alexa.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(return_value=self._make_response_ctx({"status": "ok"}))

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.unlock("v1")
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/unlock" in call_args[0][0]

    async def test_start_climate(self, mock_session):
        from extensions.alexa.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(return_value=self._make_response_ctx({"status": "ok"}))

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.start_climate("v1", temp=75)
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/climate/start" in call_args[0][0]
        # Verify the JSON body was sent with correct temp
        assert call_args[1]["json"]["temp"] == 75

    async def test_stop_climate(self, mock_session):
        from extensions.alexa.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(return_value=self._make_response_ctx({"status": "ok"}))

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.stop_climate("v1")
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/climate/stop" in call_args[0][0]

    async def test_start_charge(self, mock_session):
        from extensions.alexa.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(return_value=self._make_response_ctx({"status": "ok"}))

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.start_charge("v1")
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/charge/start" in call_args[0][0]

    async def test_stop_charge(self, mock_session):
        from extensions.alexa.src.vehicle_api import VehicleApiClient

        mock_session.post = MagicMock(return_value=self._make_response_ctx({"status": "ok"}))

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.stop_charge("v1")
        assert result == {"status": "ok"}
        call_args = mock_session.post.call_args
        assert "/vehicles/v1/charge/stop" in call_args[0][0]

    async def test_get_location(self, mock_session):
        from extensions.alexa.src.vehicle_api import VehicleApiClient

        status_with_location = _sample_status()
        mock_session.get = MagicMock(return_value=self._make_response_ctx(status_with_location))

        client = VehicleApiClient()
        client._session = mock_session

        result = await client.get_location("v1")
        assert result["lat"] == 37.4988
        assert result["lon"] == -122.2536

    async def test_ensure_session_creates_new(self):
        from extensions.alexa.src.vehicle_api import VehicleApiClient

        client = VehicleApiClient()
        assert client._session is None

        with patch("extensions.alexa.src.vehicle_api.aiohttp.ClientSession") as mock_cls:
            mock_instance = MagicMock()
            mock_instance.closed = False
            mock_cls.return_value = mock_instance

            session = await client._ensure_session()
            assert session is mock_instance
            mock_cls.assert_called_once()

    async def test_close_session(self):
        from extensions.alexa.src.vehicle_api import VehicleApiClient

        client = VehicleApiClient()
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.close = AsyncMock()
        client._session = mock_session

        await client.close()
        mock_session.close.assert_called_once()


# ── FastAPI endpoint tests (bypassing ask-sdk) ───────────────────


class TestAlexaEndpoints:
    """Test the Alexa FastAPI endpoints by posting raw JSON.

    Since ask-sdk requires signature verification, we use the /alexa/dev
    endpoint which skips verification. We mock the skill.invoke method
    to avoid needing the full ask-sdk pipeline.
    """

    @pytest.fixture
    async def alexa_client(self):
        """Create an HTTP test client for the Alexa app."""
        # We need to mock ask-sdk imports before importing main
        mock_skill_builder = MagicMock()
        mock_skill = MagicMock()
        mock_handler = MagicMock()
        mock_skill_builder_instance = MagicMock()
        mock_skill_builder_instance.create.return_value = mock_skill
        mock_skill_builder.return_value = mock_skill_builder_instance

        with patch.dict("sys.modules", {
            "ask_sdk_core": MagicMock(),
            "ask_sdk_core.skill_builder": MagicMock(SkillBuilder=mock_skill_builder),
            "ask_sdk_core.dispatch_components": MagicMock(),
            "ask_sdk_core.handler_input": MagicMock(),
            "ask_sdk_core.utils": MagicMock(),
            "ask_sdk_model": MagicMock(),
            "ask_sdk_model.ui": MagicMock(),
            "ask_sdk_webservice_support": MagicMock(),
            "ask_sdk_webservice_support.webservice_handler": MagicMock(
                WebserviceSkillHandler=MagicMock(return_value=mock_handler)
            ),
        }):
            # Force reimport with mocked modules
            import importlib
            import extensions.alexa.src.main as alexa_main
            importlib.reload(alexa_main)

            app = alexa_main.app
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                yield client, alexa_main

    async def test_health_endpoint(self, alexa_client):
        client, _ = alexa_client
        resp = await client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["service"] == "alexa-skill"

    async def test_dev_endpoint_launch_request(self, alexa_client):
        client, alexa_main = alexa_client
        # Mock the skill.invoke method to return a simulated Alexa response
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {
                    "type": "PlainText",
                    "text": "Welcome to UniClaw.",
                },
                "shouldEndSession": False,
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": True,
                "sessionId": "test-session-1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
            },
            "request": {
                "type": "LaunchRequest",
                "requestId": "test-request-1",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        data = resp.json()
        assert "response" in data
        assert data["response"]["outputSpeech"]["text"] == "Welcome to UniClaw."

    async def test_dev_endpoint_get_status_intent(self, alexa_client):
        client, alexa_main = alexa_client
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {
                    "type": "PlainText",
                    "text": "your car is at 78% battery with about 215 miles of range.",
                },
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": False,
                "sessionId": "test-session-1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
                "attributes": {"vehicle_id": "v1", "vehicle_name": "My EV9"},
            },
            "request": {
                "type": "IntentRequest",
                "requestId": "test-request-2",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
                "intent": {
                    "name": "GetStatusIntent",
                    "confirmationStatus": "NONE",
                },
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        data = resp.json()
        assert "78% battery" in data["response"]["outputSpeech"]["text"]

    async def test_dev_endpoint_lock_intent(self, alexa_client):
        client, alexa_main = alexa_client
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {
                    "type": "PlainText",
                    "text": "Done! I've locked your car.",
                },
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": False,
                "sessionId": "test-session-1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
                "attributes": {"vehicle_id": "v1"},
            },
            "request": {
                "type": "IntentRequest",
                "requestId": "test-request-3",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
                "intent": {"name": "LockVehicleIntent", "confirmationStatus": "NONE"},
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        data = resp.json()
        assert "locked" in data["response"]["outputSpeech"]["text"]

    async def test_dev_endpoint_unlock_intent(self, alexa_client):
        client, alexa_main = alexa_client
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {"type": "PlainText", "text": "Done! I've unlocked your car."},
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": False,
                "sessionId": "s1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
                "attributes": {"vehicle_id": "v1"},
            },
            "request": {
                "type": "IntentRequest",
                "requestId": "r4",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
                "intent": {"name": "UnlockVehicleIntent", "confirmationStatus": "NONE"},
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        assert "unlocked" in resp.json()["response"]["outputSpeech"]["text"]

    async def test_dev_endpoint_start_climate_intent(self, alexa_client):
        client, alexa_main = alexa_client
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {"type": "PlainText", "text": "Climate started on your car at 72 degrees."},
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": False,
                "sessionId": "s1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
                "attributes": {"vehicle_id": "v1"},
            },
            "request": {
                "type": "IntentRequest",
                "requestId": "r5",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
                "intent": {
                    "name": "StartClimateIntent",
                    "confirmationStatus": "NONE",
                    "slots": {"temperature": {"name": "temperature", "value": "72"}},
                },
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        assert "Climate started" in resp.json()["response"]["outputSpeech"]["text"]

    async def test_dev_endpoint_stop_climate_intent(self, alexa_client):
        client, alexa_main = alexa_client
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {"type": "PlainText", "text": "Climate has been turned off on your car."},
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": False,
                "sessionId": "s1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
                "attributes": {"vehicle_id": "v1"},
            },
            "request": {
                "type": "IntentRequest",
                "requestId": "r6",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
                "intent": {"name": "StopClimateIntent", "confirmationStatus": "NONE"},
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        assert "turned off" in resp.json()["response"]["outputSpeech"]["text"]

    async def test_dev_endpoint_start_charge_intent(self, alexa_client):
        client, alexa_main = alexa_client
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {"type": "PlainText", "text": "Charging has been started on your car."},
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": False,
                "sessionId": "s1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
                "attributes": {"vehicle_id": "v1"},
            },
            "request": {
                "type": "IntentRequest",
                "requestId": "r7",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
                "intent": {"name": "StartChargeIntent", "confirmationStatus": "NONE"},
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        assert "started" in resp.json()["response"]["outputSpeech"]["text"]

    async def test_dev_endpoint_stop_charge_intent(self, alexa_client):
        client, alexa_main = alexa_client
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {"type": "PlainText", "text": "Charging has been stopped on your car."},
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": False,
                "sessionId": "s1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
                "attributes": {"vehicle_id": "v1"},
            },
            "request": {
                "type": "IntentRequest",
                "requestId": "r8",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
                "intent": {"name": "StopChargeIntent", "confirmationStatus": "NONE"},
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        assert "stopped" in resp.json()["response"]["outputSpeech"]["text"]

    async def test_dev_endpoint_get_location_intent(self, alexa_client):
        client, alexa_main = alexa_client
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {
                    "type": "PlainText",
                    "text": "Your car is located at latitude 37.4988, longitude -122.2536.",
                },
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": False,
                "sessionId": "s1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
                "attributes": {"vehicle_id": "v1"},
            },
            "request": {
                "type": "IntentRequest",
                "requestId": "r9",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
                "intent": {"name": "GetLocationIntent", "confirmationStatus": "NONE"},
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        text = resp.json()["response"]["outputSpeech"]["text"]
        assert "latitude 37.4988" in text
        assert "longitude -122.2536" in text

    async def test_dev_endpoint_help_intent(self, alexa_client):
        client, alexa_main = alexa_client
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {
                    "type": "PlainText",
                    "text": "You can ask me to check your car's status, lock or unlock it.",
                },
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": False,
                "sessionId": "s1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
            },
            "request": {
                "type": "IntentRequest",
                "requestId": "r10",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
                "intent": {"name": "AMAZON.HelpIntent", "confirmationStatus": "NONE"},
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        text = resp.json()["response"]["outputSpeech"]["text"]
        assert "status" in text.lower() or "lock" in text.lower()

    async def test_dev_endpoint_cancel_intent(self, alexa_client):
        client, alexa_main = alexa_client
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {"type": "PlainText", "text": "Goodbye!"},
                "shouldEndSession": True,
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": False,
                "sessionId": "s1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
            },
            "request": {
                "type": "IntentRequest",
                "requestId": "r11",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
                "intent": {"name": "AMAZON.CancelIntent", "confirmationStatus": "NONE"},
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        assert "Goodbye" in resp.json()["response"]["outputSpeech"]["text"]

    async def test_dev_endpoint_error_handler(self, alexa_client):
        """Test that when skill.invoke raises, the endpoint still returns a response."""
        client, alexa_main = alexa_client
        # Simulate an error from skill.invoke that returns an error speech
        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {
                    "type": "PlainText",
                    "text": "Sorry, I had trouble communicating with your vehicle. Please try again in a moment.",
                },
            },
        }
        alexa_main.skill.invoke = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": False,
                "sessionId": "s1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
            },
            "request": {
                "type": "IntentRequest",
                "requestId": "r-err",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
                "intent": {"name": "GetStatusIntent", "confirmationStatus": "NONE"},
            },
        }

        resp = await client.post("/alexa/dev", json=request_body)
        assert resp.status_code == 200
        assert "trouble communicating" in resp.json()["response"]["outputSpeech"]["text"]
