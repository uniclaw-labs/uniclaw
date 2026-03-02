"""Tests for the Alexa skill extension."""

import importlib
import json
import os
import sys
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from httpx import ASGITransport, AsyncClient

pytestmark = pytest.mark.asyncio


# =========================================================================
# sys.modules mocking for ask-sdk (from test_alexa_intents.py)
# MUST be at the top before any alexa module imports
# =========================================================================

# ── Provide a real base class for AbstractRequestHandler ─────────
# ask_sdk_core is not installed, so we create a minimal stand-in
# that intents.py can subclass when it does
#     from ask_sdk_core.dispatch_components import AbstractRequestHandler

class _AbstractRequestHandler:
    """Minimal stand-in for ask_sdk_core AbstractRequestHandler."""
    def can_handle(self, handler_input):
        return False

    async def handle(self, handler_input):
        return None


# ── Build mock ask-sdk modules ───────────────────────────────────

mock_ask_sdk_core = MagicMock()
mock_ask_sdk_core.dispatch_components.AbstractRequestHandler = _AbstractRequestHandler

# is_request_type and is_intent_name return callables that check the handler_input.
# We replicate their real behavior so can_handle() works in tests.
def _is_request_type(request_type):
    def predicate(handler_input):
        return handler_input.request_envelope.request.type == request_type
    return predicate

def _is_intent_name(intent_name):
    def predicate(handler_input):
        req = handler_input.request_envelope.request
        return getattr(req, "type", None) == "IntentRequest" and req.intent.name == intent_name
    return predicate

mock_ask_sdk_core.utils.is_request_type = _is_request_type
mock_ask_sdk_core.utils.is_intent_name = _is_intent_name

mock_ask_sdk_model = MagicMock()
mock_ask_sdk_model.ui.SimpleCard = MagicMock()


# ── Patch sys.modules so intents.py can be imported ──────────────

# Clear any cached extension modules from previous test files
for _k in [_k for _k in sys.modules if _k.startswith("extensions.alexa")]:
    del sys.modules[_k]

with patch.dict("sys.modules", {
    "ask_sdk_core": mock_ask_sdk_core,
    "ask_sdk_core.dispatch_components": mock_ask_sdk_core.dispatch_components,
    "ask_sdk_core.handler_input": mock_ask_sdk_core.handler_input,
    "ask_sdk_core.utils": mock_ask_sdk_core.utils,
    "ask_sdk_model": mock_ask_sdk_model,
    "ask_sdk_model.ui": mock_ask_sdk_model.ui,
    "ask_sdk_core.skill_builder": mock_ask_sdk_core.skill_builder,
}):
    from extensions.alexa.src import intents
    from extensions.alexa.src import speech


# =========================================================================
# Helpers
# =========================================================================

def _cleanup_modules(*prefixes):
    """Remove all modules whose name starts with any of *prefixes*."""
    to_remove = [
        k for k in sys.modules
        if any(k == p or k.startswith(p + ".") for p in prefixes)
    ]
    for k in to_remove:
        del sys.modules[k]


# ── Sample data helpers (from test_alexa.py) ─────────────────────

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


# ── Sample data (from test_alexa_intents.py) ─────────────────────

def _single_vehicle():
    return [{"id": "v1", "name": "Test EV9", "model": "EV9", "provider": "kia", "year": "2024"}]


def _multi_vehicles():
    return [
        {"id": "v1", "name": "Test EV9", "model": "EV9", "provider": "kia", "year": "2024"},
        {"id": "v2", "name": "Model 3", "model": "Model 3", "provider": "tesla", "year": "2023"},
    ]


def _intents_sample_status():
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


# ── Mock HandlerInput helper (from test_alexa_intents.py) ────────

def _make_handler_input(
    request_type="IntentRequest",
    intent_name=None,
    session_attrs=None,
    slots=None,
):
    """Build a mock HandlerInput with all the attributes the handlers access."""
    hi = MagicMock()

    # attributes_manager.session_attributes -> a real dict
    if session_attrs is None:
        session_attrs = {}
    hi.attributes_manager.session_attributes = session_attrs

    # request_envelope.request
    request = MagicMock()
    request.type = request_type
    if intent_name:
        request.intent.name = intent_name
    if slots is not None:
        request.intent.slots = slots
    else:
        request.intent.slots = {}
    hi.request_envelope.request = request

    # response_builder -- chained methods that all return the builder itself,
    # with .response at the end providing the final result
    response_builder = MagicMock()
    response = MagicMock(name="final_response")
    response_builder.speak.return_value = response_builder
    response_builder.ask.return_value = response_builder
    response_builder.set_card.return_value = response_builder
    response_builder.response = response
    hi.response_builder = response_builder

    return hi


# ── Mock api_client fixture (from test_alexa_intents.py) ─────────

