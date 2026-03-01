"""UniClaw Google Home Action — Smart Home fulfillment webhook."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import traits, responses
from .vehicle_api import VehicleApiClient

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

api_client = VehicleApiClient()


@asynccontextmanager
async def lifespan(app):
    yield
    await api_client.close()
    await traits.api_client.close()


app = FastAPI(title="UniClaw Google Home Action", version="1.0.0", lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "google-home-action"}


@app.post("/fulfillment")
async def fulfillment(request: Request):
    """Google Smart Home fulfillment webhook.

    Handles SYNC, QUERY, EXECUTE, and DISCONNECT intents.
    """
    body = await request.json()
    request_id = body.get("requestId", "")

    inputs = body.get("inputs", [])
    if not inputs:
        return JSONResponse(content=responses.error_response(request_id))

    intent = inputs[0].get("intent", "")
    payload = inputs[0].get("payload", {})

    logger.info("Google Home intent: %s", intent)

    if intent == "action.devices.SYNC":
        return await _handle_sync(request_id)
    elif intent == "action.devices.QUERY":
        return await _handle_query(request_id, payload)
    elif intent == "action.devices.EXECUTE":
        return await _handle_execute(request_id, payload)
    elif intent == "action.devices.DISCONNECT":
        return JSONResponse(content=responses.disconnect_response(request_id))
    else:
        return JSONResponse(content=responses.error_response(request_id, "protocolError"))


async def _handle_sync(request_id: str):
    """Handle SYNC — return all connected vehicles as devices."""
    try:
        vehicles = await api_client.list_vehicles()
        devices = [traits.vehicle_to_device(v) for v in vehicles]
        return JSONResponse(content=responses.sync_response(request_id, devices))
    except Exception:
        logger.exception("SYNC failed")
        return JSONResponse(content=responses.error_response(request_id))


async def _handle_query(request_id: str, payload: dict):
    """Handle QUERY — return state for requested devices."""
    device_states = {}
    for device in payload.get("devices", []):
        device_id = device.get("id", "")
        result = await traits.handle_query(device_id)
        if not result.get("online"):
            logger.warning("QUERY failed for device %s", device_id)
        device_states[device_id] = result
    return JSONResponse(content=responses.query_response(request_id, device_states))


async def _handle_execute(request_id: str, payload: dict):
    """Handle EXECUTE — run commands on devices."""
    command_results = []
    for cmd_group in payload.get("commands", []):
        device_ids = [d["id"] for d in cmd_group.get("devices", [])]
        for execution in cmd_group.get("execution", []):
            command = execution.get("command", "")
            params = execution.get("params", {})
            for device_id in device_ids:
                result = await traits.handle_execute(device_id, command, params)
                if result.get("status") == "SUCCESS":
                    command_results.append({
                        "ids": [device_id],
                        "status": "SUCCESS",
                        "states": result.get("states", {}),
                    })
                else:
                    error_code = result.get("errorCode", "transientError")
                    logger.warning("EXECUTE %s failed for %s: %s", command, device_id, error_code)
                    command_results.append({
                        "ids": [device_id],
                        "status": "ERROR",
                        "errorCode": error_code,
                    })
    return JSONResponse(content=responses.execute_response(request_id, command_results))


@app.post("/fulfillment/dev")
async def fulfillment_dev(request: Request):
    """Development endpoint (same as fulfillment, no auth check)."""
    return await fulfillment(request)
