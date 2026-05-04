"""Alexa intent handlers for UniClaw vehicle control."""

import logging

from ask_sdk_core.dispatch_components import AbstractRequestHandler
from ask_sdk_core.handler_input import HandlerInput
from ask_sdk_core.utils import is_intent_name, is_request_type
from ask_sdk_model import Response
from ask_sdk_model.ui import SimpleCard

from . import speech
from .vehicle_api import VehicleApiClient

logger = logging.getLogger(__name__)

# Shared API client (initialized in main.py)
api_client = VehicleApiClient()


def _get_active_vehicle(handler_input: HandlerInput) -> tuple[str, str]:
    """Get the active vehicle ID and name from session or auto-select."""
    attrs = handler_input.attributes_manager.session_attributes
    vehicle_id = attrs.get("vehicle_id")
    vehicle_name = attrs.get("vehicle_name", "your car")

    if vehicle_id:
        return vehicle_id, vehicle_name

    vehicles = api_client.list_vehicles()
    if not vehicles:
        return "", ""
    if len(vehicles) == 1:
        v = vehicles[0]
        attrs["vehicle_id"] = v["id"]
        attrs["vehicle_name"] = v.get("name", v.get("model", "your car"))
        return v["id"], attrs["vehicle_name"]

    # Multiple vehicles — use first one as default
    v = vehicles[0]
    attrs["vehicle_id"] = v["id"]
    attrs["vehicle_name"] = v.get("name", v.get("model", "your car"))
    return v["id"], attrs["vehicle_name"]


class LaunchRequestHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type("LaunchRequest")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        vehicles = api_client.list_vehicles()
        if not vehicles:
            speech_text = speech.no_vehicles_response()
        elif len(vehicles) == 1:
            name = vehicles[0].get("name", vehicles[0].get("model", "your car"))
            speech_text = f"Welcome to UniClaw. I'm connected to {name}. What would you like to do?"
            handler_input.attributes_manager.session_attributes["vehicle_id"] = vehicles[0]["id"]
            handler_input.attributes_manager.session_attributes["vehicle_name"] = name
        else:
            speech_text = f"Welcome to UniClaw. {speech.multi_vehicle_prompt(vehicles)}"
        return (
            handler_input.response_builder.speak(speech_text)
            .ask(
                "You can ask me to check your car's status, lock or unlock, start climate, or check the battery."
            )
            .set_card(SimpleCard("UniClaw", speech_text))
            .response
        )


class GetStatusIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("GetStatusIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        vehicle_id, vehicle_name = _get_active_vehicle(handler_input)
        if not vehicle_id:
            return handler_input.response_builder.speak(speech.no_vehicles_response()).response
        try:
            status = api_client.get_status(vehicle_id)
            speech_text = speech.status_response(status, vehicle_name)
        except Exception:
            logger.exception("Failed to get vehicle status")
            speech_text = speech.error_response()
        return (
            handler_input.response_builder.speak(speech_text)
            .set_card(SimpleCard("Vehicle Status", speech_text))
            .response
        )


class LockVehicleIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("LockVehicleIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        vehicle_id, vehicle_name = _get_active_vehicle(handler_input)
        if not vehicle_id:
            return handler_input.response_builder.speak(speech.no_vehicles_response()).response
        try:
            api_client.lock(vehicle_id)
            speech_text = f"Done! I've locked {vehicle_name}."
        except Exception:
            logger.exception("Failed to lock vehicle")
            speech_text = speech.error_response()
        return (
            handler_input.response_builder.speak(speech_text)
            .set_card(SimpleCard("Lock", speech_text))
            .response
        )


class UnlockVehicleIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("UnlockVehicleIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        vehicle_id, vehicle_name = _get_active_vehicle(handler_input)
        if not vehicle_id:
            return handler_input.response_builder.speak(speech.no_vehicles_response()).response
        try:
            api_client.unlock(vehicle_id)
            speech_text = f"Done! I've unlocked {vehicle_name}."
        except Exception:
            logger.exception("Failed to unlock vehicle")
            speech_text = speech.error_response()
        return (
            handler_input.response_builder.speak(speech_text)
            .set_card(SimpleCard("Unlock", speech_text))
            .response
        )


class StartClimateIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("StartClimateIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        vehicle_id, vehicle_name = _get_active_vehicle(handler_input)
        if not vehicle_id:
            return handler_input.response_builder.speak(speech.no_vehicles_response()).response

        # Extract temperature slot if provided
        slots = handler_input.request_envelope.request.intent.slots or {}
        temp_slot = slots.get("temperature")
        try:
            temp = int(temp_slot.value) if temp_slot and temp_slot.value else 72
        except (ValueError, TypeError):
            temp = 72
        # Clamp to valid range
        temp = max(62, min(82, temp))

        try:
            api_client.start_climate(vehicle_id, temp=temp)
            speech_text = f"Climate started on {vehicle_name} at {temp} degrees."
        except Exception:
            logger.exception("Failed to start climate")
            speech_text = speech.error_response()
        return (
            handler_input.response_builder.speak(speech_text)
            .set_card(SimpleCard("Climate", speech_text))
            .response
        )


class StopClimateIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("StopClimateIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        vehicle_id, vehicle_name = _get_active_vehicle(handler_input)
        if not vehicle_id:
            return handler_input.response_builder.speak(speech.no_vehicles_response()).response
        try:
            api_client.stop_climate(vehicle_id)
            speech_text = f"Climate has been turned off on {vehicle_name}."
        except Exception:
            logger.exception("Failed to stop climate")
            speech_text = speech.error_response()
        return (
            handler_input.response_builder.speak(speech_text)
            .set_card(SimpleCard("Climate", speech_text))
            .response
        )


class StartChargeIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("StartChargeIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        vehicle_id, vehicle_name = _get_active_vehicle(handler_input)
        if not vehicle_id:
            return handler_input.response_builder.speak(speech.no_vehicles_response()).response
        try:
            api_client.start_charge(vehicle_id)
            speech_text = f"Charging has been started on {vehicle_name}."
        except Exception:
            logger.exception("Failed to start charge")
            speech_text = speech.error_response()
        return (
            handler_input.response_builder.speak(speech_text)
            .set_card(SimpleCard("Charging", speech_text))
            .response
        )


class StopChargeIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("StopChargeIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        vehicle_id, vehicle_name = _get_active_vehicle(handler_input)
        if not vehicle_id:
            return handler_input.response_builder.speak(speech.no_vehicles_response()).response
        try:
            api_client.stop_charge(vehicle_id)
            speech_text = f"Charging has been stopped on {vehicle_name}."
        except Exception:
            logger.exception("Failed to stop charge")
            speech_text = speech.error_response()
        return (
            handler_input.response_builder.speak(speech_text)
            .set_card(SimpleCard("Charging", speech_text))
            .response
        )


class GetLocationIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("GetLocationIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        vehicle_id, _ = _get_active_vehicle(handler_input)
        if not vehicle_id:
            return handler_input.response_builder.speak(speech.no_vehicles_response()).response
        try:
            location = api_client.get_location(vehicle_id)
            speech_text = speech.location_response(location)
        except Exception:
            logger.exception("Failed to get location")
            speech_text = speech.error_response()
        return (
            handler_input.response_builder.speak(speech_text)
            .set_card(SimpleCard("Location", speech_text))
            .response
        )


class SelectVehicleIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("SelectVehicleIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        slots = handler_input.request_envelope.request.intent.slots or {}
        vehicle_slot = slots.get("vehicle_name")
        query = vehicle_slot.value.lower() if vehicle_slot and vehicle_slot.value else ""

        vehicles = api_client.list_vehicles()
        matched = None
        for v in vehicles:
            name = v.get("name", "").lower()
            model = v.get("model", "").lower()
            provider = v.get("provider", "").lower()
            if query in name or query in model or query in provider:
                matched = v
                break

        if matched:
            attrs = handler_input.attributes_manager.session_attributes
            attrs["vehicle_id"] = matched["id"]
            attrs["vehicle_name"] = matched.get("name", matched.get("model", "your car"))
            speech_text = f"Got it, I'll use {attrs['vehicle_name']}. What would you like to do?"
        else:
            speech_text = f"I couldn't find a vehicle matching '{query}'. {speech.multi_vehicle_prompt(vehicles)}"

        return (
            handler_input.response_builder.speak(speech_text)
            .ask("What would you like to do?")
            .response
        )


class HelpIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("AMAZON.HelpIntent")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        speech_text = (
            "You can ask me to check your car's status, lock or unlock it, "
            "start or stop the climate, start or stop charging, "
            "or find your car's location. What would you like to do?"
        )
        return handler_input.response_builder.speak(speech_text).ask(speech_text).response


class CancelStopIntentHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_intent_name("AMAZON.CancelIntent")(handler_input) or is_intent_name(
            "AMAZON.StopIntent"
        )(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        return handler_input.response_builder.speak("Goodbye!").response


class SessionEndedRequestHandler(AbstractRequestHandler):
    def can_handle(self, handler_input: HandlerInput) -> bool:
        return is_request_type("SessionEndedRequest")(handler_input)

    def handle(self, handler_input: HandlerInput) -> Response:
        return handler_input.response_builder.response