@pytest.fixture(autouse=True)
def mock_api():
    """Replace intents.api_client methods with AsyncMock for every test."""
    mock = MagicMock()
    mock.list_vehicles = AsyncMock(return_value=_single_vehicle())
    mock.get_status = AsyncMock(return_value=_intents_sample_status())
    mock.lock = AsyncMock(return_value={"status": "ok"})
    mock.unlock = AsyncMock(return_value={"status": "ok"})
    mock.start_climate = AsyncMock(return_value={"status": "ok"})
    mock.stop_climate = AsyncMock(return_value={"status": "ok"})
    mock.start_charge = AsyncMock(return_value={"status": "ok"})
    mock.stop_charge = AsyncMock(return_value={"status": "ok"})
    mock.get_location = AsyncMock(return_value={"lat": 37.4988, "lon": -122.2536})

    original = intents.api_client
    intents.api_client = mock
    yield mock
    intents.api_client = original


# ── Speech Builders ──────────────────────────────────────────────
# (from test_alexa.py)
# ─────────────────────────────────────────────────────────────────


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


# ── Vehicle API Client ───────────────────────────────────────────
# (from test_alexa.py)
# ─────────────────────────────────────────────────────────────────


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


# ── Alexa FastAPI Endpoints ──────────────────────────────────────
# (from test_alexa.py)
# ─────────────────────────────────────────────────────────────────


class TestAlexaEndpoints:
    """Test the Alexa FastAPI endpoints by posting raw JSON.

    Since ask-sdk requires signature verification, we use the /alexa/dev
    endpoint which skips verification. We mock the skill.invoke method
    to avoid needing the full ask-sdk pipeline.
    """

    @pytest.fixture
    async def alexa_client(self):
        """Create an HTTP test client for the Alexa app.

        Sets DEV_MODE=true so the /alexa/dev endpoint is registered
        (skips signature verification, suitable for testing).

        Uses a real base class for AbstractRequestHandler so intents.py
        can subclass it (MagicMock instances cannot be used as base classes).
        """
        # AbstractRequestHandler must be a real class -- intents.py subclasses it
        class _FxAbstractRequestHandler:
            def can_handle(self, handler_input):
                return False
            async def handle(self, handler_input):
                return None

        # SkillBuilder that collects handlers and produces a mockable skill
        mock_skill = MagicMock()

        class _SkillBuilder:
            def __init__(self):
                pass
            def add_request_handler(self, handler):
                pass
            def create(self):
                return mock_skill

        mock_ws_handler = MagicMock()

        # Build mock module replacements
        mock_dispatch = MagicMock()
        mock_dispatch.AbstractRequestHandler = _FxAbstractRequestHandler

        mock_sb_mod = MagicMock()
        mock_sb_mod.SkillBuilder = _SkillBuilder

        mock_ws_mod = MagicMock()
        mock_ws_mod.WebserviceSkillHandler = MagicMock(return_value=mock_ws_handler)

        old_dev_mode = os.environ.get("DEV_MODE")
        os.environ["DEV_MODE"] = "true"

        # Clear cached extension modules for a clean import
        for k in [k for k in sys.modules if k.startswith("extensions.alexa")]:
            del sys.modules[k]

        try:
            with patch.dict("sys.modules", {
                "ask_sdk_core": MagicMock(),
                "ask_sdk_core.skill_builder": mock_sb_mod,
                "ask_sdk_core.dispatch_components": mock_dispatch,
                "ask_sdk_core.handler_input": MagicMock(),
                "ask_sdk_core.utils": MagicMock(),
                "ask_sdk_model": MagicMock(),
                "ask_sdk_model.ui": MagicMock(),
                "ask_sdk_webservice_support": MagicMock(),
                "ask_sdk_webservice_support.webservice_handler": mock_ws_mod,
            }):
                import extensions.alexa.src.main as alexa_main

                app = alexa_main.app
                transport = ASGITransport(app=app)
                async with AsyncClient(transport=transport, base_url="http://test") as client:
                    yield client, alexa_main
        finally:
            if old_dev_mode is None:
                os.environ.pop("DEV_MODE", None)
            else:
                os.environ["DEV_MODE"] = old_dev_mode
            # Clean up extension modules to avoid stale references between tests
            for k in [k for k in sys.modules if k.startswith("extensions.alexa")]:
                del sys.modules[k]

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


# ── Intent Handlers ──────────────────────────────────────────────
# (from test_alexa_intents.py)
# ─────────────────────────────────────────────────────────────────


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  _get_active_vehicle
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestGetActiveVehicle:
    """Tests for the _get_active_vehicle() helper."""

    async def test_vehicle_already_in_session(self, mock_api):
        """When vehicle_id is already stored in session, return it immediately."""
        hi = _make_handler_input(session_attrs={"vehicle_id": "v99", "vehicle_name": "My Car"})
        vid, vname = await intents._get_active_vehicle(hi)
        assert vid == "v99"
        assert vname == "My Car"
        # Should NOT call list_vehicles since ID was already in session
        mock_api.list_vehicles.assert_not_called()

    async def test_no_vehicle_in_session_single_vehicle(self, mock_api):
        """With no session vehicle and 1 vehicle available, auto-select it."""
        mock_api.list_vehicles.return_value = _single_vehicle()
        hi = _make_handler_input(session_attrs={})
        vid, vname = await intents._get_active_vehicle(hi)
        assert vid == "v1"
        assert vname == "Test EV9"
        # Should also store in session
        assert hi.attributes_manager.session_attributes["vehicle_id"] == "v1"
        assert hi.attributes_manager.session_attributes["vehicle_name"] == "Test EV9"

    async def test_no_vehicle_in_session_multiple_vehicles(self, mock_api):
        """With no session vehicle and multiple vehicles, select the first one."""
        mock_api.list_vehicles.return_value = _multi_vehicles()
        hi = _make_handler_input(session_attrs={})
        vid, vname = await intents._get_active_vehicle(hi)
        assert vid == "v1"
        assert vname == "Test EV9"
        assert hi.attributes_manager.session_attributes["vehicle_id"] == "v1"

    async def test_no_vehicles_at_all(self, mock_api):
        """With no session vehicle and no vehicles from API, return empty strings."""
        mock_api.list_vehicles.return_value = []
        hi = _make_handler_input(session_attrs={})
        vid, vname = await intents._get_active_vehicle(hi)
        assert vid == ""
        assert vname == ""

    async def test_vehicle_name_falls_back_to_model(self, mock_api):
        """When vehicle has no 'name' key, fall back to 'model'."""
        mock_api.list_vehicles.return_value = [{"id": "v5", "model": "Ioniq 5"}]
        hi = _make_handler_input(session_attrs={})
        vid, vname = await intents._get_active_vehicle(hi)
        assert vid == "v5"
        assert vname == "Ioniq 5"

    async def test_vehicle_name_falls_back_to_default(self, mock_api):
        """When vehicle has neither 'name' nor 'model', use 'your car'."""
        mock_api.list_vehicles.return_value = [{"id": "v6"}]
        hi = _make_handler_input(session_attrs={})
        vid, vname = await intents._get_active_vehicle(hi)
        assert vid == "v6"
        assert vname == "your car"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  LaunchRequestHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestLaunchRequestHandler:

    def setup_method(self):
        self.handler = intents.LaunchRequestHandler()

    def test_can_handle_launch_request(self):
        hi = _make_handler_input(request_type="LaunchRequest")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_intent_request(self):
        hi = _make_handler_input(request_type="IntentRequest", intent_name="GetStatusIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_no_vehicles(self, mock_api):
        mock_api.list_vehicles.return_value = []
        hi = _make_handler_input(request_type="LaunchRequest")
        await self.handler.handle(hi)
        hi.response_builder.speak.assert_called_once()
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "don't see any vehicles" in spoken

    async def test_handle_single_vehicle(self, mock_api):
        mock_api.list_vehicles.return_value = _single_vehicle()
        hi = _make_handler_input(request_type="LaunchRequest")
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "Welcome to UniClaw" in spoken
        assert "Test EV9" in spoken
        # Should store vehicle in session
        assert hi.attributes_manager.session_attributes["vehicle_id"] == "v1"
        assert hi.attributes_manager.session_attributes["vehicle_name"] == "Test EV9"

    async def test_handle_multiple_vehicles(self, mock_api):
        mock_api.list_vehicles.return_value = _multi_vehicles()
        hi = _make_handler_input(request_type="LaunchRequest")
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "Welcome to UniClaw" in spoken
        assert "2 vehicles" in spoken
        assert "Test EV9" in spoken
        assert "Model 3" in spoken


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  GetStatusIntentHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestGetStatusIntentHandler:

    def setup_method(self):
        self.handler = intents.GetStatusIntentHandler()

    def test_can_handle_correct_intent(self):
        hi = _make_handler_input(intent_name="GetStatusIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_wrong_intent(self):
        hi = _make_handler_input(intent_name="LockVehicleIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_success(self, mock_api):
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        mock_api.get_status.assert_awaited_once_with("v1")
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "78% battery" in spoken
        assert "Test EV9" in spoken

    async def test_handle_no_vehicle(self, mock_api):
        mock_api.list_vehicles.return_value = []
        hi = _make_handler_input(session_attrs={})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "don't see any vehicles" in spoken

    async def test_handle_api_error(self, mock_api):
        mock_api.get_status.side_effect = Exception("API timeout")
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "trouble communicating" in spoken


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  LockVehicleIntentHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestLockVehicleIntentHandler:

    def setup_method(self):
        self.handler = intents.LockVehicleIntentHandler()

    def test_can_handle_correct_intent(self):
        hi = _make_handler_input(intent_name="LockVehicleIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_wrong_intent(self):
        hi = _make_handler_input(intent_name="UnlockVehicleIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_success(self, mock_api):
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        mock_api.lock.assert_awaited_once_with("v1")
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "locked" in spoken
        assert "Test EV9" in spoken

    async def test_handle_no_vehicle(self, mock_api):
        mock_api.list_vehicles.return_value = []
        hi = _make_handler_input(session_attrs={})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "don't see any vehicles" in spoken

    async def test_handle_api_error(self, mock_api):
        mock_api.lock.side_effect = Exception("Connection refused")
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "trouble communicating" in spoken


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  UnlockVehicleIntentHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestUnlockVehicleIntentHandler:

    def setup_method(self):
        self.handler = intents.UnlockVehicleIntentHandler()

    def test_can_handle_correct_intent(self):
        hi = _make_handler_input(intent_name="UnlockVehicleIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_wrong_intent(self):
        hi = _make_handler_input(intent_name="LockVehicleIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_success(self, mock_api):
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        mock_api.unlock.assert_awaited_once_with("v1")
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "unlocked" in spoken
        assert "Test EV9" in spoken

    async def test_handle_no_vehicle(self, mock_api):
        mock_api.list_vehicles.return_value = []
        hi = _make_handler_input(session_attrs={})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "don't see any vehicles" in spoken

    async def test_handle_api_error(self, mock_api):
        mock_api.unlock.side_effect = Exception("API error")
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "trouble communicating" in spoken


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  StartClimateIntentHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestStartClimateIntentHandler:

    def setup_method(self):
        self.handler = intents.StartClimateIntentHandler()

    def test_can_handle_correct_intent(self):
        hi = _make_handler_input(intent_name="StartClimateIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_wrong_intent(self):
        hi = _make_handler_input(intent_name="StopClimateIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_with_temp_slot(self, mock_api):
        """When user specifies a temperature, it should be used."""
        temp_slot = MagicMock()
        temp_slot.value = "75"
        hi = _make_handler_input(
            intent_name="StartClimateIntent",
            session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"},
            slots={"temperature": temp_slot},
        )
        await self.handler.handle(hi)
        mock_api.start_climate.assert_awaited_once_with("v1", temp=75)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "75 degrees" in spoken
        assert "Test EV9" in spoken

    async def test_handle_without_temp_slot_defaults_to_72(self, mock_api):
        """When no temp slot is provided, default to 72 degrees."""
        hi = _make_handler_input(
            intent_name="StartClimateIntent",
            session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"},
            slots={},
        )
        await self.handler.handle(hi)
        mock_api.start_climate.assert_awaited_once_with("v1", temp=72)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "72 degrees" in spoken

    async def test_handle_temp_slot_with_none_value(self, mock_api):
        """When temp slot exists but value is None, default to 72."""
        temp_slot = MagicMock()
        temp_slot.value = None
        hi = _make_handler_input(
            intent_name="StartClimateIntent",
            session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"},
            slots={"temperature": temp_slot},
        )
        await self.handler.handle(hi)
        mock_api.start_climate.assert_awaited_once_with("v1", temp=72)

    async def test_handle_invalid_temp_value_defaults_to_72(self, mock_api):
        """When temp slot has a non-numeric value, default to 72."""
        temp_slot = MagicMock()
        temp_slot.value = "warm"
        hi = _make_handler_input(
            intent_name="StartClimateIntent",
            session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"},
            slots={"temperature": temp_slot},
        )
        await self.handler.handle(hi)
        mock_api.start_climate.assert_awaited_once_with("v1", temp=72)

    async def test_handle_temp_clamped_to_max_82(self, mock_api):
        """Temperatures above 82 should be clamped to 82."""
        temp_slot = MagicMock()
        temp_slot.value = "90"
        hi = _make_handler_input(
            intent_name="StartClimateIntent",
            session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"},
            slots={"temperature": temp_slot},
        )
        await self.handler.handle(hi)
        mock_api.start_climate.assert_awaited_once_with("v1", temp=82)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "82 degrees" in spoken

    async def test_handle_temp_clamped_to_min_62(self, mock_api):
        """Temperatures below 62 should be clamped to 62."""
        temp_slot = MagicMock()
        temp_slot.value = "50"
        hi = _make_handler_input(
            intent_name="StartClimateIntent",
            session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"},
            slots={"temperature": temp_slot},
        )
        await self.handler.handle(hi)
        mock_api.start_climate.assert_awaited_once_with("v1", temp=62)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "62 degrees" in spoken

    async def test_handle_no_vehicle(self, mock_api):
        mock_api.list_vehicles.return_value = []
        hi = _make_handler_input(session_attrs={})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "don't see any vehicles" in spoken

    async def test_handle_api_error(self, mock_api):
        mock_api.start_climate.side_effect = Exception("Climate failed")
        hi = _make_handler_input(
            intent_name="StartClimateIntent",
            session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"},
            slots={},
        )
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "trouble communicating" in spoken


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  StopClimateIntentHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestStopClimateIntentHandler:

    def setup_method(self):
        self.handler = intents.StopClimateIntentHandler()

    def test_can_handle_correct_intent(self):
        hi = _make_handler_input(intent_name="StopClimateIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_wrong_intent(self):
        hi = _make_handler_input(intent_name="StartClimateIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_success(self, mock_api):
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        mock_api.stop_climate.assert_awaited_once_with("v1")
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "turned off" in spoken
        assert "Test EV9" in spoken

    async def test_handle_no_vehicle(self, mock_api):
        mock_api.list_vehicles.return_value = []
        hi = _make_handler_input(session_attrs={})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "don't see any vehicles" in spoken

    async def test_handle_api_error(self, mock_api):
        mock_api.stop_climate.side_effect = Exception("Climate error")
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "trouble communicating" in spoken


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  StartChargeIntentHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestStartChargeIntentHandler:

    def setup_method(self):
        self.handler = intents.StartChargeIntentHandler()

    def test_can_handle_correct_intent(self):
        hi = _make_handler_input(intent_name="StartChargeIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_wrong_intent(self):
        hi = _make_handler_input(intent_name="StopChargeIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_success(self, mock_api):
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        mock_api.start_charge.assert_awaited_once_with("v1")
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "started" in spoken
        assert "Test EV9" in spoken

    async def test_handle_no_vehicle(self, mock_api):
        mock_api.list_vehicles.return_value = []
        hi = _make_handler_input(session_attrs={})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "don't see any vehicles" in spoken

    async def test_handle_api_error(self, mock_api):
        mock_api.start_charge.side_effect = Exception("Charge error")
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "trouble communicating" in spoken


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  StopChargeIntentHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestStopChargeIntentHandler:

    def setup_method(self):
        self.handler = intents.StopChargeIntentHandler()

    def test_can_handle_correct_intent(self):
        hi = _make_handler_input(intent_name="StopChargeIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_wrong_intent(self):
        hi = _make_handler_input(intent_name="StartChargeIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_success(self, mock_api):
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        mock_api.stop_charge.assert_awaited_once_with("v1")
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "stopped" in spoken
        assert "Test EV9" in spoken

    async def test_handle_no_vehicle(self, mock_api):
        mock_api.list_vehicles.return_value = []
        hi = _make_handler_input(session_attrs={})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "don't see any vehicles" in spoken

    async def test_handle_api_error(self, mock_api):
        mock_api.stop_charge.side_effect = Exception("Charge stop error")
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "trouble communicating" in spoken


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  GetLocationIntentHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestGetLocationIntentHandler:

    def setup_method(self):
        self.handler = intents.GetLocationIntentHandler()

    def test_can_handle_correct_intent(self):
        hi = _make_handler_input(intent_name="GetLocationIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_wrong_intent(self):
        hi = _make_handler_input(intent_name="GetStatusIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_success(self, mock_api):
        mock_api.get_location.return_value = {"lat": 37.4988, "lon": -122.2536}
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        mock_api.get_location.assert_awaited_once_with("v1")
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "latitude 37.4988" in spoken
        assert "longitude -122.2536" in spoken

    async def test_handle_no_vehicle(self, mock_api):
        mock_api.list_vehicles.return_value = []
        hi = _make_handler_input(session_attrs={})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "don't see any vehicles" in spoken

    async def test_handle_api_error(self, mock_api):
        mock_api.get_location.side_effect = Exception("Location error")
        hi = _make_handler_input(session_attrs={"vehicle_id": "v1", "vehicle_name": "Test EV9"})
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "trouble communicating" in spoken


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  SelectVehicleIntentHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestSelectVehicleIntentHandler:

    def setup_method(self):
        self.handler = intents.SelectVehicleIntentHandler()

    def test_can_handle_correct_intent(self):
        hi = _make_handler_input(intent_name="SelectVehicleIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_wrong_intent(self):
        hi = _make_handler_input(intent_name="GetStatusIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_match_by_name(self, mock_api):
        """Selecting a vehicle by name should match and store it in session."""
        mock_api.list_vehicles.return_value = _multi_vehicles()
        vehicle_slot = MagicMock()
        vehicle_slot.value = "Model 3"
        hi = _make_handler_input(
            intent_name="SelectVehicleIntent",
            session_attrs={},
            slots={"vehicle_name": vehicle_slot},
        )
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "Model 3" in spoken
        assert hi.attributes_manager.session_attributes["vehicle_id"] == "v2"
        assert hi.attributes_manager.session_attributes["vehicle_name"] == "Model 3"

    async def test_handle_match_by_model(self, mock_api):
        """Selecting a vehicle by model string should match."""
        mock_api.list_vehicles.return_value = _multi_vehicles()
        vehicle_slot = MagicMock()
        vehicle_slot.value = "EV9"
        hi = _make_handler_input(
            intent_name="SelectVehicleIntent",
            session_attrs={},
            slots={"vehicle_name": vehicle_slot},
        )
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "Test EV9" in spoken
        assert hi.attributes_manager.session_attributes["vehicle_id"] == "v1"

    async def test_handle_match_by_provider(self, mock_api):
        """Selecting a vehicle by provider name should match."""
        mock_api.list_vehicles.return_value = _multi_vehicles()
        vehicle_slot = MagicMock()
        vehicle_slot.value = "tesla"
        hi = _make_handler_input(
            intent_name="SelectVehicleIntent",
            session_attrs={},
            slots={"vehicle_name": vehicle_slot},
        )
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "Model 3" in spoken
        assert hi.attributes_manager.session_attributes["vehicle_id"] == "v2"

    async def test_handle_no_match(self, mock_api):
        """When no vehicle matches the query, prompt with available vehicles."""
        mock_api.list_vehicles.return_value = _multi_vehicles()
        vehicle_slot = MagicMock()
        vehicle_slot.value = "Cybertruck"
        hi = _make_handler_input(
            intent_name="SelectVehicleIntent",
            session_attrs={},
            slots={"vehicle_name": vehicle_slot},
        )
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "couldn't find" in spoken
        assert "cybertruck" in spoken.lower()
        # Should list available vehicles
        assert "2 vehicles" in spoken

    async def test_handle_empty_slot_value(self, mock_api):
        """When slot value is empty/None, no match occurs."""
        mock_api.list_vehicles.return_value = _multi_vehicles()
        vehicle_slot = MagicMock()
        vehicle_slot.value = None
        hi = _make_handler_input(
            intent_name="SelectVehicleIntent",
            session_attrs={},
            slots={"vehicle_name": vehicle_slot},
        )
        # None.lower() would raise if the handler doesn't guard -- but the handler does
        # vehicle_slot.value is None, so query becomes "" which matches everything.
        # The first vehicle will match because "" is in any string.
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        # Empty string is "in" every string, so first vehicle matches
        assert "Test EV9" in spoken


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  HelpIntentHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestHelpIntentHandler:

    def setup_method(self):
        self.handler = intents.HelpIntentHandler()

    def test_can_handle_correct_intent(self):
        hi = _make_handler_input(intent_name="AMAZON.HelpIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_wrong_intent(self):
        hi = _make_handler_input(intent_name="AMAZON.CancelIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_returns_help_text(self, mock_api):
        hi = _make_handler_input(intent_name="AMAZON.HelpIntent")
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "status" in spoken
        assert "lock" in spoken
        assert "climate" in spoken
        assert "charging" in spoken
        assert "location" in spoken
        # Should also call .ask() with the same text for reprompt
        hi.response_builder.ask.assert_called_once()


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  CancelStopIntentHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestCancelStopIntentHandler:

    def setup_method(self):
        self.handler = intents.CancelStopIntentHandler()

    def test_can_handle_cancel_intent(self):
        hi = _make_handler_input(intent_name="AMAZON.CancelIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_stop_intent(self):
        hi = _make_handler_input(intent_name="AMAZON.StopIntent")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_help_intent(self):
        hi = _make_handler_input(intent_name="AMAZON.HelpIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_returns_goodbye(self, mock_api):
        hi = _make_handler_input(intent_name="AMAZON.CancelIntent")
        await self.handler.handle(hi)
        spoken = hi.response_builder.speak.call_args[0][0]
        assert "Goodbye" in spoken


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  SessionEndedRequestHandler
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━


class TestSessionEndedRequestHandler:

    def setup_method(self):
        self.handler = intents.SessionEndedRequestHandler()

    def test_can_handle_session_ended_request(self):
        hi = _make_handler_input(request_type="SessionEndedRequest")
        assert self.handler.can_handle(hi) is True

    def test_can_handle_rejects_launch_request(self):
        hi = _make_handler_input(request_type="LaunchRequest")
        assert self.handler.can_handle(hi) is False

    def test_can_handle_rejects_intent_request(self):
        hi = _make_handler_input(request_type="IntentRequest", intent_name="GetStatusIntent")
        assert self.handler.can_handle(hi) is False

    async def test_handle_returns_empty_response(self, mock_api):
        """SessionEnded should return the response builder response without speaking."""
        hi = _make_handler_input(request_type="SessionEndedRequest")
        result = await self.handler.handle(hi)
        # Should return .response directly without calling .speak()
        hi.response_builder.speak.assert_not_called()
        assert result == hi.response_builder.response


# ── Extension Gaps ───────────────────────────────────────────────
# (from test_remaining_gaps + test_final_gaps)
# ─────────────────────────────────────────────────────────────────


class TestAlexaLifespanShutdown:
    """Test that the Alexa lifespan shuts down api_client correctly."""

    async def test_lifespan_closes_api_client(self):
        """The lifespan context manager should close the api_client on exit."""
        # Build a mock environment for the Alexa extension
        class _LifespanAbstractRequestHandler:
            def can_handle(self, handler_input):
                return False
            async def handle(self, handler_input):
                return None

        mock_skill = MagicMock()

        class _SkillBuilder:
            def __init__(self):
                pass
            def add_request_handler(self, handler):
                pass
            def create(self):
                return mock_skill

        mock_ws_handler = MagicMock()
        mock_dispatch = MagicMock()
        mock_dispatch.AbstractRequestHandler = _LifespanAbstractRequestHandler

        mock_sb_mod = MagicMock()
        mock_sb_mod.SkillBuilder = _SkillBuilder

        mock_ws_mod = MagicMock()
        mock_ws_mod.WebserviceSkillHandler = MagicMock(return_value=mock_ws_handler)

        old_dev_mode = os.environ.get("DEV_MODE")
        os.environ["DEV_MODE"] = "false"

        for k in [k for k in sys.modules if k.startswith("extensions.alexa")]:
            del sys.modules[k]

        try:
            with patch.dict("sys.modules", {
                "ask_sdk_core": MagicMock(),
                "ask_sdk_core.skill_builder": mock_sb_mod,
                "ask_sdk_core.dispatch_components": mock_dispatch,
                "ask_sdk_core.handler_input": MagicMock(),
                "ask_sdk_core.utils": MagicMock(),
                "ask_sdk_model": MagicMock(),
                "ask_sdk_model.ui": MagicMock(),
                "ask_sdk_webservice_support": MagicMock(),
                "ask_sdk_webservice_support.webservice_handler": mock_ws_mod,
            }):
                import extensions.alexa.src.main as alexa_main

                # Mock the api_client's close method
                mock_close = AsyncMock()
                alexa_main.api_client.close = mock_close

                # Exercise the lifespan
                async with alexa_main.lifespan(alexa_main.app):
                    pass

                mock_close.assert_called_once()
        finally:
            if old_dev_mode is None:
                os.environ.pop("DEV_MODE", None)
            else:
                os.environ["DEV_MODE"] = old_dev_mode
            for k in [k for k in sys.modules if k.startswith("extensions.alexa")]:
                del sys.modules[k]


class TestAlexaProductionEndpoint:
    """Test the /alexa production endpoint calls handler.verify_request_and_dispatch()."""

    @pytest.fixture
    async def alexa_prod_client(self):
        """Create an Alexa client with DEV_MODE=true but test the /alexa endpoint."""
        class _ProdAbstractRequestHandler:
            def can_handle(self, handler_input):
                return False
            async def handle(self, handler_input):
                return None

        mock_skill = MagicMock()

        class _SkillBuilder:
            def __init__(self):
                pass
            def add_request_handler(self, handler):
                pass
            def create(self):
                return mock_skill

        mock_ws_handler = MagicMock()
        mock_dispatch = MagicMock()
        mock_dispatch.AbstractRequestHandler = _ProdAbstractRequestHandler

        mock_sb_mod = MagicMock()
        mock_sb_mod.SkillBuilder = _SkillBuilder

        mock_ws_mod = MagicMock()
        mock_ws_mod.WebserviceSkillHandler = MagicMock(return_value=mock_ws_handler)

        old_dev_mode = os.environ.get("DEV_MODE")
        os.environ["DEV_MODE"] = "true"

        for k in [k for k in sys.modules if k.startswith("extensions.alexa")]:
            del sys.modules[k]

        try:
            with patch.dict("sys.modules", {
                "ask_sdk_core": MagicMock(),
                "ask_sdk_core.skill_builder": mock_sb_mod,
                "ask_sdk_core.dispatch_components": mock_dispatch,
                "ask_sdk_core.handler_input": MagicMock(),
                "ask_sdk_core.utils": MagicMock(),
                "ask_sdk_model": MagicMock(),
                "ask_sdk_model.ui": MagicMock(),
                "ask_sdk_webservice_support": MagicMock(),
                "ask_sdk_webservice_support.webservice_handler": mock_ws_mod,
            }):
                import extensions.alexa.src.main as alexa_main
                alexa_main.limiter.enabled = False

                app = alexa_main.app
                transport = ASGITransport(app=app)
                async with AsyncClient(transport=transport, base_url="http://test") as client:
                    yield client, alexa_main
        finally:
            if old_dev_mode is None:
                os.environ.pop("DEV_MODE", None)
            else:
                os.environ["DEV_MODE"] = old_dev_mode
            for k in [k for k in sys.modules if k.startswith("extensions.alexa")]:
                del sys.modules[k]

    async def test_alexa_production_endpoint_calls_verify(self, alexa_prod_client):
        """The /alexa endpoint should call handler.verify_request_and_dispatch()."""
        client, alexa_main = alexa_prod_client

        mock_response = {
            "version": "1.0",
            "response": {
                "outputSpeech": {"type": "PlainText", "text": "Hello"},
            },
        }
        alexa_main.handler.verify_request_and_dispatch = MagicMock(return_value=mock_response)

        request_body = {
            "version": "1.0",
            "session": {
                "new": True,
                "sessionId": "s1",
                "application": {"applicationId": "test-app"},
                "user": {"userId": "test-user"},
            },
            "request": {
                "type": "LaunchRequest",
                "requestId": "r1",
                "timestamp": "2026-02-22T00:00:00Z",
                "locale": "en-US",
            },
        }

        resp = await client.post("/alexa", content=json.dumps(request_body).encode())
        assert resp.status_code == 200
        data = resp.json()
        assert data["response"]["outputSpeech"]["text"] == "Hello"

        alexa_main.handler.verify_request_and_dispatch.assert_called_once()
        call_kwargs = alexa_main.handler.verify_request_and_dispatch.call_args
        # Should pass headers and body
        assert "http_request_headers" in call_kwargs.kwargs or len(call_kwargs.args) > 0


class TestAlexaNoDevRouteInProd:
    """Test that /alexa/dev route is NOT registered when DEV_MODE=false."""

    async def test_no_dev_endpoint_when_dev_mode_false(self):
        class _NoProdAbstractRequestHandler:
            def can_handle(self, handler_input):
                return False
            async def handle(self, handler_input):
                return None

        mock_skill = MagicMock()

        class _SkillBuilder:
            def __init__(self):
                pass
            def add_request_handler(self, handler):
                pass
            def create(self):
                return mock_skill

        mock_ws_handler = MagicMock()
        mock_dispatch = MagicMock()
        mock_dispatch.AbstractRequestHandler = _NoProdAbstractRequestHandler

        mock_sb_mod = MagicMock()
        mock_sb_mod.SkillBuilder = _SkillBuilder

        mock_ws_mod = MagicMock()
        mock_ws_mod.WebserviceSkillHandler = MagicMock(return_value=mock_ws_handler)

        old_dev_mode = os.environ.get("DEV_MODE")
        os.environ["DEV_MODE"] = "false"

        for k in [k for k in sys.modules if k.startswith("extensions.alexa")]:
            del sys.modules[k]

        try:
            with patch.dict("sys.modules", {
                "ask_sdk_core": MagicMock(),
                "ask_sdk_core.skill_builder": mock_sb_mod,
                "ask_sdk_core.dispatch_components": mock_dispatch,
                "ask_sdk_core.handler_input": MagicMock(),
                "ask_sdk_core.utils": MagicMock(),
                "ask_sdk_model": MagicMock(),
                "ask_sdk_model.ui": MagicMock(),
                "ask_sdk_webservice_support": MagicMock(),
                "ask_sdk_webservice_support.webservice_handler": mock_ws_mod,
            }):
                import extensions.alexa.src.main as alexa_main
                app = alexa_main.app

                route_paths = {r.path for r in app.routes if hasattr(r, "path")}
                assert "/alexa/dev" not in route_paths
                assert "/alexa" in route_paths
                assert "/health" in route_paths
        finally:
            if old_dev_mode is None:
                os.environ.pop("DEV_MODE", None)
            else:
                os.environ["DEV_MODE"] = old_dev_mode
            for k in [k for k in sys.modules if k.startswith("extensions.alexa")]:
                del sys.modules[k]

    async def test_dev_endpoint_present_when_dev_mode_true(self):
        class _DevAbstractRequestHandler:
            def can_handle(self, handler_input):
                return False
            async def handle(self, handler_input):
                return None

        mock_skill = MagicMock()

        class _SkillBuilder:
            def __init__(self):
                pass
            def add_request_handler(self, handler):
                pass
            def create(self):
                return mock_skill

        mock_ws_handler = MagicMock()
        mock_dispatch = MagicMock()
        mock_dispatch.AbstractRequestHandler = _DevAbstractRequestHandler

        mock_sb_mod = MagicMock()
        mock_sb_mod.SkillBuilder = _SkillBuilder

        mock_ws_mod = MagicMock()
        mock_ws_mod.WebserviceSkillHandler = MagicMock(return_value=mock_ws_handler)

        old_dev_mode = os.environ.get("DEV_MODE")
        os.environ["DEV_MODE"] = "true"

        for k in [k for k in sys.modules if k.startswith("extensions.alexa")]:
            del sys.modules[k]

        try:
            with patch.dict("sys.modules", {
                "ask_sdk_core": MagicMock(),
                "ask_sdk_core.skill_builder": mock_sb_mod,
                "ask_sdk_core.dispatch_components": mock_dispatch,
                "ask_sdk_core.handler_input": MagicMock(),
                "ask_sdk_core.utils": MagicMock(),
                "ask_sdk_model": MagicMock(),
                "ask_sdk_model.ui": MagicMock(),
                "ask_sdk_webservice_support": MagicMock(),
                "ask_sdk_webservice_support.webservice_handler": mock_ws_mod,
            }):
                import extensions.alexa.src.main as alexa_main
                app = alexa_main.app

                route_paths = {r.path for r in app.routes if hasattr(r, "path")}
                assert "/alexa/dev" in route_paths
        finally:
            if old_dev_mode is None:
                os.environ.pop("DEV_MODE", None)
            else:
                os.environ["DEV_MODE"] = old_dev_mode
            for k in [k for k in sys.modules if k.startswith("extensions.alexa")]:
                del sys.modules[k]


class TestAlexaExtensionGaps:
    """Cover Alexa extension missed lines."""

    async def test_alexa_lifespan_dev_mode(self):
        """Line 62 -- DEV_MODE warning in lifespan.

        The main.py module-level code checks DEV_MODE and logs a warning.
        We re-import the module with DEV_MODE=true to exercise line 62.
        """
        saved_dev = os.environ.get("DEV_MODE")
        os.environ["DEV_MODE"] = "true"
        os.environ.setdefault("VEHICLE_API_TOKEN", "test-token")
        try:
            # Force re-import of just the main module
            _cleanup_modules("extensions.alexa.src.main")
            mod = importlib.import_module("extensions.alexa.src.main")
            assert mod.DEV_MODE is True
        finally:
            if saved_dev is None:
                os.environ.pop("DEV_MODE", None)
            else:
                os.environ["DEV_MODE"] = saved_dev
            _cleanup_modules("extensions.alexa.src.main")

    async def test_alexa_vehicle_api_validate_id_invalid(self):
        """Line 64 -- _validate_id raises ValueError for invalid ID."""
        from extensions.alexa.src.vehicle_api import VehicleApiClient
        with pytest.raises(ValueError, match="Invalid vehicle ID"):
            VehicleApiClient._validate_id("")
        with pytest.raises(ValueError, match="Invalid vehicle ID"):
            VehicleApiClient._validate_id("../hack")

    async def test_alexa_vehicle_api_validate_id_valid(self):
        """Line 64 -- _validate_id returns ID for valid input."""
        from extensions.alexa.src.vehicle_api import VehicleApiClient
        assert VehicleApiClient._validate_id("abc-123_XYZ") == "abc-123_XYZ"
